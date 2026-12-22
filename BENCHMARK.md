# Benchmark

30 seeded integration problems, one captured entry each, run
against the Swagger Petstore contract. A case passes if the tool
flags the violation or produces a diagnosis naming the right
failure.

**Result: 27/30 caught and explained (90%).**

Run it yourself:

```bash
PYTHONPATH=src python3 benchmark/run_benchmark.py
```

Coverage by category: contract drift (missing/type/enum/nested/
response shape), auth and status failures (401/403/404/405/409/
415/422/429/5xx), environment (redirect to login, status 0
blocked, HTML instead of JSON, slow response, wrong
Content-Type), and unmatched traffic (CORS preflight failure,
third-party noise).

## Known gaps (the 3 misses, on purpose)

- **Format validation** — `shipDate: "not-a-date"` passes; the
  validator does not yet check `format: date-time` etc.
- **Unknown fields in loose schemas** — when the spec omits
  `additionalProperties: false`, extra fields are not flagged.
  Arguably correct (the contract allows them), reported here so
  the choice is explicit.
- **Numeric bounds** — `quantity: -5` passes; `minimum`/`maximum`
  are not yet checked.

These three are the next validator slice.
