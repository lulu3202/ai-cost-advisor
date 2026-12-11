# 13 Maintain the agent

Status: **partly done.** The release checks run in CI; the daily report is a one-line cron job you set up on your machine (planned).

**Owner:** Devi (tech lead and SME), named before go-live.

## Every change goes through the same release process

Any change to code, prompt, tools, model or prices:
1. `uv run pytest` (runs in CI on every push and daily: `.github/workflows/tests.yml`).
2. Evals, dev then held-out, pass^3 (`.github/workflows/evals.yml` reruns them when the prompt, tools, model setting, prices or golden set change, once you add the `OPENAI_API_KEY` secret).
3. `uv run --env-file .env python -m advisor.operate smoke`.
4. A model upgrade is a change like any other: edit `config.toml`, rerun all three.

## What to watch

| Signal | How |
|---|---|
| Wrong or unapproved quotes | `uv run python -m advisor.operate report` (exits 1 on a warning) |
| Refusals and changes per day | the same report, "Daily counts" |
| Price drift | the smoke test fails when any price is more than 60 days old |
| Quality drift | shadow mode on a sample of real estimates; add disagreements to the golden set |
| Cost per case | planned: the audit log doesn't record token usage yet |

Daily report on your machine (planned; macOS or Linux cron, 9 am):

```
0 9 * * * cd ~/ai-cost-advisor && uv run python -m advisor.operate report || echo "Cost Advisor warning" | mail -s "Cost Advisor" you@example.com
```

## Keep instructions in sync with the SOP

When your manual estimating process changes, update `advisor/prompt.md` and the golden set in the same commit, then rerun the evals.
