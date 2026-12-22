"""Deterministic contract validation: payload vs JSON Schema (subset)."""
import re
from dataclasses import dataclass
from datetime import datetime


@dataclass
class Violation:
    location: str      # "request" | "response"
    endpoint: str      # "POST /checkout"
    field: str         # dotted path, e.g. "customer.age"
    kind: str          # missing | type | enum | unknown_field | status
    expected: str
    actual: str

    def __str__(self) -> str:
        return (f"[{self.location}] {self.endpoint} :: {self.field} "
                f"({self.kind}) expected {self.expected}, got {self.actual}")


def _type_name(value) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return "null"


def _type_ok(expected: str, value) -> bool:
    actual = _type_name(value)
    if expected == "number" and actual == "integer":
        return True
    return actual == expected


def resolve_ref(spec: dict, schema: dict) -> dict:
    """Resolve local $ref pointers (#/components/schemas/X)."""
    seen = set()
    while isinstance(schema, dict) and "$ref" in schema:
        ref = schema["$ref"]
        if ref in seen or not ref.startswith("#/"):
            break
        seen.add(ref)
        node = spec
        for part in ref[2:].split("/"):
            node = node.get(part, {})
        schema = node
    return schema if isinstance(schema, dict) else {}


_FORMATS = {
    "date-time": lambda v: _is_datetime(v),
    "date": lambda v: _is_date(v),
    "email": lambda v: bool(re.match(
        r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v)),
    "uuid": lambda v: bool(re.match(
        r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", v)),
    "uri": lambda v: bool(re.match(r"^https?://\S+$", v)),
    "hostname": lambda v: bool(re.match(
        r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v)),
}


def _is_datetime(v: str) -> bool:
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
        return "T" in v
    except ValueError:
        return False


def _is_date(v: str) -> bool:
    try:
        datetime.strptime(v, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def validate(spec, schema, value, location, endpoint, field="") -> list:
    """Validate value against schema; return list[Violation]."""
    schema = resolve_ref(spec, schema)
    violations = []
    label = field or "(root)"

    if "enum" in schema and value not in schema["enum"]:
        violations.append(Violation(location, endpoint, label, "enum",
                                    f"one of {schema['enum']}", repr(value)))
        return violations

    expected_type = schema.get("type")
    if expected_type and not _type_ok(expected_type, value):
        violations.append(Violation(location, endpoint, label, "type",
                                    expected_type,
                                    f"{_type_name(value)} {value!r}"))
        return violations

    fmt = schema.get("format")
    if fmt in _FORMATS and isinstance(value, str) \
            and not _FORMATS[fmt](value):
        violations.append(Violation(location, endpoint, label,
                                    "format", f"valid {fmt}",
                                    repr(value)))

    if isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            violations.append(Violation(
                location, endpoint, label, "bounds",
                f">= {schema['minimum']}", repr(value)))
        if "maximum" in schema and value > schema["maximum"]:
            violations.append(Violation(
                location, endpoint, label, "bounds",
                f"<= {schema['maximum']}", repr(value)))
        if "exclusiveMinimum" in schema \
                and value <= schema["exclusiveMinimum"]:
            violations.append(Violation(
                location, endpoint, label, "bounds",
                f"> {schema['exclusiveMinimum']}", repr(value)))
        if "exclusiveMaximum" in schema \
                and value >= schema["exclusiveMaximum"]:
            violations.append(Violation(
                location, endpoint, label, "bounds",
                f"< {schema['exclusiveMaximum']}", repr(value)))

    # Semantic heuristic: quantity-like fields are never negative,
    # even when the spec forgot a minimum (Petstore does).
    leaf = label.split(".")[-1].lower()
    if isinstance(value, (int, float)) and value < 0 and leaf in (
            "quantity", "count", "amount", "total", "price",
            "age", "size", "length", "weight", "stock"):
        violations.append(Violation(
            location, endpoint, label, "bounds",
            "non-negative (field semantics; spec sets no minimum)",
            repr(value)))

    if isinstance(value, str):
        if "minLength" in schema \
                and len(value) < schema["minLength"]:
            violations.append(Violation(
                location, endpoint, label, "length",
                f"at least {schema['minLength']} chars",
                f"{len(value)} chars"))
        if "maxLength" in schema \
                and len(value) > schema["maxLength"]:
            violations.append(Violation(
                location, endpoint, label, "length",
                f"at most {schema['maxLength']} chars",
                f"{len(value)} chars"))
        if "pattern" in schema \
                and not re.search(schema["pattern"], value):
            violations.append(Violation(
                location, endpoint, label, "pattern",
                f"matching /{schema['pattern']}/", repr(value)))

    if expected_type == "object" and isinstance(value, dict):
        properties = schema.get("properties", {})
        for required in schema.get("required", []):
            if required not in value:
                path = f"{field}.{required}" if field else required
                violations.append(Violation(location, endpoint, path,
                                            "missing", "present", "absent"))
        for key, val in value.items():
            path = f"{field}.{key}" if field else key
            if key in properties:
                violations += validate(spec, properties[key], val,
                                       location, endpoint, path)
            else:
                strict = schema.get("additionalProperties") is False
                violations.append(Violation(
                    location, endpoint, path, "unknown_field",
                    "not in contract" if strict else
                    "not in contract (schema allows extras; "
                    "flagged as drift)", repr(val)))

    if expected_type == "array" and isinstance(value, list):
        item_schema = schema.get("items", {})
        for i, item in enumerate(value):
            violations += validate(spec, item_schema, item,
                                   location, endpoint, f"{field}[{i}]")
    return violations
