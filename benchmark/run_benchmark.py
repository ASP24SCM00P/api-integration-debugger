"""Measured benchmark: seeded integration bugs vs the tool.

Each case is one captured entry with a known planted problem.
A case passes if the tool either flags the violation or produces
a diagnosis naming the right failure. Cases the tool misses are
reported, not hidden — the gaps are the roadmap.

Run: PYTHONPATH=src python3 benchmark/run_benchmark.py
"""
import copy
import sys

sys.path.insert(0, "src")
from contract_debugger.cli import check
from contract_debugger.spec import load_spec

SPEC = load_spec("examples/petstore.json")
BASE = "https://petstore3.swagger.io/api/v3"


def entry(method, path, status=200, req=None, res=None,
          req_headers=None, res_headers=None, mime="application/json",
          time_ms=120):
    return {"method": method, "url": BASE + path, "status": status,
            "request_json": req, "response_json": res,
            "request_headers": req_headers or {},
            "response_headers": res_headers or {},
            "response_mime": mime, "time_ms": time_ms}


GOOD_PET = {"id": 1, "name": "Rex", "photoUrls": ["x"],
            "status": "available"}

# (name, entry, expect) — expect is a substring that must appear in
# violation kinds/fields or finding titles for a pass.
CASES = [
    # contract drift
    ("missing required field",
     entry("POST", "/pet", req={"name": "Rex"}), "photoUrls"),
    ("id as string",
     entry("POST", "/pet", req={**GOOD_PET, "id": "abc"}), "id"),
    ("status enum banana",
     entry("POST", "/pet", req={**GOOD_PET, "status": "banana"}),
     "status"),
    ("quantity as word",
     entry("POST", "/store/order",
           req={"id": 1, "petId": 1, "quantity": "two",
                "status": "placed", "complete": True}), "quantity"),
    ("complete as yes-string",
     entry("POST", "/store/order",
           req={"id": 1, "petId": 1, "quantity": 1,
                "status": "placed", "complete": "yes"}), "complete"),
    ("order status shipped",
     entry("POST", "/store/order",
           req={"id": 1, "petId": 1, "quantity": 1,
                "status": "shipped", "complete": True}), "status"),
    ("photoUrls not array",
     entry("POST", "/pet", req={**GOOD_PET, "photoUrls": "x"}),
     "photoUrls"),
    ("nested category id string",
     entry("POST", "/pet",
           req={**GOOD_PET, "category": {"id": "a", "name": "dogs"}}),
     "category"),
    ("response missing name",
     entry("GET", "/pet/1", res={"id": 1, "photoUrls": []}), "name"),
    ("response status invalid",
     entry("GET", "/pet/1", res={**GOOD_PET, "status": "lost"}),
     "status"),
    # environment / auth / status
    ("401 no header",
     entry("POST", "/pet", status=401, req=GOOD_PET),
     "Authentication failed"),
    ("403 forbidden",
     entry("POST", "/pet", status=403, req=GOOD_PET), "Forbidden"),
    ("404 wrong path",
     entry("GET", "/pets/1", status=404), "Not found"),
    ("405 wrong method",
     entry("DELETE", "/store/inventory", status=405),
     "Method not allowed"),
    ("409 conflict",
     entry("POST", "/pet", status=409, req=GOOD_PET), "Conflict"),
    ("415 wrong content type",
     entry("POST", "/pet", status=415, req=GOOD_PET,
           req_headers={"Content-Type": "text/plain"}),
     "Unsupported media type"),
    ("422 unprocessable",
     entry("POST", "/pet", status=422, req=GOOD_PET),
     "validation failed"),
    ("429 rate limited",
     entry("GET", "/pet/1", status=429), "Rate limited"),
    ("500 upstream",
     entry("GET", "/pet/1", status=500), "Server error"),
    ("503 unavailable",
     entry("GET", "/pet/1", status=503), "Server error"),
    ("302 redirect to login",
     entry("GET", "/pet/1", status=302,
           res_headers={"Location": "https://x/login"}), "Redirect"),
    ("status 0 blocked",
     entry("GET", "/pet/1", status=0), "No response"),
    ("html instead of json",
     entry("GET", "/pet/1", res=None, mime="text/html"),
     "HTML response"),
    ("slow response 6s",
     entry("GET", "/pet/1", res=GOOD_PET, time_ms=6000),
     "Slow response"),
    ("json body wrong content-type",
     entry("POST", "/pet", req=GOOD_PET,
           req_headers={"Content-Type": "text/plain"}),
     "non-JSON Content-Type"),
    # unmatched / CORS
    ("cors preflight 405",
     {"method": "OPTIONS", "url": "https://www.google.com/search",
      "status": 405, "request_json": None, "response_json": None,
      "request_headers": {"Origin": "null",
                          "Access-Control-Request-Method": "GET"},
      "response_headers": {"Allow": "GET, HEAD"},
      "response_mime": "text/html", "time_ms": 100},
     "CORS preflight failed"),
    ("unmatched third-party",
     {"method": "GET", "url": "https://analytics.example.com/pixel",
      "status": 200, "request_json": None, "response_json": None,
      "request_headers": {}, "response_headers": {},
      "response_mime": "image/gif", "time_ms": 40},
     "No contract endpoint matched"),
    # known gaps — expected misses, reported honestly
    ("GAP date format invalid",
     entry("POST", "/store/order",
           req={"id": 1, "petId": 1, "quantity": 1,
                "shipDate": "not-a-date", "status": "placed",
                "complete": True}), "shipDate"),
    ("GAP unknown field, loose schema",
     entry("POST", "/pet", req={**GOOD_PET, "extraField": True}),
     "extraField"),
    ("GAP negative quantity",
     entry("POST", "/store/order",
           req={"id": 1, "petId": 1, "quantity": -5,
                "status": "placed", "complete": True}), "quantity"),
]


def run_case(e):
    from contract_debugger.spec import (find_operation,
                                        request_schema,
                                        response_schema)
    from contract_debugger.validator import validate, Violation
    from contract_debugger.knowledge import (diagnose,
                                             diagnose_unmatched)
    endpoint, operation = find_operation(SPEC, e["method"], e["url"])
    if operation is None:
        return [], diagnose_unmatched(e)
    violations = []
    schema = request_schema(operation)
    if schema is not None and e["request_json"] is not None:
        violations += validate(SPEC, schema, e["request_json"],
                               "request", endpoint)
    declared = {int(x) for x in operation.get("responses", {})
                if x.isdigit()}
    if declared and e["status"] not in declared:
        violations.append(Violation(
            "response", endpoint, "(status)", "status",
            f"one of {sorted(declared)}", str(e["status"])))
    schema = response_schema(operation, e["status"])
    if schema is not None and e["response_json"] is not None:
        violations += validate(SPEC, schema, e["response_json"],
                               "response", endpoint)
    return violations, diagnose(e, violations, SPEC, operation)


def main():
    passed, failed = [], []
    for name, e, expect in CASES:
        violations, findings = run_case(e)
        haystack = " ".join(
            [f"{v.field} {v.kind}" for v in violations] +
            [f["title"] for f in findings])
        (passed if expect.lower() in haystack.lower()
         else failed).append(name)
    total = len(CASES)
    print(f"Benchmark: {len(passed)}/{total} seeded problems "
          f"caught and explained "
          f"({len(passed) / total:.0%})")
    for name in failed:
        print(f"  MISS: {name}")
    return len(passed), total, failed


if __name__ == "__main__":
    main()
