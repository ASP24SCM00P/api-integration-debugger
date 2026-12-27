"""Knowledge layer: turn violations + traffic signals into diagnosis.

A contract violation tells a developer *what* mismatched. Integration
debugging also needs *why*: what the API expects, what environment
condition usually causes this, and what to check next. This module is
that knowledge base — deterministic rules over the violation kind,
HTTP status, headers, content types, and timing in the capture.

Each finding: title, category, expectation (what the API wants),
likely_causes, checks (how to verify), fix.
"""


# The trip every request takes. A failure stops the trip at one
# step — everything after it never happened, which is the single
# most useful thing a beginner can learn from a status code.
STAGES = ["Your code", "CORS check", "Authentication",
          "Validation", "Server logic"]


def _stage(title, category):
    """Where the trip stopped — only when the evidence actually
    says. A wrong picture teaches the opposite of the truth, so
    unknown returns None and no picture is drawn.

    Known: CORS/preflight (browser), 401/403 (auth), contract
    violations and 422 (validation), 409/5xx (server logic).
    Unknown: no response (may never have left), redirects,
    404/429 (often a gateway, before the app), slow-but-200
    (it did not fail at all)."""
    t = title.lower()
    if "(405)" in t:
        # wrong method is rejected at routing, before auth
        # or validation — neither tick would be earned
        return None
    if "cors preflight passed" in t or "slow response" in t:
        return None
    if "cors" in t or "preflight" in t:
        return 1
    if category == "auth" or "401" in t or "403" in t:
        return 2
    if category == "contract" or "422" in t:
        return 3
    if "conflict" in t or "409" in t or "server error" in t \
            or any(f"({code})" in t
                   for code in (500, 502, 503, 504)):
        return 4
    return None


# Why the rule exists — only where it is NOT obvious. A missing
# required field needs no philosophy; CORS blocking a request
# that "looks fine" does. Short, subtle, one idea each.
_WHY = [
    ("wrong type", "Worth knowing: the text '42' and the number "
     "42 behave differently in code — one joins, the other adds. "
     "That is why APIs check types instead of guessing."),
    ("allowed values", "A fixed list means every screen and "
     "report can trust the vocabulary — nobody invents a status "
     "the rest of the system has never heard of."),
    ("not in the contract", "Silently accepting unknown fields "
     "would let a typo look like success while the data goes "
     "nowhere. Rejecting them is how you find out."),
    ("401", "Authentication runs before your data is even "
     "looked at — strangers should learn nothing, not even "
     "whether the data exists."),
    ("403", "403 is different from 401: the credential works, "
     "the permission does not. Different problem, different fix."),
    ("cors", "This block happens in the browser, before the "
     "real request is sent. It exists so a random website "
     "cannot call APIs using your logged-in session."),
    ("429", "The budget is shared fairness — without it, one "
     "caller's retry storm becomes everyone else's outage."),
    ("409", "The world changed between reading and writing; "
     "refusing beats silently overwriting someone else's work."),
    ("422", "Shape rules live in the contract, business rules "
     "live in the server. 422 means the shape was fine."),
]


def _why(title, category):
    t = title.lower()
    for needle, text in _WHY:
        if needle in t:
            return text
    return ""


def _finding(title, category, expectation, causes, checks, fix):
    return {"title": title, "category": category,
            "expectation": expectation, "likely_causes": causes,
            "checks": checks, "fix": fix,
            "stage": _stage(title, category),
            "why": _why(title, category)}


