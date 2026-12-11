# 09 Set up the prod environment

Status: **done for local use.** For a solo tool, "production" is the machine the architect uses for real quotes.

| Item | How |
|---|---|
| Credentials | `.env` with `OPENAI_API_KEY` (never committed) |
| Model pinned | `[model] name` in `config.toml`; a change reruns the evals in CI (`.github/workflows/evals.yml`) |
| Access control | Localhost only (`advisor/web.py`). Login: planned (scorecard C4, O2) |
| Trigger and UI | The chat page at http://localhost:8000 |
| Smoke test | `uv run --env-file .env python -m advisor.operate smoke` |

The smoke test checks, without calling the model or touching a quote: the config loads, prices are valid and less than 60 days old, the provider adapter and its key exist, the database opens, the audit log is writable, the stop switch is off, and a known workload prices to exactly $465.00 on the test price list. It exits 1 if any check fails.
