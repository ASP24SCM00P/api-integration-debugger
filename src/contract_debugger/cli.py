"""CLI: validate captured traffic (HAR) against an OpenAPI contract.

Usage:
  PYTHONPATH=src python3 -m contract_debugger.cli \
      --spec examples/openapi.json --har examples/traffic.har

Exit code 1 if any violation is found (CI-friendly), 0 if clean.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from urllib.parse import urlparse

from .har import load_har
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


def _path_template(url):
    """Group /pet/1 and /pet/2 together: numeric/uuid segments -> {id}."""
    path = urlparse(url).path
    parts = []
    for seg in path.split("/"):
        if seg.isdigit() or re.fullmatch(
                r"[0-9a-fA-F-]{8,}", seg or ""):
            parts.append("{id}")
        else:
            parts.append(seg)
    return "/".join(parts) or "/"


def _type_of(value):
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "null"


def _infer_shape(payloads):
    """What successful calls consistently look like.

    Returns {field: {"always": bool, "types": Counter,
    "values": Counter}} for top-level fields.
    """
    shape = {}
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        for field, value in payload.items():
            info = shape.setdefault(field, {
                "seen": 0, "types": Counter(), "values": Counter()})
            info["seen"] += 1
            info["types"][_type_of(value)] += 1
            if isinstance(value, (str, int, bool)):
                info["values"][value] += 1
    total = len([p for p in payloads if isinstance(p, dict)])
    for info in shape.values():
        info["always"] = total > 0 and info["seen"] == total
    return shape


def _inferred_violations(endpoint, location, payload, shape,
                         sample_size):
    """Flag what breaks the pattern successful calls established."""
    out = []
    if not isinstance(payload, dict) or sample_size < 3:
        return out
    for field, info in shape.items():
        if info["always"] and field not in payload:
            out.append(Violation(
                location, endpoint, field, "missing",
                f"present in all {sample_size} successful calls "
                "(inferred, no contract)", "absent"))
    for field, value in payload.items():
        info = shape.get(field)
        if not info:
            continue
        common_type, count = info["types"].most_common(1)[0]
        if count == sample_size and _type_of(value) != common_type:
            out.append(Violation(
                location, endpoint, field, "type",
                f"{common_type} in all {sample_size} successful "
                "calls (inferred, no contract)",
                f"{_type_of(value)} {value!r}"))
        values = info["values"]
        # only call it an enum if values repeat: ids and names
        # are all-different, statuses cycle through a small set
        if (2 <= len(values) <= 6
                and len(values) * 2 <= sample_size + 1
                and sum(values.values()) == sample_size
                and value not in values):
            out.append(Violation(
                location, endpoint, field, "enum",
                f"one of {sorted(values, key=str)} in successful "
                "calls (inferred, no contract)", repr(value)))
    return out


def check_no_spec(entries: list):
    """No contract? Diagnose the environment, and learn the shape
    from successful calls, then flag calls that break the pattern.

    Inferred findings are labeled inferred: they describe what
    this API actually does, not what a contract promises.
    """
    groups = defaultdict(list)
    for entry in entries:
        groups[(entry["method"],
                _path_template(entry["url"]))].append(entry)
    shapes = {}
    for key, group in groups.items():
        ok = [e for e in group
              if e["status"] and 200 <= e["status"] < 300]
        shapes[key] = {
            "request": _infer_shape([e["request_json"] for e in ok]),
            "response": _infer_shape(
                [e["response_json"] for e in ok]),
            "samples": len(ok),
        }
    violations, results = [], []
    for entry in entries:
        key = (entry["method"], _path_template(entry["url"]))
        endpoint = f"{key[0]} {key[1]}"
        shape = shapes[key]
        entry_violations = []
        entry_violations += _inferred_violations(
            endpoint, "request", entry["request_json"],
            shape["request"], shape["samples"])
        entry_violations += _inferred_violations(
            endpoint, "response", entry["response_json"],
            shape["response"], shape["samples"])
        violations += entry_violations
        # a failed preflight explains itself better than the
        # generic status finding (405 etc.) ever will
        unmatched = [f for f in diagnose_unmatched(entry)
                     if "preflight" in f["title"].lower()]
        findings = unmatched or diagnose(entry, entry_violations)
        results.append({
            "endpoint": endpoint, "url": entry["url"],
            "status": entry["status"],
            "request_json": entry["request_json"],
            "response_json": entry["response_json"],
            "violations": entry_violations,
            "findings": findings,
        })
    return violations, len(entries), results


def build_snapshot(entries: list) -> dict:
    """The API shape right now, saved so a later run can diff it.

    The contract the API actually honors today, learned from
    successful calls — the baseline drift is measured from.
    """
    groups = defaultdict(list)
    for entry in entries:
        if entry["status"] and 200 <= entry["status"] < 300:
            groups[(entry["method"],
                    _path_template(entry["url"]))].append(entry)
    snapshot = {}
    for (method, path), group in sorted(groups.items()):
        endpoint = f"{method} {path}"
        snapshot[endpoint] = {"samples": len(group)}
        for location in ("request", "response"):
            shape = _infer_shape(
                [e[f"{location}_json"] for e in group])
            snapshot[endpoint][location] = {
                field: {
                    "always": info["always"],
                    "type": info["types"].most_common(1)[0][0],
                    "values": sorted(info["values"], key=str)
                    if 2 <= len(info["values"]) <= 6
                    and len(info["values"]) * 2 <= len(group) + 1
                    else None,
                } for field, info in sorted(shape.items())}
    return snapshot


def compare_snapshot(old: dict, new: dict) -> list:
    """What changed between two snapshots, in plain words."""
    drift = []
    for endpoint in sorted(set(old) | set(new)):
        if endpoint not in new:
            drift.append(f"{endpoint}: no successful calls now "
                         f"(was {old[endpoint]['samples']}) — "
                         "endpoint gone or broken")
            continue
        if endpoint not in old:
            drift.append(f"{endpoint}: new endpoint, "
                         f"{new[endpoint]['samples']} successful "
                         "calls")
            continue
        for location in ("request", "response"):
            before = old[endpoint].get(location, {})
            after = new[endpoint].get(location, {})
            for field in sorted(set(before) | set(after)):
                where = f"{endpoint} {location}.{field}"
                if field not in after:
                    drift.append(
                        f"{where}: field disappeared — it was in "
                        "successful calls before, now it is gone. "
                        "Renamed or removed?")
                elif field not in before:
                    drift.append(f"{where}: new field appeared "
                                 f"({after[field]['type']})")
                else:
                    if before[field]["type"] != after[field]["type"]:
                        drift.append(
                            f"{where}: type changed "
                            f"{before[field]['type']} -> "
                            f"{after[field]['type']}")
                    if before[field]["always"] and \
                            not after[field]["always"]:
                        drift.append(
                            f"{where}: used to be in every "
                            "successful call, now sometimes absent")
                    old_values = before[field].get("values")
                    new_values = after[field].get("values")
                    if old_values and new_values:
                        added = [v for v in new_values
                                 if v not in old_values]
                        removed = [v for v in old_values
                                   if v not in new_values]
                        if added:
                            drift.append(
                                f"{where}: new value(s) {added} — "
                                f"was {old_values}")
                        if removed:
                            drift.append(
                                f"{where}: value(s) {removed} no "
                                "longer appear")
    return drift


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
