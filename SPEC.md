# API & Integration Debugger — Spec

## Problem
Systems break at integration boundaries: payloads drift from contracts
(renamed fields, type changes, new enum values, missing required fields),
and debugging means reading raw logs across teams. AI coding agents write
code fast and in isolation, which increases contract drift. No single agent
sees the whole traffic picture.

## Positioning
Contract observability, not code fixing. Deterministic detection first;
LLM explains root cause and drafts the fix. Exposed as an MCP server so
coding agents can call it to verify their own integration work.

## Users / use cases
1. Frontend–backend integration debugging from real traffic (HAR/logs).
2. API drift detection after a deploy (live payloads vs contract).
3. Third-party API changes breaking an integration.
4. Internal microservice contract disagreement.
5. AI agents verifying integration code via MCP before declaring done.

## Architecture
- **Core validator (deterministic, no AI):** OpenAPI spec + captured traffic
  (HAR file, gateway logs, JSON request/response pairs) → violations list.
  Checks: required fields, types, enums, unknown fields, status codes.
- **LLM explainer:** per violation, plain-English root cause + drafted fix.
  AI explains; detection never depends on the model.
- **Interfaces:** CLI (CI), web dashboard (diff view), MCP server
  (`validate_payload`, `explain_failure`, `check_contract_drift`).
- **Demo services:** one Spring Boot, one Node, seeded integration bugs
  toggleable on/off for a 2-minute demo.

## Build slices (ship each before starting the next)
1. **CLI validator** — spec + HAR in, violations out. Demoable alone. ← current
2. Web dashboard with expected-vs-actual diff view.
3. LLM explainer (API key or Ollama local; core works without it).
4. MCP server wrapper.

## Measured result (resume metric)
Seed ~30 known integration bugs across the demo services. Report detection
rate and time-to-diagnosis vs manual log reading.
Target bullet: "Built contract-drift debugger (Python, MCP) detecting
X/30 seeded integration faults; median diagnosis Y min vs Z manual."

## Non-goals
- Generic "AI fixes my code" (owned by Cursor/Copilot).
- Full API gateway / traffic proxy in v1 (HAR + logs first).
- Auth/CORS deep inspection in slice 1 (status/header checks later).
