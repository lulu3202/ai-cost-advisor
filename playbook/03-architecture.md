# 03 Design the agent architecture

Status: **done** (this is how the code works today).

## The process with the agent in it

```
User: one-line use case
  -> agent proposes show_workload_form (guesses marked as guesses)
  -> PERSON checks and submits the form                     [checkpoint: form]
  -> agent calls compare_models / calculate_cost            [code blocks other values: _check_order]
  -> code ranks models (costs.py); agent explains the first one
  -> reply check: every amount, quote id and claim must match the tools   [_check_reply]
  -> (optional) PERSON presses Include for unbenchmarked models            [checkpoint: include]
  -> (optional) save_quote: customer the user named -> runs;
                 customer nobody named -> PERSON confirms                 [checkpoint: save scope]
  -> (optional) publish / withdraw -> PERSON presses Confirm              [checkpoint: publish, withdraw]
Operator: stop switch, report, withdraw, discard (advisor/operate.py)
```

## Triggers, tools and decision points

| Item | Design |
|---|---|
| Trigger | A person sends a chat message in the local web page (`advisor/web.py`) |
| Tools | 7, all narrow: show_workload_form, get_prices, calculate_cost, compare_models, save_quote, publish_quote, withdraw_quote (`advisor/tools.py`) |
| Decision points in code | Step order (`_check_order`), save scope (`_check_save`), Confirm for publish and withdraw (`_run_waiting_calls`), reply check (`_check_reply`), stop switch (`_stopped`) |
| Escalation | Anything the agent can't price or do goes back to the user in plain words; operator commands for anything wrong after the fact |
| Sub-agents | None. One small agent is enough. |
