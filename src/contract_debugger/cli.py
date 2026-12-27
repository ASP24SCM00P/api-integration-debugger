"""CLI: validate captured traffic (HAR) against an OpenAPI contract.

Usage:
  PYTHONPATH=src python3 -m contract_debugger.cli \
      --spec examples/openapi.json --har examples/traffic.har

Exit code 1 if any violation is found (CI-friendly), 0 if clean.
"""
import argparse
import json
import sys

from .drift import build_snapshot, compare_snapshot
from .har import load_har
from .inference import check_no_spec  # re-exported for tests
from .knowledge import diagnose, diagnose_unmatched
from .patterns import detect_patterns
from .report import render_html
from .scrub import render_miss_report
from .spec import find_operation, load_spec, request_schema, response_schema
from .validator import Violation, validate


def check(spec: dict, entries: list):
    """Return (violations, matched_count, results)."""
    violations = []
    matched = 0
    results = []
    for entry in entries:
        endpoint, operation = find_operation(spec, entry["method"],
                                             entry["url"])
        if operation is None:
            results.append({
                "endpoint": f"{entry['method']} (unmatched)",
                "url": entry["url"], "status": entry["status"],
                "request_json": entry["request_json"],
                "response_json": entry["response_json"],
                "violations": [],
                "findings": diagnose_unmatched(entry),
            })
            continue
        matched += 1
        entry_violations = []

        schema = request_schema(operation)
        if schema is not None and entry["request_json"] is not None:
            entry_violations += validate(spec, schema, entry["request_json"],
                                   "request", endpoint)

        declared = {int(s) for s in operation.get("responses", {})
                    if s.isdigit()}
        if declared and entry["status"] not in declared:
            entry_violations.append(Violation(
                "response", endpoint, "(status)", "status",
                f"one of {sorted(declared)}", str(entry["status"])))

        schema = response_schema(operation, entry["status"])
        if schema is not None and entry["response_json"] is not None:
            entry_violations += validate(spec, schema, entry["response_json"],
                                   "response", endpoint)
        violations += entry_violations
        results.append({
            "endpoint": endpoint, "url": entry["url"],
            "status": entry["status"],
            "request_json": entry["request_json"],
            "response_json": entry["response_json"],
            "violations": entry_violations,
            "findings": diagnose(entry, entry_violations, spec, operation),
        })
    return violations, matched, results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", help="OpenAPI spec (JSON); omit "
                        "for no-contract mode")
    parser.add_argument("--har", required=True, help="HAR traffic capture")
    parser.add_argument("--html", help="also write an HTML report here")
    parser.add_argument("--save-snapshot",
                        help="save the inferred API shape here "
                        "(JSON), as a drift baseline")
    parser.add_argument("--report-miss",
                        help="write a scrubbed miss report here "
                        "(structure only, safe to review and "
                        "paste into a GitHub issue)")
    parser.add_argument("--compare-snapshot",
                        help="compare today's inferred shape "
                        "against a saved snapshot, report drift")
    args = parser.parse_args(argv)

    entries = load_har(args.har)
    if args.spec:
        spec = load_spec(args.spec)
        violations, matched, results = check(spec, entries)
    else:
        spec = None
        print("No contract given — diagnosing environment issues "
              "and inferring the API shape from successful calls. "
              "Inferred findings are labeled as such.")
        violations, matched, results = check_no_spec(entries)
    if args.save_snapshot or args.compare_snapshot:
        snapshot = build_snapshot(entries)
    if args.save_snapshot:
        with open(args.save_snapshot, "w") as f:
            json.dump(snapshot, f, indent=2)
        print(f"Snapshot saved to {args.save_snapshot} "
              f"({len(snapshot)} endpoint(s))")
    drift = []
    if args.compare_snapshot:
        with open(args.compare_snapshot) as f:
            old_snapshot = json.load(f)
        drift = compare_snapshot(old_snapshot, snapshot)
        if drift:
            print(f"DRIFT — {len(drift)} change(s) since snapshot:")
            for line in drift:
                print(f"  {line}")
        else:
            print("No drift — API shape matches the snapshot.")
    if args.report_miss:
        with open(args.report_miss, "w") as f:
            f.write(render_miss_report(results, entries))
        print(f"Miss report written to {args.report_miss} — "
              "review it, describe what the right diagnosis "
              "was, then paste it into a GitHub issue.")
    patterns = detect_patterns(entries, results)
    for p in patterns:
        print(f"PATTERN: {p['title']} — {p['evidence']}")

    if args.html:
        title = (spec.get("info", {}).get("title", "API")
                 if spec else "No contract — inferred from traffic")
        with open(args.html, "w") as f:
            f.write(render_html(title, results, len(entries), matched,
                                patterns))
        print(f"HTML report written to {args.html}")
    if spec and matched == 0:
        print(f"WARNING — 0 of {len(entries)} entries matched any "
              "endpoint in the spec. No contract checks ran, but "
              "unmatched entries were diagnosed in the report.")
        return 2
    # A run is only OK if nothing failed: violations, failed
    # calls (no response, 4xx, 5xx), session patterns, and drift
    # all count. Printing a pattern then exiting 0 would let CI
    # pass on a broken integration.
    failed = [e for e in entries
              if not e["status"] or e["status"] >= 400]
    if not violations and not failed and not patterns and not drift:
        if spec:
            print(f"OK — {matched} of {len(entries)} entries matched "
                  "the contract, no violations.")
        else:
            print(f"OK — {len(entries)} entries checked, "
                  "no problems found.")
        return 0
    if violations:
        kind = "contract violation" if spec else "problem"
        print(f"{len(violations)} {kind}(s) "
              f"across {matched} checked entries "
              f"({len(entries)} total):\n")
        for v in violations:
            print(f"  {v}")
    if failed:
        print(f"{len(failed)} failed call(s):")
        for e in failed:
            print(f"  {e['method']} {e['url']} -> "
                  f"HTTP {e['status'] or 0}")
    if patterns:
        print(f"{len(patterns)} session pattern(s) detected "
              "(see PATTERN lines above).")
    if drift:
        print(f"{len(drift)} drift change(s) since snapshot "
              "(see DRIFT lines above).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
