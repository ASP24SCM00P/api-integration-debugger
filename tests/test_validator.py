import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from contract_debugger.cli import check
from contract_debugger.har import load_har
from contract_debugger.spec import load_spec

BASE = os.path.join(os.path.dirname(__file__), "..", "examples")


def test_seeded_bugs_are_caught():
    spec = load_spec(os.path.join(BASE, "openapi.json"))
    entries = load_har(os.path.join(BASE, "traffic.har"))
    violations, matched, results = check(spec, entries)
    kinds = {(v.field, v.kind) for v in violations}
    # age sent as string instead of integer
    assert ("customer.age", "type") in kinds
    # totalAmount renamed to total_amount: required field missing + unknown
    assert ("totalAmount", "missing") in kinds
    assert ("total_amount", "unknown_field") in kinds
    # GBP not in currency enum
    assert ("currency", "enum") in kinds
    # response missing orderId, status outside enum
    assert ("orderId", "missing") in kinds
    assert ("status", "enum") in kinds
    # second, clean entry contributes nothing
    assert len(violations) == 6


def test_html_report():
    from contract_debugger.report import render_html
    spec = load_spec(os.path.join(BASE, "petstore.json"))
    entries = load_har(os.path.join(BASE, "petstore.har"))
    violations, matched, results = check(spec, entries)
    page = render_html("Petstore", results, len(entries))
    assert "POST /pet" in page
    assert "banana" in page
    assert "3" in page


def test_mcp_tools():
    from contract_debugger.mcp_server import handle
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [t["name"] for t in r["result"]["tools"]]
    assert names == ["validate_payload", "check_contract_drift",
                     "explain_violation"]
    r = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "validate_payload", "arguments": {
                    "spec_path": os.path.join(BASE, "petstore.json"),
                    "method": "POST",
                    "url": "https://petstore3.swagger.io/api/v3/pet",
                    "payload": {"id": "x", "name": "Rex",
                                "status": "banana"}}}})
    import json as _json
    out = _json.loads(r["result"]["content"][0]["text"])
    kinds = {(v["field"], v["kind"]) for v in out["violations"]}
    assert ("id", "type") in kinds and ("status", "enum") in kinds
