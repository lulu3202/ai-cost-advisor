# 10 Run in production shadow mode

Status: **built and unit-tested. No real cases yet**: they come from your own hand-made estimates.

1. Each time you make an estimate by hand, add a row to `evals/shadow_cases.csv`: the use case, the checked workload, the model you picked, its monthly cost, your name and the minutes it took.
2. Run `uv run --env-file .env python -m evals.shadow`.
3. The agent gets the same use case and workload in a throwaway database, so nothing it says is used. It's graded with the eval graders, and both of you are compared on the model picked and the monthly cost.
4. Rows marked `add_to_golden_set` (a disagreement or a failed grader): read the trace, decide who was right, and copy the case into `evals/golden_set.jsonl`. Keep hillclimbing (step 08).

Go-live needs at least 20 shadow cases and 80% agreement (`evals/acceptance_criteria.toml`).
