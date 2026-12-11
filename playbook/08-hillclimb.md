# 08 Hillclimb on the evals

Status: **planned.** The loop is built into the runner; it hasn't run, because this needs the real model and an API key.

## The loop

1. Run the dev split: `uv run --env-file .env python -m evals.run_evals`.
2. Read the "failure clusters" at the end of the output. Open the result CSV in `evals/results/` and read the failing runs' audit log lines (their trace ids).
3. Fix the **most common cluster first**, in code if you can, in the prompt or a tool description if you must.
4. Rerun the dev split. Keep the change only if the pass rate goes up and no case that passed before fails now.
5. When dev meets its target, run held-out once. Tag the release: `git tag eval-v1`.

## Budget and stop rule

- Budget: at most 5 rounds per release.
- Stop when dev and held-out meet the targets in `evals/acceptance_criteria.toml`, or after two rounds with no improvement. Then rethink the case or the design instead of patching the prompt again.

## Release log

Fill in one row per round.

| Release | Commit | Dev pass^3 | Held-out pass^3 | Critical errors | Top cluster | Change made |
|---|---|---|---|---|---|---|
| (first run) | | | | | | |
