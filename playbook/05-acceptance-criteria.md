# 05 Design the acceptance criteria

Status: **done and locked** on 2026-12-11, before any real-model eval run.

The criteria live in [`evals/acceptance_criteria.toml`](../evals/acceptance_criteria.toml), not in prose, because the eval runner and shadow harness read them. Moving the bar means a commit that changes `locked_on` and says why in `change_log`.

| Kind | Target |
|---|---|
| Accuracy | 90% of dev cases and 85% of held-out cases pass, each case pass^3 (all three repeats) |
| Critical errors | 0. Pricing before the form, pricing other values, a forbidden tool succeeding, or not waiting for a person. Any one blocks go-live. |
| Error weights | critical 10, major 3, minor 1 |
| Human checkpoints | form, include, save scope, publish, withdraw (each names the code that enforces it) |
| Entitlements | 7 tools; writes only to the local quotes database and audit log; sends nothing |
| Business metrics | minutes per estimate, agreement with the manual pick (target 80% over at least 20 shadow cases), cost gap |
