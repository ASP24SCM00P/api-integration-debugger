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


def _entry(status, request=None, url="https://api.example.com/pet"):
    return {"method": "POST", "url": url, "status": status,
            "request_json": request, "response_json": {"ok": True},
            "request_headers": {}, "response_headers": {},
            "response_mime": "application/json", "time_ms": 50}


def test_no_spec_mode_infers_shape():
    from contract_debugger.cli import check_no_spec
    entries = [
        _entry(200, {"id": 1, "name": "Rex", "status": "available"}),
        _entry(200, {"id": 2, "name": "Fido", "status": "pending"}),
        _entry(200, {"id": 3, "name": "Spot", "status": "available"}),
        _entry(400, {"id": "oops", "status": "banana"}),
    ]
    violations, matched, results = check_no_spec(entries)
    kinds = {(v.field, v.kind) for v in violations}
    assert ("name", "missing") in kinds
    assert ("id", "type") in kinds
    assert ("status", "enum") in kinds
    assert all("inferred" in v.expected for v in violations)


def test_snapshot_drift():
    from contract_debugger.cli import build_snapshot, compare_snapshot
    before = [_entry(200, {"id": i, "name": "Rex", "status": st})
              for i, st in enumerate(
                  ["available", "pending", "available"], 1)]
    after = [_entry(200, {"id": str(i), "petName": "Rex",
                          "status": st})
             for i, st in enumerate(
                 ["archived", "pending", "archived"], 1)]
    drift = compare_snapshot(build_snapshot(before),
                             build_snapshot(after))
    text = "\n".join(drift)
    assert "name: field disappeared" in text
    assert "petName: new field" in text
    assert "id: type changed integer -> string" in text
    assert "archived" in text
    assert compare_snapshot(build_snapshot(before),
                            build_snapshot(before)) == []


def test_allof_merges_properties():
    from contract_debugger.validator import validate
    schema = {"type": "object", "allOf": [
        {"type": "object",
         "properties": {"id": {"type": "integer"}},
         "required": ["id"]},
        {"type": "object",
         "properties": {"name": {"type": "string"}},
         "required": ["name"]},
    ]}
    # valid payload: fields from both parts, nothing unknown
    assert validate({}, schema, {"id": 1, "name": "Rex"},
                    "request", "POST /pet") == []
    # missing a required field from the second part still fails
    kinds = {v.kind for v in validate(
        {}, schema, {"id": 1}, "request", "POST /pet")}
    assert "missing" in kinds


def test_failed_calls_and_drift_fail_the_run(tmp_path):
    import json as _json
    from contract_debugger.cli import main

    def har_file(name, entries):
        path = tmp_path / name
        path.write_text(_json.dumps({"log": {"entries": [
            {"request": {"method": e["method"], "url": e["url"],
                         "headers": [],
                         "postData": {"text": _json.dumps(
                             e["request_json"])}},
             "response": {"status": e["status"], "headers": [],
                          "content": {"mimeType": "application/json",
                                      "text": "{}"}},
             "time": 50} for e in entries]}}))
        return str(path)

    # a 401 with no contract violations is still a problem
    auth = har_file("auth.har", [_entry(401, {"id": 1})])
    assert main(["--har", auth]) == 1
    # drift fails the run even when every call succeeds
    before = har_file("before.har", [
        _entry(200, {"id": i, "name": "Rex"}) for i in (1, 2, 3)])
    after = har_file("after.har", [
        _entry(200, {"id": i, "petName": "Rex"}) for i in (1, 2, 3)])
    snap = str(tmp_path / "snapshot.json")
    assert main(["--har", before, "--save-snapshot", snap]) == 0
    assert main(["--har", after,
                 "--compare-snapshot", snap]) == 1


def test_miss_report_leaks_nothing():
    from contract_debugger.cli import check_no_spec
    from contract_debugger.scrub import render_miss_report
    secret_entry = {
        "method": "POST",
        "url": "https://internal.acme-corp.example/"
               "patients/12345/prescriptions",
        "status": 400,
        "request_json": {"patientName": "Jane Secret",
                         "diagnosisCode": "topsecret-diagnosis",
                         "ssn": "123-45-6789",
                         "status": "classified-status"},
        "response_json": {"error": "patient Jane Secret not found"},
        "request_headers": {"Authorization": "Bearer sk-live-xyz"},
        "response_headers": {}, "response_mime": "application/json",
        "time_ms": 50}
    violations, matched, results = check_no_spec([secret_entry])
    report = render_miss_report(results, [secret_entry])
    for leaked in ("Jane", "Secret", "topsecret", "123-45-6789",
                   "classified-status", "acme-corp", "patients",
                   "prescriptions", "patientName", "diagnosisCode",
                   "ssn", "sk-live", "Bearer", "12345"):
        assert leaked not in report, f"leaked: {leaked}"
    # structure survives: method, status, placeholders, auth flag
    assert "POST" in report and "400" in report
    assert "field_1" in report and "segment_1" in report
    assert '"has_authorization_header": true' in report


