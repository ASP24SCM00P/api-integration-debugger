"""MCP server: let coding agents verify their own integration work.

Speaks the Model Context Protocol over stdio (JSON-RPC 2.0), zero
dependencies. An agent (Claude Code, Cursor, etc.) launches it with:

  PYTHONPATH=src python3 -m contract_debugger.mcp_server

and gains three tools:
  validate_payload      one payload vs one endpoint in a spec
  check_contract_drift  a whole HAR capture vs a spec
  explain_violation     plain-English root cause for one violation
"""
import json
import sys

from .cli import check
from .har import load_har
from .spec import find_operation, load_spec, request_schema, \
    response_schema
from .validator import validate

TOOLS = [
    {
        "name": "validate_payload",
        "description": "Validate one JSON payload against the OpenAPI "
                       "contract for an endpoint. Returns violations: "
                       "missing fields, type mismatches, enum values "
                       "outside the contract, unknown fields.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string",
                              "description": "Path to OpenAPI JSON"},
                "method": {"type": "string", "example": "POST"},
                "url": {"type": "string",
                        "description": "Full URL or path of the call"},
                "payload": {"type": "object"},
                "location": {"type": "string",
                             "enum": ["request", "response"],
                             "default": "request"},
            },
            "required": ["spec_path", "method", "url", "payload"],
        },
    },
    {
        "name": "check_contract_drift",
        "description": "Validate every entry in a HAR traffic capture "
                       "against an OpenAPI contract. Returns all "
                       "violations plus how many entries matched.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string"},
                "har_path": {"type": "string"},
            },
            "required": ["spec_path", "har_path"],
        },
    },
    {
        "name": "explain_violation",
        "description": "Explain one contract violation in plain English: "
                       "what broke, why it matters, and the likely fix.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "kind": {"type": "string"},
                "expected": {"type": "string"},
                "actual": {"type": "string"},
                "location": {"type": "string"},
                "endpoint": {"type": "string"},
            },
            "required": ["field", "kind", "expected", "actual"],
        },
    },
]


def _violation_dict(v) -> dict:
    return {"location": v.location, "endpoint": v.endpoint,
            "field": v.field, "kind": v.kind,
            "expected": v.expected, "actual": v.actual}


def tool_validate_payload(args: dict) -> dict:
    spec = load_spec(args["spec_path"])
    endpoint, operation = find_operation(spec, args["method"],
                                         args["url"])
    if operation is None:
        return {"matched": False,
                "error": "No endpoint in the spec matches "
                         f"{args['method']} {args['url']}"}
    location = args.get("location", "request")
    schema = request_schema(operation) if location == "request" \
        else response_schema(operation, 200)
    if schema is None:
        return {"matched": True, "endpoint": endpoint,
                "violations": [],
                "note": f"No {location} schema declared."}
    violations = validate(spec, schema, args["payload"],
                          location, endpoint)
    return {"matched": True, "endpoint": endpoint,
            "violations": [_violation_dict(v) for v in violations]}


def tool_check_contract_drift(args: dict) -> dict:
    spec = load_spec(args["spec_path"])
    entries = load_har(args["har_path"])
    violations, matched, _results = check(spec, entries)
    return {"entries": len(entries), "matched": matched,
            "violations": [_violation_dict(v) for v in violations]}


_EXPLANATIONS = {
    "missing": "The {location} is missing required field '{field}'. "
               "The contract says it must be present ({expected}). "
               "Likely fix: add '{field}' where the payload is built, "
               "or check for a renamed field upstream.",
    "type": "Field '{field}' has the wrong type: contract expects "
            "{expected}, got {actual}. Likely fix: convert the value "
            "before sending, or check whether it was serialized from "
            "a form/query string, which makes everything a string.",
    "enum": "Field '{field}' is {actual}, but the contract only "
            "allows {expected}. Likely fix: map the value to a "
            "contract value, or the contract is stale and needs the "
            "new value added deliberately.",
    "unknown_field": "Field '{field}' is not in the contract at all. "
                     "Likely fix: remove it, or it is a renamed field "
                     "whose contract name is different — check for a "
                     "similarly named required field that is missing.",
    "status": "The response status {actual} is not declared in the "
              "contract ({expected}). Likely fix: handle this status "
              "in the client, or document it in the spec.",
}


def tool_explain_violation(args: dict) -> dict:
    template = _EXPLANATIONS.get(
        args["kind"],
        "Field '{field}' violates the contract: expected {expected}, "
        "got {actual}.")
    text = template.format(
        field=args["field"], expected=args["expected"],
        actual=args["actual"],
        location=args.get("location", "payload"))
    return {"explanation": text}


_HANDLERS = {
    "validate_payload": tool_validate_payload,
    "check_contract_drift": tool_check_contract_drift,
    "explain_violation": tool_explain_violation,
}


def handle(request: dict):
    """One JSON-RPC request -> response dict, or None for notifications."""
    method = request.get("method", "")
    req_id = request.get("id")
    if req_id is None:
        return None  # notification, no reply
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "contract-debugger",
                           "version": "0.3.0"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = request.get("params", {})
        handler = _HANDLERS.get(params.get("name"))
        if handler is None:
            return {"jsonrpc": "2.0", "id": req_id,
                    "error": {"code": -32602,
                              "message": f"Unknown tool: "
                                         f"{params.get('name')}"}}
        try:
            output = handler(params.get("arguments", {}))
            result = {"content": [{"type": "text",
                                   "text": json.dumps(output,
                                                      indent=2)}]}
        except Exception as exc:  # tool errors go back as content
            result = {"content": [{"type": "text",
                                   "text": f"Error: {exc}"}],
                      "isError": True}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": -32601,
                          "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(request)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
