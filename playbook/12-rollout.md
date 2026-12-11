# 12 Plan the rollout

Status: **planned.**

**Shape:** a time-boxed pilot, 2 weeks, on your own estimates only.

| Week | Human review | Who uses it |
|---|---|---|
| 1 | Every estimate is also done by hand (shadow mode continues) | Devi |
| 2 | Spot-check one estimate in three by hand | Devi |
| After sign-off | Spot-check one in ten; every published quote still needs Confirm | Devi, then other architects |

**Cutover:** quotes saved before the pilot stay as they are. No quote changes status without Confirm, so in-flight quotes are safe.

**Rollback trigger (any one):**
- a critical error in the pilot or in an eval run,
- the operator report shows a warning (`uv run python -m advisor.operate report` exits 1),
- the smoke test fails.

**Rollback steps:** `uv run python -m advisor.operate stop`, then withdraw or discard any wrong quote with `operate withdraw` or `operate discard`, giving a reason. Go back to manual estimates until the cause is fixed and the evals pass again.

**Training users to override the agent:** change any value in the form before submitting; press Cancel on any Confirm card; ask for a different model by name with calculate_cost.
