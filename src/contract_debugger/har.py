"""Parse HAR files into (method, url, request_json, status, response_json)."""
import json


def _parse_json(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def load_har(path: str) -> list:
    with open(path) as f:
        har = json.load(f)
    entries = []
    for entry in har.get("log", {}).get("entries", []):
        request = entry.get("request", {})
        response = entry.get("response", {})
        entries.append({
            "request_headers": {h.get("name", ""): h.get("value", "")
                                for h in request.get("headers", [])},
            "response_headers": {h.get("name", ""): h.get("value", "")
                                 for h in response.get("headers", [])},
            "response_mime": response.get("content", {}).get(
                "mimeType", ""),
            "time_ms": entry.get("time"),
            "method": request.get("method", "GET"),
            "url": request.get("url", ""),
            "request_json": _parse_json(
                request.get("postData", {}).get("text")),
            "status": response.get("status"),
            "response_json": _parse_json(
                response.get("content", {}).get("text")),
        })
    return entries
