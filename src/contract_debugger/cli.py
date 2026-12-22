"""CLI: validate captured traffic (HAR) against an OpenAPI contract.

Usage:
  PYTHONPATH=src python3 -m contract_debugger.cli \
      --spec examples/openapi.json --har examples/traffic.har

Exit code 1 if any violation is found (CI-friendly), 0 if clean.
"""
import argparse
import sys

from .har import load_har
from .knowledge import diagnose, diagnose_unmatched
from .patterns import detect_patterns
from .report import render_html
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
    parser.add_argument("--spec", required=True, help="OpenAPI spec (JSON)")
    parser.add_argument("--har", required=True, help="HAR traffic capture")
    parser.add_argument("--html", help="also write an HTML report here")
    args = parser.parse_args(argv)

    spec = load_spec(args.spec)
    entries = load_har(args.har)
    violations, matched, results = check(spec, entries)
    patterns = detect_patterns(entries, results)
    for p in patterns:
        print(f"PATTERN: {p['title']} — {p['evidence']}")

    if args.html:
        title = spec.get("info", {}).get("title", "API")
        with open(args.html, "w") as f:
            f.write(render_html(title, results, len(entries), matched,
                                patterns))
        print(f"HTML report written to {args.html}")
    if matched == 0:
        print(f"WARNING — 0 of {len(entries)} entries matched any "
              "endpoint in the spec. No contract checks ran, but "
              "unmatched entries were diagnosed in the report.")
        return 2
    if not violations:
        print(f"OK — {matched} of {len(entries)} entries matched the "
              "contract, no violations.")
        return 0
    print(f"{len(violations)} contract violation(s) "
          f"across {matched} matched entries "
          f"({len(entries)} total):\n")
    for v in violations:
        print(f"  {v}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
