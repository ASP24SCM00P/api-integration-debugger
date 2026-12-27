"""No-contract mode: infer the API shape from successful calls."""
import re
from collections import Counter, defaultdict
from urllib.parse import urlparse

from .knowledge import diagnose, diagnose_unmatched
from .validator import Violation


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


