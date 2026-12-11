# 07 Create the evals

Status: **built and unit-tested. Not yet run against the real model** (needs your OpenAI key; see step 08).

| Piece | File |
|---|---|
| Golden set: 10 dev + 4 held-out cases, including never-cases and messy input | `evals/golden_set.jsonl` |
| Graders, in code, weighted by error cost from the acceptance criteria | `evals/scorers.py` |
| Runner: fresh database per run, k repeats, pass^k, versioned results | `evals/run_evals.py` |
| Tests for the graders, with a scripted model | `tests/test_evals.py` |

```bash
uv run --env-file .env python -m evals.run_evals                  # dev, pass^3
uv run --env-file .env python -m evals.run_evals --split heldout  # before a release only
uv run --env-file .env python -m evals.run_evals --case G09       # one case
```

Every case is marked `"source": "written"`. The playbook asks for snapshots of production data; there is none yet. Shadow mode (step 10) is where real cases come from: each disagreement becomes a new golden case with `"source": "shadow"`.

Never tune the prompt on held-out cases. If a held-out case teaches you something, move it to dev and write a new held-out case.
