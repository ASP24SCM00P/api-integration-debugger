"""Load an OpenAPI spec (JSON) and match traffic entries to operations."""
import json
import re
from urllib.parse import urlparse


def load_spec(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def _path_regex(template: str) -> re.Pattern:
    pattern = re.sub(r"\{[^}]+\}", r"[^/]+", template)
    return re.compile(f"^{pattern}$")


def _base_paths(spec: dict) -> list:
    """Path prefixes from spec servers, e.g. '/api/v3'."""
    bases = []
    for server in spec.get("servers", []):
        url = server.get("url", "")
        base = urlparse(url).path.rstrip("/")
        if base and base != "/":
            bases.append(base)
    return bases


def find_operation(spec: dict, method: str, url: str):
    """Return (endpoint_label, operation_dict) or (None, None)."""
    path = urlparse(url).path
    candidates = [path]
    for base in _base_paths(spec):
        if path == base:
            candidates.append("/")
        elif path.startswith(base + "/"):
            candidates.append(path[len(base):])
    # Literal segments beat templated ones: /users/me must win
    # over /users/{id} regardless of declaration order.
    templates = sorted(
        spec.get("paths", {}).items(),
        key=lambda kv: kv[0].count("{"))
    for candidate in candidates:
        for template, methods in templates:
            if _path_regex(template).match(candidate):
                operation = methods.get(method.lower())
                if operation is not None:
                    return f"{method.upper()} {template}", operation
    return None, None


def request_schema(operation: dict):
    body = operation.get("requestBody", {})
    content = body.get("content", {}).get("application/json", {})
    return content.get("schema")


def response_schema(operation: dict, status: int):
    responses = operation.get("responses", {})
    entry = responses.get(str(status)) or responses.get("default") or {}
    content = entry.get("content", {}).get("application/json", {})
    return content.get("schema")
