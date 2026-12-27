"""Drift detection: snapshot the inferred shape, diff later."""
from collections import defaultdict

from .inference import _infer_shape, _path_template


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


