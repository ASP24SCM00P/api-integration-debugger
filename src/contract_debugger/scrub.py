"""Scrubbed miss reports: share a case the tool got wrong,
without sharing anything private.

Field names, URL paths, and enum values can all be sensitive,
so nothing from the original traffic survives except structure:
types, shapes, status codes, and which checks fired. The user
reviews the file before submitting it anywhere — this module
never sends anything.
"""
import json
import re
from urllib.parse import urlparse


class _Renamer:
    """Consistent renaming: same original -> same placeholder,
    so relationships in the structure stay visible."""

    def __init__(self, prefix):
        self.prefix = prefix
        self.mapping = {}

    def __call__(self, original):
        if original not in self.mapping:
            self.mapping[original] = (
                f"{self.prefix}_{len(self.mapping) + 1}")
        return self.mapping[original]


def _scrub_value(value, fields, values):
    if isinstance(value, dict):
        return {fields(k): _scrub_value(v, fields, values)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_value(v, fields, values) for v in value[:3]]
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return 0
    if isinstance(value, str):
        return values(value)
    return None


def _scrub_path(url, segments):
    path = urlparse(url).path
    return "/" + "/".join(segments(s) for s in path.split("/")
                           if s)


def scrub_results(results, entries):
    """Structure-only version of a run, safe to paste publicly."""
    fields = _Renamer("field")
    values = _Renamer("value")
    segments = _Renamer("segment")
    scrubbed = []
    for result, entry in zip(results, entries):
        scrubbed.append({
            "method": entry["method"],
            "path": _scrub_path(entry["url"], segments),
            "status": entry["status"],
            "request": _scrub_value(entry["request_json"],
                                    fields, values),
            "response": _scrub_value(entry["response_json"],
                                     fields, values),
            "has_authorization_header": any(
                h.lower() == "authorization"
                for h in entry.get("request_headers", {})),
            "violations": [{
                "location": v.location,
                "field": ".".join(fields(part)
                                  for part in v.field.split(".")),
                "kind": v.kind,
            } for v in result["violations"]],
            # titles can embed field names ("Required field
            # 'hivStatus' is missing") — strip quoted parts
            "diagnoses": [re.sub(r"'.*'", "'<field>'", f["title"])
                          for f in result.get("findings", [])],
        })
    return scrubbed


def render_miss_report(results, entries):
    """Markdown the user reviews, then pastes into an issue."""
    scrubbed = scrub_results(results, entries)
    return (
        "## Miss report (scrubbed)\n\n"
        "The tool got this case wrong. Structure only — field "
        "names, values, and URL paths are replaced with "
        "placeholders. Please review before submitting.\n\n"
        "**What actually happened / what the right diagnosis "
        "was:**\n\n<!-- describe it here -->\n\n"
        "```json\n"
        + json.dumps(scrubbed, indent=2)
        + "\n```\n")
