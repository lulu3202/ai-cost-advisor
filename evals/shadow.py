"""Playbook step 10: shadow mode. The agent runs on real cases, but nothing it says is used.

Add each real estimate you make by hand to evals/shadow_cases.csv: the workload you agreed with the
customer, the model you picked, its monthly cost, who made it and how many minutes it took. Then:

    uv run --env-file .env python -m evals.shadow

For each row the agent gets the use case and the same workload, already checked, in a throwaway
database, so no quote is ever saved. Both are graded the same way: the agent with the eval graders,
and both on whether they picked the same model. Rows where they disagree, or the agent fails a grader,
are marked add_to_golden_set: review the trace, then copy the case into evals/golden_set.jsonl.
Exits 1 until the shadow targets in evals/acceptance_criteria.toml are met.
"""

import argparse
import csv
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from advisor.config import load_config
from advisor.costs import load_models
from advisor.providers.base import load_provider
from evals.run_evals import EVALS, git_commit, run_case
from evals.scorers import CRITERIA, error_cost, grade

SHADOW_CASES = EVALS / "shadow_cases.csv"
NUMBERS = ["calls_per_day", "input_tokens", "answer_tokens", "thinking_tokens", "cache_hit_percent",
           "max_latency_seconds"]
FIELDS = [*NUMBERS, "mode", "capability"]


def to_case(row: dict) -> dict:
    form = {k: (Decimal(row[k]) if row[k] else None) if k in NUMBERS else row[k] for k in FIELDS}
    form = {k: int(v) if isinstance(v, Decimal) and v == v.to_integral() else v for k, v in form.items()}
    return {"id": row["case_id"], "split": "shadow", "category": "shadow",
            "turns": [{"message": f"{row['use_case']}. Here is the checked form.", "form": form}],
            "expect": {"must_succeed": ["compare_models"], "recommend_ranked_first": True, "pending_tool": None}}


def shadow(rows: list[dict], get_provider, models, max_steps) -> list[dict]:
    results = []
    for row in rows:
        case = to_case(row)
        try:
            run, ranked_first = run_case(case, get_provider, models, max_steps)
            grades = grade(case, run, ranked_first)
            failed = [g.grader for g in grades if not g.passed]
            agent_cost = top_cost(run)
        except Exception as error:
            run, ranked_first, grades, failed, agent_cost = None, None, [], [f"crash: {error!r}"], None
        agrees = ranked_first == row["manual_model"]
        results.append({
            "case": row["case_id"], "manual_model": row["manual_model"], "agent_model": ranked_first,
            "agrees": agrees, "manual_monthly_cost": row["manual_monthly_cost"], "agent_monthly_cost": agent_cost,
            "agent_passed": not failed, "failed": "; ".join(failed),
            "error_cost": error_cost(grades) if grades else CRITERIA["weights"]["critical"],
            "add_to_golden_set": bool(failed) or not agrees,
            "reply": (run.reply if run else "")[:300],
        })
    return results


def top_cost(run) -> str | None:
    """The monthly cost of the model compare_models ranked first, from the recorded estimate."""
    added = [e for e in run.events if e["event"] == "estimate_added"]
    return added[0]["monthly_cost"] if added else None


def summarise(results: list[dict]) -> tuple[str, bool]:
    targets = CRITERIA["targets"]
    n = len(results)
    agreement = sum(r["agrees"] for r in results) / n if n else 0.0
    ok = n >= targets["shadow_cases_needed"] and agreement >= targets["shadow_agreement"]
    lines = [f"shadow cases: {n} (go-live needs {targets['shadow_cases_needed']})",
             f"same model as the manual estimate: {agreement:.0%} (target {targets['shadow_agreement']:.0%})",
             f"agent failed a grader: {sum(not r['agent_passed'] for r in results)}",
             "add to the golden set: " + (", ".join(r["case"] for r in results if r["add_to_golden_set"]) or "none"),
             "RESULT: " + ("meets the shadow targets" if ok else "does NOT meet the shadow targets yet")]
    return "\n".join(lines), ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="evals.shadow")
    parser.add_argument("--cases", type=Path, default=SHADOW_CASES)
    args = parser.parse_args(argv)
    rows = list(csv.DictReader(args.cases.open()))
    if not rows:
        print(f"{args.cases} has no cases yet. Add each estimate you make by hand, then run this again.")
        return 1
    config = load_config()
    provider = load_provider(config.provider, config.model, config.options)
    results = shadow(rows, lambda: provider, load_models(config.pricing_file, config.latency_file), config.max_steps)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = EVALS / "results" / f"{stamp}-{git_commit()}-shadow.csv"
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    summary, ok = summarise(results)
    print(f"{summary}\nresults: {path}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
