# Agent scorecard: ai-cost-advisor   Score: 15/25   Scope: full

Agent: chat agent that recommends the cheapest AI model for a workload and manages customer quotes; custom loop on the OpenAI Responses API; 7 tools (show_workload_form, get_prices, calculate_cost, compare_models, save_quote, publish_quote, withdraw_quote); writes estimates and quotes to SQLite.
Reviewed: ee567dd, 2026-12-11

## First fix

**D4 Model proposes, code decides:** the reply check remembers every successful tool for the whole chat, so once any quote is published the model can claim a different quote was published and the check lets it through → check each claim against the quote it names and its status as the tools returned it, and against actions in this request only, in `advisor/agent.py` (`_check_reply`).

## Pillar summary

| Pillar | Yes | Partial | No | N/A | Read more |
|---|---|---|---|---|---|
| Design | 3 | 2 | 0 | 0 | [Chapter 2: Design](https://devislabai.com) |
| Control | 3 | 2 | 0 | 0 | [Chapter 3: Control](https://devislabai.com) |
| Recover | 4 | 1 | 0 | 0 | [Chapter 4: Recover](https://devislabai.com) |
| Prove | 2 | 1 | 2 | 0 | [Chapter 5: Prove](https://devislabai.com) |
| Operate | 3 | 2 | 0 | 0 | [Chapter 6: Operate](https://devislabai.com) |

## Decisions

| ID | Decision | Verdict | Evidence (file:line) | Gap |
|---|---|---|---|---|
| D1 | Only the tools the job needs | Yes | `advisor/tools.py:41` seven narrow tools; `advisor/tools.py:88` unknown tool refused | — |
| D2 | Policy facts in config, enforced in code | Yes | `pricing.json` read and checked by `advisor/costs.py:39`; `advisor/tools.py:10` confirm list in code | — |
| D3 | Required step order enforced in the loop | Yes | `advisor/agent.py:218` `_check_order`; `tests/test_agent.py:110` | — |
| D4 | Model proposes, code decides | Partial | `advisor/agent.py:198` gated dispatch; `advisor/agent.py:174` claim check | Claim check uses chat-wide `succeeded` (`advisor/agent.py:66`), so a true claim about one quote covers a false claim about another |
| D5 | Expected behaviour written first | Partial | `tests/test_agent.py:110` never-cases as unit tests with a scripted model | No golden set of real requests with expected tool sequences |
| C1 | Kill switch before every call | Yes | `advisor/agent.py:199`, `advisor/agent.py:95`; `tests/test_agent.py:156` | — |
| C2 | Unrequested actions go to a person | Partial | publish and withdraw always go to a person (`advisor/tools.py:10`) | `save_quote` runs on any estimate and customer name, even ones the user never gave |
| C3 | High-impact actions wait for a yes | Yes | `advisor/agent.py:182` pause; `tests/test_agent.py:48` | — |
| C4 | Only a person can say yes | Partial | `advisor/quotes.py:89` approvals only from Confirm | No login: the approver isn't authenticated |
| C5 | The tool itself needs a real yes | Yes | `advisor/quotes.py:94` `_use_approval`; `tests/test_quotes.py:82` | — |
| R1 | Changes recorded where the model can't touch | Yes | `advisor/audit.py:20` append only; `advisor/quotes.py:67` | note: no tamper-evidence |
| R2 | Check the record, not the agent | Yes | `advisor/operate.py:50` report reads the audit log | — |
| R3 | One logged step to undo | Partial | `advisor/quotes.py:113` operator withdraw | A wrong draft quote can't be discarded |
| R4 | Putting back faces the same checks | Yes | `advisor/quotes.py:104` the only way to publish needs an approval | — |
| R5 | Undo rehearsed, nothing else changed | Yes | `tests/test_quotes.py:115` drill checks other quotes unchanged | — |
| P1 | One trace per request | Yes | `advisor/agent.py:89`, `advisor/agent.py:106`; `tests/test_agent.py:192` | — |
| P2 | Every refusal recorded and counted | Yes | `advisor/agent.py:231`, `advisor/agent.py:236` | — |
| P3 | Final answer checked against what ran | Partial | `advisor/agent.py:165` | Same bug as D4 |
| P4 | Tests scored in code against prior answers | No | — | No eval set or scorers that run the real model |
| P5 | pass^k, not pass@k | No | — | No repeated eval runs |
| O1 | A log no reset can erase | Yes | `advisor/audit.py:20`; `tests/test_quotes.py:108` | note: log is on one machine |
| O2 | Every change traces to who and why | Partial | `advisor/agent.py:74` requester on the request event | Requester is a chat id, not a login |
| O3 | Daily counts by type | Yes | `advisor/operate.py:23` | — |
| O4 | Plain rules flag what shouldn't exist | Yes | `advisor/operate.py:32`; `tests/test_operate.py:28` | — |
| O5 | Alerts reach a person; tests rerun on change | Partial | `.github/workflows/tests.yml:5` tests on push and daily | Nothing runs the operator report on a schedule or notifies anyone |

## Not checked

- Whether the GitHub Actions run actually emails anyone on failure (repo settings).
- Real-model behaviour: no OpenAI key was available in this session.
