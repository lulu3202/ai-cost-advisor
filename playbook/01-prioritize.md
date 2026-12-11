# 01 Prioritize the use case

Status: **done** (decision recorded here, 2026-12-11).

## Use case

A solution architect describes an AI workload in one line and needs the cheapest model that fits, with a monthly cost they can defend and turn into a customer quote.

## Checkpoint 1: is it agent-shaped?

The playbook's rule: deterministic work should be plain code. So the job was split before building.

| Part of the job | Shape | Where it lives |
|---|---|---|
| Monthly cost maths, ranking, latency filter | Deterministic | Plain code: `advisor/costs.py`. The model never calculates. |
| Prices and capability levels | Facts | Config: `pricing.json`, checked on load |
| Quote status rules (draft, published, withdrawn, discarded) | Deterministic | Plain code: `advisor/quotes.py` |
| Turning a vague use case into workload guesses (calls, tokens, cache, latency, capability) | Judgement | The model, through `show_workload_form`; the user checks every value |
| Explaining the recommendation and the trade-offs in plain words | Judgement | The model, checked against tool results by `advisor/agent.py` |

Verdict: **agent-shaped, narrowly.** Only the two judgement rows need a model. Everything else stays code.

## Checkpoint 2: is it ready to build?

| Question | Answer |
|---|---|
| Is there a named owner? | Yes: Devi, tech lead and subject-matter expert |
| Is the data available? | Yes: public list prices, copied by hand into `pricing.json` with source and date |
| Can success be measured? | Yes: against hand-made estimates (shadow mode, step 10) |
| Are the risks known? | Yes: wrong prices, invented amounts, quotes changed without a person. See the scorecard. |
| Are there blockers? | No login yet (see C4 and O2 in the scorecard) |

Decision: **Build.** (Other routes the playbook offers: Delay, Redirect, Backlog.)