_CONTRACT = {
    "missing": lambda v: _finding(
        f"Required field '{v.field}' is missing", "contract",
        f"The API expects '{v.field}' to always be present in the "
        f"{v.location}.",
        ["Field renamed upstream (camelCase vs snake_case is the "
         "classic)",
         "Payload built from a partial object / optional in the "
         "client model but required in the contract",
         "Different API version than the contract describes"],
        [f"Search the payload for a similarly named field",
         "Compare the client model against the spec schema",
         "Confirm which API version the environment runs"],
        f"Send '{v.field}', or align the client model with the "
        "contract."),
    "type": lambda v: _finding(
        f"Field '{v.field}' has the wrong type", "contract",
        f"The API expects {v.expected} for '{v.field}'; it "
        f"received {v.actual}.",
        ["Value serialized from a form, query string, or env var — "
         "everything arrives as a string",
         "ID/amount handled as string in one system, number in "
         "another",
         "JSON built by string concatenation instead of a "
         "serializer"],
        ["Log the payload type at the call site, not just the value",
         "Check whether an intermediate proxy re-serializes numbers "
         "as strings"],
        f"Convert '{v.field}' to {v.expected} before sending."),
    "enum": lambda v: _finding(
        f"Field '{v.field}' is outside the allowed values",
        "contract",
        f"The API only accepts {v.expected} for '{v.field}'; it "
        f"received {v.actual}.",
        ["Client uses its own status vocabulary, not the API's",
         "New value added on one side, contract not updated",
         "Case mismatch ('Available' vs 'available')"],
        ["Compare the value against the spec enum exactly, "
         "including case",
         "Ask the API owner whether the value is new or wrong"],
        "Map the value to a contract value, or update the contract "
        "deliberately if the new value is real."),
    "unknown_field": lambda v: _finding(
        f"Field '{v.field}' is not in the contract", "contract",
        "The API does not declare this field; strict APIs reject "
        "it, lenient ones silently ignore it — either way the data "
        "goes nowhere.",
        ["Renamed field: the contract name is different",
         "Client sends its whole internal object instead of the "
         "API's shape",
         "Leftover field from an older API version"],
        ["Look for a required field that is also missing — the pair "
         "usually means a rename",
         "Diff the payload keys against the spec schema keys"],
        f"Remove '{v.field}' or rename it to the contract field."),
    "status": lambda v: _finding(
        "Response status is not in the contract", "contract",
        f"The contract declares {v.expected}; the API returned "
        f"{v.actual}. The client has no defined handling for this.",
        ["API added a new outcome (e.g. 202 async, 409 conflict) "
         "without updating the contract",
         "Environment behaves differently from the documented one "
         "(auth gateway, WAF, rate limiter in front)"],
        ["Check whether the response body matches any declared "
         "schema",
         "Reproduce against the documented environment"],
        "Handle the status in the client and document it in the "
        "spec."),
}

_STATUS_KNOWLEDGE = {
    401: ("Authentication failed (401)", "auth",
          "The API expects a valid credential on every request — "
          "usually an Authorization: Bearer <token> header.",
          ["Token expired (short-lived JWTs are the usual suspect)",
           "Token for the wrong environment (dev token against "
           "prod)",
           "Header stripped by a proxy or missing in this code path"],
          ["Decode the JWT and check exp/aud/iss claims",
           "Confirm the token was minted for this environment",
           "Check the captured request headers for Authorization"],
          "Refresh the token / fix the credential for this "
          "environment."),
    403: ("Forbidden (403)", "auth",
          "The credential is valid but not allowed to do this — "
          "the API expects the right scope/role, or the call from "
          "an allowed network.",
          ["Token lacks the required scope or role",
           "IP allowlist / WAF rule blocking this environment",
           "Resource belongs to a different tenant/account"],
          ["Compare token scopes against the endpoint's required "
           "scope in the spec",
           "Try the same call from an allowed network"],
          "Request the scope, or fix the network/tenant routing."),
    404: ("Not found (404)", "environment",
          "The API expects the exact base path + version + resource "
          "id from the contract.",
          ["Wrong environment base URL (dev vs staging vs prod)",
           "Missing version prefix (/api/v3) or an extra one",
           "Resource id from a different environment's database"],
          ["Compare the captured URL against the spec servers entry",
           "Verify the id exists in this environment"],
          "Fix the base URL / version prefix / id source."),
    405: ("Method not allowed (405)", "contract",
          "The path exists but not for this HTTP method.",
          ["Client uses POST where the contract defines PUT/PATCH",
           "Gateway rewrites or blocks the method"],
          ["Check the methods declared for this path in the spec"],
          "Use the contract method."),
    409: ("Conflict (409)", "environment",
          "The request conflicts with current server state — "
          "usually a duplicate or a stale version.",
          ["Retried create that already succeeded (no idempotency "
           "key)",
           "Optimistic-locking version mismatch"],
          ["Fetch the resource and compare state",
           "Check whether the first attempt actually succeeded"],
          "Make the call idempotent or refresh state before "
          "retrying."),
    415: ("Unsupported media type (415)", "contract",
          "The API expects Content-Type: application/json.",
          ["Client sends form-encoded or text/plain by default",
           "Header set on some code paths but not this one"],
          ["Inspect the captured Content-Type header"],
          "Set Content-Type: application/json explicitly."),
    422: ("Validation failed (422)", "contract",
          "The payload shape is right but values break business "
          "rules the schema alone does not express.",
          ["Cross-field rule (end before start, amount limits)",
           "Referenced entity in a state that forbids this"],
          ["Read the error body — 422s usually name the rule",
           "Reproduce with the exact captured payload"],
          "Fix the value, or surface the rule in the client UX."),
    429: ("Rate limited (429)", "environment",
          "The API expects callers to stay under a request budget "
          "and to back off when told.",
          ["Retry storm without backoff",
           "Shared API key across environments eating one quota",
           "Polling loop tighter than the documented interval"],
          ["Read Retry-After / X-RateLimit headers in the capture",
           "Count requests per minute from this client"],
          "Exponential backoff with jitter; cache; separate keys "
          "per environment."),
}


