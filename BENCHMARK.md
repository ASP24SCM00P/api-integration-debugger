# Benchmark

30 seeded integration problems, one captured entry each, run
against the Swagger Petstore contract. A case passes if the tool
flags the violation or produces a diagnosis naming the right
failure.

**Result: 30/30 caught and explained (100%)** as of 0.3.0 (27/30 in 0.2.0).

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

## Gaps closed in 0.3.0

- **Format validation** — `date-time`, `date`, `email`, `uuid`,
  `uri`, `hostname` formats are now checked.
- **Unknown fields** — always flagged as drift; when the schema
  allows additional properties, the finding says so explicitly.
- **Numeric bounds** — `minimum`/`maximum` (incl. exclusive),
  string length, and `pattern` are now checked.
