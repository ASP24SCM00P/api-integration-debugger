# API & Integration Debugger

[![tests](https://github.com/ASP24SCM00P/api-integration-debugger/actions/workflows/tests.yml/badge.svg)](https://github.com/ASP24SCM00P/api-integration-debugger/actions/workflows/tests.yml)

Catches contract drift between systems: compares real API traffic against
the OpenAPI contract and reports exactly what mismatched — renamed fields,
type changes, unknown enum values, missing required fields.

Detection and diagnosis are deterministic (no AI required): a
knowledge layer explains likely root cause in plain English, and an
MCP server lets coding agents verify their own integration work.

## Install and use

```bash
pip install contract-debugger
```

Specs can be JSON or YAML. YAML needs the optional extra:
`pip install 'contract-debugger[yaml]'`

Capture traffic: browser DevTools → Network tab → reproduce the
integration problem → right-click → "Save all as HAR with content".
Then run it one of two ways — the tool picks the mode from whether
you give it a spec:

**You have the API's OpenAPI spec** (usually `/openapi.json` or
`/v3/api-docs`) — contract mode. Every call is checked against the
contract: missing fields, wrong types, unknown enum values.

```bash
contract-debugger --spec openapi.json --har traffic.har --html report.html
open report.html
```

**No spec, or the docs are wrong/missing** — just leave `--spec`
out. The tool diagnoses environment problems (auth failures, CORS
preflights, rate limits, HTML-instead-of-JSON, slow calls, session
patterns) and learns the API's shape from your successful calls,
flagging calls that break that pattern. Inferred findings are
labeled "inferred, no contract" — they describe what the API
actually does, not what a contract promises.

```bash
contract-debugger --har traffic.har --html report.html
open report.html
```

Rule of thumb: spec if you have one (stronger checks), no spec if
you don't (still catches the failures that happen before the
contract even matters).

**Drift detection over time:** save the API's inferred shape as a
baseline, then compare a later capture against it. Renamed fields,
type changes, and new enum values are reported as drift, and drift
fails the run (exit 1) so CI catches it.

```bash
contract-debugger --har traffic.har --save-snapshot snapshot.json
# later, with a fresh capture:
contract-debugger --har traffic2.har --compare-snapshot snapshot.json
```

Exit codes: 0 = clean, 1 = contract violations, 2 = nothing
matched the spec (unmatched entries still diagnosed) — so it drops
into CI as a contract-drift gate.

For coding agents, the same engine runs as an MCP server:
`contract-debugger-mcp` (see MCP section below).

## Try the bundled example

No dependencies beyond Python 3.9+.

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

- LLM explainer for cases the deterministic rules don't cover
  (core works without it)
- Demo services with toggleable seeded bugs
- Evidence-linked findings and a feedback loop

See [SPEC.md](SPEC.md) for the full design.

## HTML report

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

## MCP server (tool for coding agents)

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

## Diagnosis: the knowledge layer

Violations say *what* mismatched; integration debugging needs *why*.
The HTML report adds a Diagnosis section per entry, from a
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

## Spec-mined diagnosis

Diagnosis reads the spec itself, not just generic rules:
security schemes (a 401 names this API's actual auth flow and
required scopes, and flags a missing Authorization header in the
capture), field descriptions/examples/formats quoted into
expectations, declared error-response descriptions, and spec
server URLs compared against the captured URL on 404.

## Unmatched entries are diagnosed too

Environment failures often happen before contract matching is
possible. Entries matching no endpoint are diagnosed instead of
skipped: CORS preflight failures (OPTIONS without
Access-Control-Allow-Origin — the browser killed the real request),
blocked/no-response calls, redirects, gateway HTML, and plain
wrong-spec/wrong-environment traffic.

## Hover glossary

Beginners stall on words like "preflight" mid-diagnosis. Glossary
terms in the report get a dotted underline; hovering or tapping
shows a plain-English explanation — meaning first, no word salad —
with a tiny diagram where it helps (preflight). Terms live in
`glossary.py` and are meant to be edited as real users ask
questions.

## Benchmark

30/30 seeded integration problems caught and explained —
see [BENCHMARK.md](BENCHMARK.md) for method and history.

## Cross-entry pattern detection

Single entries say what failed; the sequence says why. The report
opens with Session patterns: auth cliff (credential expired
mid-session), rate-limit onset, systematic drift on one field,
latency degradation, and every-call-failed environment suspicion —
each with evidence, meaning, and fix.


## Report a miss

If the tool diagnoses something wrong, generate a scrubbed report
and paste it into a GitHub issue:

```bash
contract-debugger --har traffic.har --report-miss miss.md
```

Field names, values, and URL paths are replaced with placeholders —
structure only. **Read the file before posting it** and describe
what the right diagnosis was. Each real miss becomes a benchmark
case, which is how the tool gets better.
