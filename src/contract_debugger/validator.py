"""Deterministic contract validation: payload vs JSON Schema (subset)."""
from dataclasses import dataclass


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
            elif schema.get("additionalProperties") is False:
                violations.append(Violation(location, endpoint, path,
                                            "unknown_field",
                                            "not in contract", repr(val)))

    if expected_type == "array" and isinstance(value, list):
        item_schema = schema.get("items", {})
        for i, item in enumerate(value):
            violations += validate(spec, item_schema, item,
                                   location, endpoint, f"{field}[{i}]")
    return violations
