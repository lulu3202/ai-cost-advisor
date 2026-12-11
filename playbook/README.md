# The AI Cost Advisor through Anthropic's 13-step agent playbook

This folder walks the Cost Advisor through the playbook in ["How Anthropic's engineers turn ideas into AI agents"](https://claude.com/blog/how-anthropics-engineers-turn-ideas-into-ai-agents) (5 phases, 13 steps), after scoring it with the [Trustworthy Agent Scorecard](https://github.com/lulu3202/trustworthy-agent-scorecard).

**Score: 15/25 before, 22/25 after.** See [`scorecards/`](scorecards/).

| # | Phase | Step | Status | Where |
|---|---|---|---|---|
| 01 | Prioritize | Prioritize the use case | Done | [01-prioritize.md](01-prioritize.md) |
| 02 | Discover and design | Discover the use case | Partly done: baseline metrics planned | [02-discover.md](02-discover.md) |
| 03 | Discover and design | Design the agent architecture | Done | [03-architecture.md](03-architecture.md) |
| 04 | Discover and design | Design the agent platform | Done for local use | [04-platform.md](04-platform.md) |
| 05 | Discover and design | Design the acceptance criteria | Done and locked | [05-acceptance-criteria.md](05-acceptance-criteria.md), `evals/acceptance_criteria.toml` |
| 06 | Build, evaluate, prove | Build the agent prototype | Done | [06-prototype.md](06-prototype.md) |
| 07 | Build, evaluate, prove | Create the evals | Built, not yet run on the real model | [07-evals.md](07-evals.md), `evals/` |
| 08 | Build, evaluate, prove | Hillclimb on the evals | Planned: needs an API key | [08-hillclimb.md](08-hillclimb.md) |
| 09 | Build, evaluate, prove | Set up the prod environment | Done for local use | [09-prod-environment.md](09-prod-environment.md) |
| 10 | Build, evaluate, prove | Run in production shadow mode | Built, no real cases yet | [10-shadow-mode.md](10-shadow-mode.md), `evals/shadow.py` |
| 11 | Go live | Finalize go-live sign-off | Planned: a record to fill in | [11-go-live-signoff.md](11-go-live-signoff.md) |
| 12 | Sustain | Plan the rollout | Planned | [12-rollout.md](12-rollout.md) |
| 13 | Sustain | Maintain the agent | Partly done | [13-maintain.md](13-maintain.md) |

The order this was done in: score first, fix the scorecard's gaps in code, then walk the steps, then score again. The scorecard fixes made several steps real (05, 07, 09, 10) instead of paperwork.
