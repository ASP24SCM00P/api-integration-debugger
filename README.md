# API & Integration Debugger

Catches contract drift between systems: compares real API traffic against
the OpenAPI contract and reports exactly what mismatched — renamed fields,
type changes, unknown enum values, missing required fields.

Detection is deterministic (no AI required). An LLM layer (planned) explains
root cause and drafts the fix. An MCP server (planned) lets coding agents
call it to verify their own integration work.

## Install and use

```bash
pip install git+https://github.com/ASP24SCM00P/api-integration-debugger.git
```

Capture traffic: browser DevTools → Network tab → reproduce the
integration problem → right-click → "Save all as HAR with content".
Get the API's OpenAPI spec (usually `/openapi.json` or
`/v3/api-docs`). Then:

```bash
contract-debugger --spec openapi.json --har traffic.har --html report.html
open report.html
```

Exit codes: 0 = clean, 1 = contract violations, 2 = nothing
matched the spec (unmatched entries still diagnosed) — so it drops
into CI as a contract-drift gate.

For coding agents, the same engine runs as an MCP server:
`contract-debugger-mcp` (see MCP section below).

## Quick start (slice 1: CLI validator)

No dependencies beyond Python 3.11+.

```bash
cd api-integration-debugger
PYTHONPATH=src python3 -m contract_debugger.cli \
  --spec examples/openapi.json \
  --har examples/traffic.har
```

The example traffic contains seeded integration bugs (string where an
integer belongs, a renamed field, an unsupported currency, a missing
response field). The CLI lists each violation and exits non-zero, so it can
gate a CI pipeline.

## Real example: Swagger Petstore

Pointed at the public Petstore contract (`examples/petstore.json`) and
captured traffic with two planted bugs (`examples/petstore.har`):

```bash
PYTHONPATH=src python3 -m contract_debugger.cli \
  --spec examples/petstore.json \
  --har examples/petstore.har
```

```
3 contract violation(s) across 1 matched entries (1 total):

  [request] POST /pet :: photoUrls (missing) expected present, got absent
  [request] POST /pet :: id (type) expected integer, got string 'not-a-number'
  [request] POST /pet :: status (enum) expected one of ['available', 'pending', 'sold'], got 'banana'
```

The `id` and `status` bugs were planted; `photoUrls` missing was not —
the contract requires it and the payload didn't send it. Exit code 1,
so this can gate a CI pipeline. If zero entries match any endpoint
(for example, a server base path like `/api/v3` that isn't stripped),
the CLI says so and exits 2 instead of reporting a false green.

## Capture your own traffic

Browser dev tools → Network tab → right-click → "Save all as HAR".
Export your API's OpenAPI spec as JSON. Point the CLI at both.

## Roadmap

1. ✅ CLI validator (spec + HAR → violations)
2. Web dashboard with expected-vs-actual diff view
3. LLM explainer (API key or Ollama; core works without it)
4. MCP server: `validate_payload`, `explain_failure`, `check_contract_drift`
5. Demo services (Spring Boot + Node) with toggleable seeded bugs

See [SPEC.md](SPEC.md) for the full design.

## Slice 2: HTML report

Add `--html report.html` to any run and the CLI also writes a
standalone report page: summary counts, a violation table
(expected vs actual), and the request/response payloads side by
side with violating fields highlighted. No server, no dependencies —
open the file in a browser or attach it to a CI run.

```bash
PYTHONPATH=src python3 -m contract_debugger.cli \
  --spec examples/petstore.json \
  --har examples/petstore.har \
  --html report.html
```

## Slice 3: MCP server (tool for coding agents)

The same validator as an MCP server, so a coding agent can check
its own integration work against the contract while it writes code.
Zero dependencies; speaks MCP over stdio.

```bash
PYTHONPATH=src python3 -m contract_debugger.mcp_server
```

Tools exposed: `validate_payload` (one payload vs one endpoint),
`check_contract_drift` (a HAR capture vs the spec), and
`explain_violation` (plain-English root cause + likely fix).

Example client config (Claude Code / Cursor style):

```json
{
  "mcpServers": {
    "contract-debugger": {
      "command": "python3",
      "args": ["-m", "contract_debugger.mcp_server"],
      "env": {"PYTHONPATH": "/path/to/api-integration-debugger/src"}
    }
  }
}
```

## Slice 4: knowledge layer in the report

Violations say *what* mismatched; integration debugging needs *why*.
The HTML report now adds a Diagnosis section per entry, from a
deterministic knowledge base (`knowledge.py`) over violation kind,
HTTP status, headers, content types, and timing:

- **What the API expects** — the contract/environment requirement
  in plain words
- **Likely causes** — contract drift vs environment: expired or
  wrong-environment tokens (401), scope/IP blocks (403), wrong
  base URL or version prefix (404), rate limits (429), upstream
  failure (5xx), login-page HTML from a gateway, CORS/no-response,
  slow calls that become timeouts
- **Check next** — how to verify each cause from the capture
- **Fix** — the concrete next action

## Slice 5: spec-mined knowledge

Diagnosis now reads the spec itself, not just generic rules:
security schemes (a 401 names this API's actual auth flow and
required scopes, and flags a missing Authorization header in the
capture), field descriptions/examples/formats quoted into
expectations, declared error-response descriptions, and spec
server URLs compared against the captured URL on 404.

## Slice 6: diagnose unmatched entries

Environment failures often happen before contract matching is
possible. Entries matching no endpoint are now diagnosed instead of
skipped: CORS preflight failures (OPTIONS without
Access-Control-Allow-Origin — the browser killed the real request),
blocked/no-response calls, redirects, gateway HTML, and plain
wrong-spec/wrong-environment traffic.

## Slice 7: hover glossary (Dumb It Down, in the report)

Beginners stall on words like "preflight" mid-diagnosis. Glossary
terms in the report get a dotted underline; hovering or tapping
shows a plain-English explanation — meaning first, no word salad —
with a tiny diagram where it helps (preflight). Terms live in
`glossary.py` and are meant to be edited as real users ask
questions.

## Benchmark

27/30 seeded integration problems caught and explained (90%) —
see [BENCHMARK.md](BENCHMARK.md) for method and the 3 known gaps
(format validation, loose-schema unknown fields, numeric bounds).

## Slice 9: cross-entry pattern detection

Single entries say what failed; the sequence says why. The report
now opens with Session patterns: auth cliff (credential expired
mid-session), rate-limit onset, systematic drift on one field,
latency degradation, and every-call-failed environment suspicion —
each with evidence, meaning, and fix.
