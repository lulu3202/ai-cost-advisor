"""Operator commands. They read the record, never the model.

    uv run python -m advisor.operate report              # what changed, daily counts, warnings
    uv run python -m advisor.operate withdraw Q-1234abcd "Wrong price" --operator you@example.com
    uv run python -m advisor.operate discard Q-1234abcd "Saved by mistake" --operator you@example.com
    uv run python -m advisor.operate smoke               # production smoke test: config, prices, database, key
    uv run python -m advisor.operate stop                # the agent runs no more tools
    uv run python -m advisor.operate start
"""

import argparse
import importlib
import os
import sys
from collections import Counter, defaultdict
from datetime import date

from advisor.config import ROOT, load_config
from advisor.costs import Workload, estimate, find_model, load_models
from advisor.quotes import QuoteStore

CHANGES = {"quote_saved", "quote_published", "quote_withdrawn", "quote_discarded"}


def changes(events: list[dict]) -> list[dict]:
    return [e for e in events if e["event"] in CHANGES]


def daily_counts(events: list[dict]) -> dict[str, Counter]:
    """Each day's events by type. Refusals are counted by kind, such as refused:stopped."""
    days: dict[str, Counter] = defaultdict(Counter)
    for e in events:
        name = f"refused:{e['kind']}" if e["event"] == "refused" else e["event"]
        days[e["time"][:10]][name] += 1
    return dict(days)


def find_problems(quotes: QuoteStore) -> list[str]:
    """Plain rules for quotes that shouldn't exist."""
    events = quotes.audit.read()
    saved = {e["quote_id"] for e in events if e["event"] == "quote_saved"}
    approvals = {e["approval_id"] for e in events if e["event"] == "approval_recorded"}
    published = {e["quote_id"] for e in events if e["event"] == "quote_published" and e["approval_id"] in approvals}
    withdrawn = {e["quote_id"] for e in events if e["event"] == "quote_withdrawn"}
    discarded = {e["quote_id"] for e in events if e["event"] == "quote_discarded"}
    problems = []
    for quote in quotes.all():
        if quote["id"] not in saved:
            problems.append(f"{quote['id']} was created outside the agent: no quote_saved event.")
        if quote["status"] in ("published", "withdrawn") and quote["id"] not in published:
            problems.append(f"{quote['id']} is {quote['status']} with no approved publish on record.")
        if quote["status"] == "withdrawn" and quote["id"] not in withdrawn:
            problems.append(f"{quote['id']} is withdrawn with no withdrawal on record.")
        if quote["status"] == "discarded" and quote["id"] not in discarded:
            problems.append(f"{quote['id']} is discarded with no discard on record.")
    return problems


def report(quotes: QuoteStore) -> int:
    events = quotes.audit.read()
    print("Changes:")
    for e in changes(events)[-20:]:
        who = e.get("operator") or e.get("approval_id") or ""
        print(f"  {e['time']}  {e['event']:<16} {e['quote_id']}  {who}  {e.get('reason') or ''}")
    print("\nDaily counts:")
    for day, counts in sorted(daily_counts(events).items()):
        print(f"  {day}: " + ", ".join(f"{name} {n}" for name, n in sorted(counts.items())))
    problems = find_problems(quotes)
    print("\nWarnings:" if problems else "\nWarnings: none")
    for problem in problems:
        print(f"  {problem}")
    return 1 if problems else 0  # a scheduler can alert on this


def smoke(config) -> int:
    """Playbook step 09: a production smoke test. Checks everything the app needs before people use it.

    It makes no model call and changes no quote. Exits 1 if any check fails.
    """
    checks = []

    def check(name, test):
        try:
            detail = test()
            checks.append((True, name, detail or ""))
        except Exception as error:  # report every failure, then stop
            checks.append((False, name, str(error)))

    check("config.toml loads", lambda: f"{config.provider} / {config.model}")
    check("pricing.json is valid", lambda: f"{len(load_models(config.pricing_file, config.latency_file))} models")
    check("the provider adapter exists", lambda: importlib.import_module(f"advisor.providers.{config.provider}") and "")
    check("the provider's API key is set", lambda: require_key(config.provider))
    check("the database opens", lambda: f"{len(QuoteStore(config.database).all())} quotes")
    check("the audit log is writable", lambda: QuoteStore(config.database).audit.record("smoke_test") or "")
    check("the stop switch is off", lambda: require_started(config.stop_file))
    check("a known workload prices correctly", known_answer)
    check(f"every price was read in the last {PRICE_MAX_AGE_DAYS} days", lambda: fresh_prices(config))

    for ok, name, detail in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{': ' + detail if detail else ''}")
    return 0 if all(ok for ok, _, _ in checks) else 1


PRICE_MAX_AGE_DAYS = 60


def fresh_prices(config) -> str:
    """Prices are copied by hand, so they drift. Old ones fail the smoke test."""
    today = date.today()
    old = [m["id"] for m in load_models(config.pricing_file)
           if (today - date.fromisoformat(m["retrieved"])).days > PRICE_MAX_AGE_DAYS]
    if old:
        raise RuntimeError(f"update these in pricing.json: {', '.join(old)}")
    return ""


KEYS = {"openai": "OPENAI_API_KEY", "claude": "ANTHROPIC_API_KEY"}


def require_key(provider: str) -> str:
    name = KEYS.get(provider)
    if name and not os.environ.get(name):
        raise RuntimeError(f"{name} is not set")
    return name or "unknown provider, not checked"


def require_started(stop_file) -> str:
    if stop_file and stop_file.exists():
        raise RuntimeError("the STOP file exists, so the agent will run no tools")
    return ""


def known_answer() -> str:
    """The seeded chatbot example on the test price list must cost exactly $465.00 a month."""
    models = load_models(ROOT / "tests" / "pricing.json")
    workload = Workload(calls_per_day=10_000, input_tokens=2_000, answer_tokens=500, thinking_tokens=0,
                        cache_hit_percent=50, mode="realtime")
    cost = estimate(find_model(models, "alpha-small"), workload, "off")["monthly_cost"]
    if cost != "$465.00":
        raise RuntimeError(f"expected $465.00, got {cost}")
    return cost


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="advisor.operate")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report")
    undo = commands.add_parser("withdraw")
    undo.add_argument("quote_id")
    undo.add_argument("reason")
    undo.add_argument("--operator", required=True)
    discard = commands.add_parser("discard")
    discard.add_argument("quote_id")
    discard.add_argument("reason")
    discard.add_argument("--operator", required=True)
    commands.add_parser("smoke")
    commands.add_parser("stop")
    commands.add_parser("start")
    args = parser.parse_args(argv)

    config = load_config()
    quotes = QuoteStore(config.database)
    if args.command == "report":
        return report(quotes)
    if args.command == "smoke":
        return smoke(config)
    if args.command == "withdraw":
        print(quotes.withdraw(args.quote_id, args.reason, operator=args.operator)["status"])
    elif args.command == "discard":
        print(quotes.discard(args.quote_id, args.reason, args.operator)["status"])
    elif args.command == "stop":
        config.stop_file.touch()
        quotes.audit.record("operator_stop")
        print("Stopped. The agent runs no tools until you run: uv run python -m advisor.operate start")
    else:
        config.stop_file.unlink(missing_ok=True)
        quotes.audit.record("operator_start")
        print("Started.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
