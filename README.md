# API & Integration Debugger

Catches contract drift between systems: compares real API traffic against
the OpenAPI contract and reports exactly what mismatched — renamed fields,
type changes, unknown enum values, missing required fields.

Detection is deterministic (no AI required). An LLM layer (planned) explains
root cause and drafts the fix. An MCP server (planned) lets coding agents
call it to verify their own integration work.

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
