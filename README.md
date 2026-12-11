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
| `advisor/quotes.py` | Saved quotes and approvals: draft, then published, then withdrawn |
| `advisor/audit.py` | The append-only audit log |
| `advisor/operate.py` | Operator commands |
| `advisor/providers/` | Model providers |
| `evals/` | Golden set, graders, eval runner and shadow mode |
| `playbook/` | The 13 playbook steps and the scorecards |
| `pricing.json` | Prices, each with its source and date |
| `latency.json` | Latency figures, kept out of git (see below) |

Publishing marks a quote ready to send. It doesn't send anything.

## Operate it

Everything the agent does is written to `data/audit.jsonl`, which the app only ever adds to.

```bash
uv run python -m advisor.operate report      # what changed, daily counts, warnings (exits 1 on a warning)
uv run python -m advisor.operate withdraw Q-1234abcd "Wrong price" --operator you@example.com
uv run python -m advisor.operate discard Q-1234abcd "Saved by mistake" --operator you@example.com
uv run --env-file .env python -m advisor.operate smoke   # checks config, prices, key and database
uv run python -m advisor.operate stop        # the agent runs no more tools
uv run python -m advisor.operate start
```

Publishing and withdrawing need a person to press Confirm. The quote tools check for that approval themselves. Saving a quote for a customer you never named also waits for Confirm.

## Evals and the playbook

```bash
uv run --env-file .env python -m evals.run_evals     # golden set against the real model, pass^3
uv run --env-file .env python -m evals.shadow        # compare with your own hand-made estimates
```

The targets are locked in `evals/acceptance_criteria.toml`. The walk through Anthropic's 13-step agent playbook, and the scorecards before and after, are in [`playbook/`](playbook/README.md).

## Change provider

Add one file, such as `advisor/providers/claude.py`, with a `create(model, options)` function (see `base.py`). Install that provider's package, add its key to `.env`, and update `[model]` in `config.toml`.

## Limits

- It runs on your own machine and has no login.
- Prices and latency are copied by hand into `pricing.json`, so they go out of date.
- One thinking-token count is used for every model and effort level. Real use varies, so measure it in a trial.
- Capability levels in `pricing.json` are our own judgement.
- Latency figures are benchmark averages, not guarantees.

## Latency figures

Real-time ranking needs each model's time to first answer token. This repo doesn't include them, because the source we used, [Artificial Analysis](https://artificialanalysis.ai), allows only personal, noncommercial use of its data. Without them, the agent asks before including any model in a real-time ranking.

To add your own, create `latency.json`, which git ignores:

```json
{"models": {
  "gpt-6-luna": [
    {"effort": "none", "metric": "time_to_first_answer_token", "seconds": 1.1,
     "source_url": "https://example.com/where-you-read-it", "retrieved": "2026-12-07"}
  ]
}}
```

Use one entry per effort level. For reasoning models, use time to first answer token, not time to first token.