def _status_finding(status):
    if status in _STATUS_KNOWLEDGE:
        title, cat, exp, causes, checks, fix = \
            _STATUS_KNOWLEDGE[status]
        return _finding(title, cat, exp, causes, checks, fix)
    if status and 500 <= status < 600:
        return _finding(
            f"Server error ({status})", "environment",
            "The API itself failed; the contract cannot tell you "
            "more than that the fault is upstream.",
            ["Downstream dependency down (DB, queue, third-party "
             "API)",
             "Bad deploy or config in this environment only",
             "Payload triggers an unhandled path server-side"],
            ["Retry once — transient vs deterministic",
             "Check whether other endpoints fail too (environment "
             "vs endpoint)",
             "Correlate with the API owner's status/incident page"],
            "Escalate to the API owner with timestamp + request id; "
            "add client retry with backoff for idempotent calls.")
    if status and 300 <= status < 400:
        return _finding(
            f"Redirect ({status})", "environment",
            "The API is sending the client elsewhere — APIs usually "
            "should not redirect; browsers and login pages do.",
            ["Base URL moved (http->https, domain migration)",
             "Auth gateway redirecting to a login page",
             "Trailing-slash canonicalization"],
            ["Read the Location header in the capture",
             "Call the redirect target directly and compare"],
            "Point the client at the final URL; never follow login "
            "redirects from an API client.")
    if status == 0 or status is None:
        return _finding(
            "No response captured", "environment",
            "The request never completed — this is below the "
            "contract layer entirely.",
            ["CORS preflight blocked the real request (browser "
             "only)",
             "DNS/TLS failure, wrong host for the environment",
             "Timeout or connection reset"],
            ["Look for a failed OPTIONS preflight before this entry",
             "Resolve the host and check the certificate",
             "Try the same call outside the browser (curl) to "
             "separate CORS from network"],
            "Fix CORS allowlist / host / timeout, in that order of "
            "likelihood for browser clients.")
    return None


def _field_schema(spec, operation, violation):
    """Schema node for a violated field, mined from the spec."""
    if not spec or not operation:
        return {}
    from .spec import request_schema, response_schema
    from .validator import resolve_ref
    schema = request_schema(operation) if \
        violation.location == "request" else \
        response_schema(operation, 200)
    node = resolve_ref(spec, schema or {})
    for part in violation.field.split("."):
        part = part.split("[")[0]
        node = resolve_ref(spec, node.get("properties", {})
                           .get(part, {}))
        if not node:
            return {}
    return node


def _security_context(spec, operation):
    """Human summary of the auth this operation declares."""
    if not spec or not operation:
        return ""
    schemes = spec.get("components", {}).get("securitySchemes", {})
    parts = []
    for requirement in operation.get("security",
                                     spec.get("security", [])):
        for name, scopes in requirement.items():
            scheme = schemes.get(name, {})
            kind = scheme.get("type", "unknown")
            detail = f"{name} ({kind}"
            if kind == "apiKey":
                detail += f", header '{scheme.get('name')}'"
            if scopes:
                detail += f", scopes: {', '.join(scopes)}"
            flows = scheme.get("flows", {})
            for flow in flows.values():
                url = flow.get("tokenUrl") or \
                    flow.get("authorizationUrl")
                if url:
                    detail += f", auth endpoint {url}"
                    break
            parts.append(detail + ")")
    return "; ".join(parts)


