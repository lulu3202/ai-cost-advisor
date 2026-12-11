# 04 Design the agent platform

Status: **done for a solo, local tool.** Items marked planned are what a team version would add.

| Piece | Today | Planned for a team |
|---|---|---|
| Runtime | FastAPI + uvicorn on the user's machine, run with `uv` | A hosted container behind a login |
| Model provider | OpenAI Responses API through `advisor/providers/openai.py`. Any provider plugs in with one file exposing `create(model, options)` (`advisor/providers/base.py`) | A Claude adapter, so the provider is a config choice |
| Connections to company systems (MCP) | None needed: prices are a file, quotes a local database | An MCP server for the CRM, so a published quote reaches the deal record |
| Storage | SQLite `data/quotes.db` | A managed database |
| Record and observability | Append-only `data/audit.jsonl`, one trace id per request, with every model call, tool call, refusal and human decision | Export the same events to a tracing tool such as Arize Phoenix |
| Access control | Answers only localhost (`TrustedHostMiddleware` in `advisor/web.py`) | Login, so approvals and changes carry a real identity (scorecard C4, O2) |
| Kill switch | `STOP` file checked before every tool call (`uv run python -m advisor.operate stop`) | The same, as a database flag |

One platform, shared: for a solo project there's only one agent on it. The provider adapter and the audit log are the pieces another agent would reuse.