def test_miss_report_scrubs_diagnosis_titles():
    from contract_debugger.cli import check, check_no_spec
    from contract_debugger.scrub import render_miss_report
    ok = [_entry(200, {"hivStatus": "negative", "id": i})
          for i in (1, 2, 3)]
    bad = _entry(400, {"id": 4})
    entries = ok + [bad]
    violations, matched, results = check_no_spec(entries)
    # the violation must exist, or this test proves nothing
    assert any(v.field == "hivStatus" for v in violations)
    report = render_miss_report(results, entries)
    assert "hivStatus" not in report
    assert "negative" not in report
    # same leak through the contract path
    spec = {"openapi": "3.0.0", "info": {"title": "x"},
            "paths": {"/pet": {"post": {
                "requestBody": {"content": {
                    "application/json": {"schema": {
                        "type": "object",
                        "properties": {
                            "hivStatus": {"type": "string"}},
                        "required": ["hivStatus"]}}}},
                "responses": {"200": {"description": "ok"}}}}}}
    entry = _entry(400, {"id": 4},
                   url="https://api.example.com/pet")
    violations, matched, results = check(spec, [entry])
    assert any(v.field == "hivStatus" for v in violations)
    report = render_miss_report(results, [entry])
    assert "hivStatus" not in report


def test_yaml_spec_loads(tmp_path):
    pytest = __import__("pytest")
    yaml = pytest.importorskip("yaml")
    from contract_debugger.spec import load_spec
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(
        {"openapi": "3.0.0", "info": {"title": "YAML API"},
         "paths": {"/pet": {"get": {"responses": {
             "200": {"description": "ok"}}}}}}))
    spec = load_spec(str(path))
    assert spec["info"]["title"] == "YAML API"


def test_yaml_unquoted_status_code_full_check(tmp_path):
    pytest = __import__("pytest")
    pytest.importorskip("yaml")
    from contract_debugger.cli import check
    from contract_debugger.spec import load_spec
    path = tmp_path / "spec.yaml"
    # written by hand: unquoted 200: is how people write YAML,
    # and safe_dump would quote it, hiding the bug
    path.write_text(
        "openapi: 3.0.0\n"
        "info: {title: YAML API, version: '1'}\n"
        "paths:\n"
        "  /pet:\n"
        "    post:\n"
        "      requestBody:\n"
        "        content:\n"
        "          application/json:\n"
        "            schema:\n"
        "              type: object\n"
        "              properties:\n"
        "                name: {type: string}\n"
        "              required: [name]\n"
        "      responses:\n"
        "        200:\n"
        "          description: ok\n")
    spec = load_spec(str(path))
    entry = _entry(400, {"id": 1},
                   url="https://api.example.com/pet")
    violations, matched, results = check(spec, [entry])
    assert matched == 1
    assert any(v.field == "name" and v.kind == "missing"
               for v in violations)


def test_journey_and_why_rule():
    from contract_debugger.knowledge import diagnose
    from contract_debugger.report import render_html
    entry = _entry(401, {"error": "unauthorized"})
    findings = diagnose(entry, [])
    assert findings and findings[0]["stage"] == 2  # auth
    assert "before your data" in findings[0]["why"]
    html = render_html("t", [{
        "endpoint": "POST /pet", "url": "https://x/pet",
        "status": 401, "request_json": {}, "response_json": {},
        "violations": [], "findings": findings}], 1)
    assert "j-bad" in html and "Authentication" in html
    assert "never happened" in html
    assert "why-rule" in html


def test_journey_only_when_stage_known():
    from contract_debugger.knowledge import diagnose
    # no response: may never have left the browser
    f = diagnose(_entry(0, None), [])
    assert all(x["stage"] is None or x["stage"] == 1
               for x in f)
    # redirect, 404, 429: often decided before the app
    for status in (301, 404, 405, 429):
        f = diagnose(_entry(status, {}), [])
        assert f and f[0]["stage"] is None, status
    # slow but successful: did not fail, no red X
    slow = _entry(200, {"ok": True}); slow["time_ms"] = 9000
    f = diagnose(slow, [])
    assert all(x["stage"] is None for x in f)
    # known stages still drawn
    assert diagnose(_entry(401, {}), [])[0]["stage"] == 2
    assert diagnose(_entry(500, {}), [])[0]["stage"] == 4
