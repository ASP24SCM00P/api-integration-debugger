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


def test_knowledge_diagnosis():
    from contract_debugger.knowledge import diagnose
    entry = {"status": 401, "request_json": {"a": 1},
             "request_headers": {"Content-Type": "text/plain"},
             "response_mime": "text/html", "time_ms": 5200}
    findings = diagnose(entry, [])
    titles = [f["title"] for f in findings]
    assert any("Authentication" in t for t in titles)
    assert any("Content-Type" in t for t in titles)
    assert any("Slow" in t for t in titles)
    assert all(f["expectation"] and f["checks"] for f in findings)


def test_spec_mining():
    from contract_debugger.knowledge import diagnose
    from contract_debugger.spec import find_operation
    spec = load_spec(os.path.join(BASE, "petstore.json"))
    _ep, operation = find_operation(
        spec, "POST", "https://petstore3.swagger.io/api/v3/pet")
    entry = {"status": 401, "request_json": {},
             "request_headers": {}, "response_mime": "application/json",
             "time_ms": 100, "url": "https://petstore3.swagger.io/api/v3/pet"}
    findings = diagnose(entry, [], spec, operation)
    auth = [f for f in findings if "Authentication" in f["title"]][0]
    assert "petstore_auth" in auth["expectation"]
    assert "write:pets" in auth["expectation"]
    assert "No Authorization" in auth["likely_causes"][0]


def test_unmatched_cors_diagnosis():
    from contract_debugger.knowledge import diagnose_unmatched
    entry = {"method": "OPTIONS", "status": 405,
             "url": "https://www.google.com/search?q=test",
             "request_headers": {
                 "Origin": "null",
                 "Access-Control-Request-Method": "GET"},
             "response_headers": {"Allow": "GET, HEAD"},
             "request_json": None, "response_mime": "text/html",
             "time_ms": 120}
    findings = diagnose_unmatched(entry)
    assert any("CORS preflight failed" in f["title"]
               for f in findings)


def test_glossary():
    from contract_debugger.glossary import glossify
    out = glossify("The CORS preflight failed with a 401.")
    assert 'class="gloss"' in out
    assert "permission" in out  # preflight definition
    assert "<script>" not in glossify("<script>alert(1)</script>")


def test_cross_entry_patterns():
    from contract_debugger.patterns import detect_patterns
    entries = [{"status": s, "time_ms": 100}
               for s in (200, 200, 200, 401, 401, 401)]
    patterns = detect_patterns(entries, [])
    assert any("Auth cliff" in p["title"] for p in patterns)
    entries = [{"status": s, "time_ms": 100}
               for s in (200, 200, 200, 429, 429)]
    patterns = detect_patterns(entries, [])
    assert any("Rate limit" in p["title"] for p in patterns)


def test_composition_and_nullable():
    from contract_debugger.validator import validate
    v = lambda s, val: validate({}, s, val, "request", "POST /x", "f")
    assert v({"allOf": [{"type": "object", "properties":
                         {"a": {"type": "integer"}}}]}, {"a": "x"})
    assert v({"oneOf": [{"type": "string"},
                        {"type": "integer"}]}, True)
    assert not v({"oneOf": [{"type": "string"},
                            {"type": "integer"}]}, "x")
    assert v({"required": ["a"]}, {})
    assert not v({"type": "string", "nullable": True}, None)
    assert not v({"type": ["string", "null"]}, None)
    assert not v({"type": "object", "properties": {},
                  "additionalProperties": {"type": "integer"}},
                 {"k": 1})
    assert v({"type": "object", "properties": {},
              "additionalProperties": {"type": "integer"}},
             {"k": "x"})


def test_literal_path_beats_template():
    from contract_debugger.spec import find_operation
    spec = {"paths": {"/users/{id}": {"get": {"id": "byId"}},
                      "/users/me": {"get": {"id": "me"}}}}
    assert find_operation(spec, "GET",
                          "https://x/users/me")[0] == "GET /users/me"
    assert find_operation(spec, "GET",
                          "https://x/users/42")[0] == "GET /users/{id}"
