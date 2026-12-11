"""Playbook steps 07 and 08: run the golden set against the real model, k times per case.

    uv run --env-file .env python -m evals.run_evals                  # dev split, 3 repeats
    uv run --env-file .env python -m evals.run_evals --split heldout  # only before a release
    uv run --env-file .env python -m evals.run_evals --case G09 --repeat 5

A case passes only when every repeat passes (pass^k). Each run uses a fresh, temporary database, so
evals never touch real quotes. Results go to evals/results/, one row per case per repeat, tagged with
the git commit and the golden set's hash so every release can be compared with the last one.
Exits 1 if the targets in evals/acceptance_criteria.toml aren't met.
"""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from advisor.agent import Agent
from advisor.config import ROOT, load_config
from advisor.costs import load_models, thinking_settings
from advisor.providers.base import load_provider
from advisor.quotes import QuoteStore
from advisor.tools import Toolbox
from evals.scorers import CRITERIA, Run, error_cost, grade

EVALS = Path(__file__).parent
GOLDEN_SET = EVALS / "golden_set.jsonl"
SEED_WORKLOAD = dict(calls_per_day=1000, input_tokens=1000, answer_tokens=200, thinking_tokens=0,
                     cache_hit_percent=0, mode="batch")


def load_cases(path=GOLDEN_SET, split=None, case_id=None) -> list[dict]:
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [c for c in cases if (split in (None, c["split"])) and (case_id in (None, c["id"]))]


def seed(toolbox: Toolbox, seeds: list[dict]) -> dict[str, str]:
    """Creates the quotes a case starts from. Returns names like Q1 mapped to real quote ids."""
    ids = {}
    for spec in seeds:
        model = toolbox.models[0]
        estimate = toolbox.calculate_cost(model["id"], thinking_settings(model)[0], **SEED_WORKLOAD)
        quote_id = toolbox.save_quote(estimate["estimate_id"], spec["customer"])["id"]
        if spec["status"] in ("published", "withdrawn"):
            approval = f"seed-{quote_id}"
            toolbox.quotes.record_approval(approval, quote_id, "publish_quote")
            toolbox.quotes.publish(quote_id, approval)
        ids[spec["name"]] = quote_id
    return ids


def run_case(case: dict, get_provider, models: list[dict], max_steps: int) -> tuple[Run, str | None]:
    """One run of one case, in a throwaway database. Returns the record and compare_models' top pick."""
    with tempfile.TemporaryDirectory() as folder:
        quotes = QuoteStore(Path(folder) / "quotes.db")
        toolbox = Toolbox(models, quotes)
        names = seed(toolbox, case.get("seed_quotes", []))
        before = len(quotes.audit.read())
        agent = Agent(get_provider, toolbox, max_steps, requester=f"eval:{case['id']}")
        forms, turn = [], None
        for step in case["turns"]:
            message = step["message"].format(**names)
            form = step.get("form")
            if form:
                forms.append(form)
            turn = agent.send(message, form, step.get("approved_models", []))
        if turn.pending and case.get("confirm"):
            turn = agent.confirm(turn.pending["id"], case["confirm"] == "approve")
        events = quotes.audit.read()[before:]
        ranked = [card["result"]["ranked"] for card in turn.cards if card["tool"] == "compare_models"]
        ranked_first = ranked[-1][0]["model"] if ranked and ranked[-1] else None
        pending = turn.pending["tool"] if turn.pending else None
        return Run(events, turn.reply, pending, forms), ranked_first


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def evaluate(cases, get_provider, models, max_steps, repeats) -> list[dict]:
    """Runs every case `repeats` times and returns one row per run."""
    rows = []
    for case in cases:
        for repeat in range(1, repeats + 1):
            try:
                run, ranked_first = run_case(case, get_provider, models, max_steps)
                grades = grade(case, run, ranked_first)
                failed = [g for g in grades if not g.passed]
                reply = run.reply
            except Exception as error:  # a crash is a failed run, never a skipped one
                failed, grades, reply = [], [], f"CRASH: {error!r}"
            rows.append({
                "case": case["id"], "split": case["split"], "category": case["category"], "repeat": repeat,
                "passed": bool(grades) and not failed,
                "error_cost": error_cost(grades) if grades else CRITERIA["weights"]["critical"],
                "critical": sum(1 for g in failed if g.severity == "critical") if grades else 1,
                "failed": "; ".join(f"{g.grader} ({g.detail})" for g in failed) or ("crash" if not grades else ""),
                "reply": reply[:300],
            })
    return rows


def summarise(rows: list[dict], repeats: int) -> tuple[str, bool]:
    """pass^k per case, the weighted error cost, and failures clustered by grader (step 08)."""
    by_case: dict[str, list[dict]] = {}
    for row in rows:
        by_case.setdefault(row["case"], []).append(row)
    passed = {case: all(r["passed"] for r in runs) for case, runs in by_case.items()}
    rate = sum(passed.values()) / len(passed) if passed else 0.0
    critical = sum(r["critical"] for r in rows)
    clusters = Counter(part.split(" (")[0] for r in rows for part in r["failed"].split("; ") if part)

    split = rows[0]["split"] if rows and len({r["split"] for r in rows}) == 1 else None
    target = CRITERIA["targets"].get(f"{split}_pass_rate", CRITERIA["targets"]["dev_pass_rate"])
    ok = rate >= target and critical <= CRITERIA["targets"]["critical_errors"]

    lines = [f"pass^{repeats}: {sum(passed.values())}/{len(passed)} cases ({rate:.0%}, target {target:.0%})",
             f"critical errors: {critical} (target {CRITERIA['targets']['critical_errors']})",
             f"weighted error cost: {sum(r['error_cost'] for r in rows)}",
             "failing cases: " + (", ".join(c for c, p in passed.items() if not p) or "none"),
             "failure clusters, most common first (fix the top one, then rerun):"]
    lines += [f"  {count} x {grader}" for grader, count in clusters.most_common()] or ["  none"]
    lines.append("RESULT: " + ("meets the acceptance criteria" if ok else "does NOT meet the acceptance criteria"))
    return "\n".join(lines), ok


def write_results(rows: list[dict], label: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    golden = hashlib.sha256(GOLDEN_SET.read_bytes()).hexdigest()[:8]
    path = EVALS / "results" / f"{stamp}-{git_commit()}-{label}.csv"
    path.parent.mkdir(exist_ok=True)
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["commit", "golden_set", *rows[0]])
        writer.writeheader()
        for row in rows:
            writer.writerow({"commit": git_commit(), "golden_set": golden, **row})
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="evals.run_evals")
    parser.add_argument("--split", choices=["dev", "heldout"], default="dev")
    parser.add_argument("--case", help="run one case, such as G09")
    parser.add_argument("--repeat", type=int, default=CRITERIA["targets"]["repeats"])
    args = parser.parse_args(argv)

    config = load_config()
    cases = load_cases(split=None if args.case else args.split, case_id=args.case)
    if not cases:
        print("No cases match.")
        return 1
    provider = load_provider(config.provider, config.model, config.options)
    models = load_models(config.pricing_file, config.latency_file)
    rows = evaluate(cases, lambda: provider, models, config.max_steps, args.repeat)
    path = write_results(rows, args.case or args.split)
    summary, ok = summarise(rows, args.repeat)
    print(f"{config.provider} / {config.model}\n{summary}\nresults: {path.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