def diagnose(entry: dict, violations: list, spec=None,
             operation=None) -> list:
    """Knowledge findings for one captured entry."""
    findings = []
    for v in violations:
        maker = _CONTRACT.get(v.kind)
        if maker:
            finding = maker(v)
            node = _field_schema(spec, operation, v)
            notes = []
            if node.get("description"):
                notes.append(f"Spec says: \"{node['description']}\"")
            if "example" in node:
                notes.append(f"Spec example: {node['example']!r}")
            if node.get("format"):
                notes.append(f"Format: {node['format']}")
            if notes:
                finding["expectation"] += " " + ". ".join(notes) + "."
            findings.append(finding)
    status = entry.get("status")
    # status knowledge only when the status itself signals trouble
    if status is None or status == 0 or status >= 300:
        finding = _status_finding(status)
        if finding:
            declared = (operation or {}).get("responses", {}) \
                .get(str(status), {})
            if declared.get("description"):
                finding["expectation"] += (
                    f" The spec declares this response as: "
                    f"\"{declared['description']}\".")
            if status in (401, 403):
                auth = _security_context(spec, operation)
                if auth:
                    finding["expectation"] += (
                        f" This operation declares: {auth}.")
                headers = {k.lower() for k in
                           entry.get("request_headers", {})}
                if "authorization" not in headers and \
                        "api_key" not in headers:
                    finding["likely_causes"].insert(
                        0, "No Authorization/api_key header in the "
                           "captured request at all")
            if status == 404 and spec and spec.get("servers"):
                servers = ", ".join(sv.get("url", "")
                                    for sv in spec["servers"])
                finding["expectation"] += (
                    f" Spec servers: {servers}. Captured URL: "
                    f"{entry.get('url', '')}.")
            findings.append(finding)
    # content-type signals
    req_headers = {k.lower(): val for k, val in
                   entry.get("request_headers", {}).items()}
    ctype = req_headers.get("content-type", "")
    if entry.get("request_json") is not None and ctype and \
            "json" not in ctype:
        findings.append(_finding(
            "JSON body sent with a non-JSON Content-Type",
            "contract",
            "The API expects Content-Type: application/json to "
            "parse the body.",
            ["HTTP client default (form-encoded) not overridden"],
            ["Inspect the captured Content-Type header"],
            "Set Content-Type: application/json."))
    res_mime = entry.get("response_mime", "") or ""
    if "html" in res_mime and status and status < 400:
        findings.append(_finding(
            "HTML response from an API endpoint", "environment",
            "The API should return JSON; HTML usually means a "
            "login page, WAF challenge, or error page from "
            "infrastructure in front of the API.",
            ["Auth gateway intercepting unauthenticated calls",
             "WAF/bot protection challenging this client",
             "Wrong host — hitting a web frontend, not the API"],
            ["Open the response body and identify whose page it is",
             "Compare the host against the spec servers entry"],
            "Fix auth/host so the request reaches the API itself."))
    total_ms = entry.get("time_ms")
    if total_ms and total_ms > 3000:
        findings.append(_finding(
            f"Slow response ({int(total_ms)} ms)", "environment",
            "Integration timeouts are usually set well under this; "
            "slow calls become failed calls under load.",
            ["Cold start / overloaded environment",
             "N+1 or unindexed query behind the endpoint",
             "Cross-region routing"],
            ["Compare timing across entries — all slow means "
             "environment, one slow means endpoint",
             "Check client timeout budget against p95, not average"],
            "Raise the issue with timings; set client timeouts from "
            "measured p95."))
    return findings


def diagnose_unmatched(entry: dict) -> list:
    """Diagnosis for entries matching no contract endpoint.

    Environment failures often happen before contract matching is
    possible: CORS preflights, blocked requests, redirects, gateway
    pages. Those still deserve an explanation.
    """
    findings = []
    req = {k.lower(): v for k, v in
           entry.get("request_headers", {}).items()}
    res = {k.lower(): v for k, v in
           entry.get("response_headers", {}).items()}
    status = entry.get("status")
    is_preflight = entry.get("method") == "OPTIONS" and \
        "access-control-request-method" in req
    if is_preflight:
        acao = res.get("access-control-allow-origin")
        if not acao:
            findings.append(_finding(
                "CORS preflight failed — browser blocked the call",
                "environment",
                "Before a cross-origin call with custom headers, "
                "the browser sends an OPTIONS preflight. The API "
                "must answer with Access-Control-Allow-Origin "
                "(and allow the method/headers) or the browser "
                "kills the real request before it is sent.",
                [f"Preflight got HTTP {status} with no "
                 "Access-Control-Allow-Origin header",
                 "API has no CORS configuration (common for "
                 "server-to-server APIs called from a browser)",
                 "Origin not on the API's CORS allowlist"],
                ["Read the preflight response headers in the "
                 "capture — look for Access-Control-Allow-*",
                 "Try the same call with curl: if it works there, "
                 "it is CORS, not the API",
                 "Check which Origin the browser sent"],
                "Add CORS configuration on the API for this origin, "
                "or route browser calls through your own backend. "
                "The API itself is probably fine."))
        else:
            findings.append(_finding(
                "CORS preflight passed", "environment",
                f"Preflight approved origin {acao}; the real "
                "request should follow.",
                ["If the real request still failed, the problem "
                 "is downstream of CORS"],
                ["Find the following non-OPTIONS entry"],
                "Debug the real request, not CORS."))
    findings += diagnose(entry, [])
    if not findings:
        findings.append(_finding(
            "No contract endpoint matched", "environment",
            "This traffic is outside the spec: different host, "
            "path, or API version than the contract describes.",
            ["Wrong environment base URL",
             "Spec is for a different API/version than the capture",
             "Third-party traffic (analytics, fonts) in the same "
             "capture"],
            ["Compare the captured URL against spec servers + "
             "paths",
             "Filter the capture to the API host before saving"],
            "Point the tool at the right spec, or ignore if this "
            "is third-party noise."))
    return findings
