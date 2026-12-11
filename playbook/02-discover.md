# 02 Discover the use case: Agent Requirement Document (ARD)

Status: **partly done.** The workflow and requirements below are written. The baseline metrics are **planned**: they need timed manual estimates, which shadow mode (step 10) collects.

## Current workflow (before the agent)

1. The architect hears the use case from the customer.
2. They guess the workload: calls a day, tokens per call, cache hit rate, real-time or batch, capability.
3. They open each provider's pricing page and copy prices into a spreadsheet.
4. They work out the monthly cost for a few models and pick the cheapest that fits.
5. They write the quote and send it.

Pain points: steps 3 and 4 are slow and error-prone; prices go out of date; nobody records why a model was picked.

## Baseline metrics (to record in `evals/shadow_cases.csv`)

| Metric | How it's measured | Baseline |
|---|---|---|
| Minutes per estimate | `manual_minutes` column, timed by hand | Planned: fill in from real estimates |
| Model picked | `manual_model` column | Planned |
| Monthly cost | `manual_monthly_cost` column | Planned |

## Requirements

- **Users:** solution architects. One at a time, on their own machine.
- **Input:** a one-line use case, then a form the user checks.
- **Output:** the cheapest model that fits, its monthly cost, the cost breakdown and the assumptions. Optionally a saved quote.
- **Must:** never price a value the user hasn't checked; copy every amount from a tool; quotes change only with a person's Confirm.
- **Must not:** send anything to a customer; calculate in the model; use a model with no latency benchmark in a real-time ranking without the user's Include.
- **Provider:** OpenAI today, switchable through `advisor/providers/` (see step 04).
