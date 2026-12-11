# 06 Build the agent prototype

Status: **done** (the prototype existed before this playbook run; this round hardened it).

| Playbook ingredient | In this repo |
|---|---|
| System prompt | `advisor/prompt.md` |
| Tools | `advisor/tools.py` |
| Knowledge | `pricing.json` (prices, capability, source, date) and optional `latency.json` |
| Skills | None needed |
| The loop | `advisor/agent.py` |
| A demo for the SME | `uv run --env-file .env uvicorn advisor.web:main_app --factory`, then open http://localhost:8000 |

Try: "Support chatbot for an online shop, 10,000 calls a day".
