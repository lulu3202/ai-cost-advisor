# AI Cost Advisor

Describe an AI use case in one line. The agent suggests the workload details for you to check, then recommends the cheapest model that fits, with its monthly cost and assumptions.

## Run it

You need [uv](https://docs.astral.sh/uv/) and an OpenAI API key.

```bash
cp .env.example .env      # then add your key to .env
uv run --env-file .env uvicorn advisor.web:main_app --factory
```

Open http://localhost:8000 and try:

> Support chatbot for an online shop, 10,000 calls a day

Run the tests with `uv run pytest`. They need no API key.

## How it works

| File | What it does |
|---|---|
| `advisor/agent.py` | The agent loop, Confirm/Cancel, and the check for invented dollar amounts |
| `advisor/tools.py` | The tools |
| `advisor/costs.py` | All the maths |
| `advisor/quotes.py` | Saved quotes: draft, then published, then withdrawn |
| `advisor/providers/` | Model providers |
| `pricing.json` | Prices and latency figures, each with its source and date |

Publishing marks a quote ready to send. It doesn't send anything.

## Change provider

Add one file, such as `advisor/providers/claude.py`, with a `create(model, options)` function (see `base.py`). Install that provider's package, add its key to `.env`, and update `[model]` in `config.toml`.

## Limits

- It runs on your own machine and has no login.
- Prices and latency are copied by hand into `pricing.json`, so they go out of date.
- One thinking-token count is used for every model and effort level. Real use varies, so measure it in a trial.
- Capability levels in `pricing.json` are our own judgement.
- Latency figures come from [Artificial Analysis](https://artificialanalysis.ai). They are benchmark averages, not guarantees. Its terms allow only personal, noncommercial use, so check with them before using this with customers.
