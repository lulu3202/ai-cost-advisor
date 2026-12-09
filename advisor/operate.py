"""Operator commands. They read the record, never the model.

    uv run python -m advisor.operate report              # what changed, daily counts, warnings
    uv run python -m advisor.operate withdraw Q-1234abcd "Wrong price" --operator you@example.com
    uv run python -m advisor.operate stop                # the agent runs no more tools
    uv run python -m advisor.operate start
"""

import argparse
import sys
from collections import Counter, defaultdict

from advisor.config import load_config
from advisor.quotes import QuoteStore

CHANGES = {"quote_saved", "quote_published", "quote_withdrawn"}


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
    problems = []
    for quote in quotes.all():
        if quote["id"] not in saved:
            problems.append(f"{quote['id']} was created outside the agent: no quote_saved event.")
        if quote["status"] in ("published", "withdrawn") and quote["id"] not in published:
            problems.append(f"{quote['id']} is {quote['status']} with no approved publish on record.")
        if quote["status"] == "withdrawn" and quote["id"] not in withdrawn:
            problems.append(f"{quote['id']} is withdrawn with no withdrawal on record.")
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="advisor.operate")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report")
    undo = commands.add_parser("withdraw")
    undo.add_argument("quote_id")
    undo.add_argument("reason")
    undo.add_argument("--operator", required=True)
    commands.add_parser("stop")
    commands.add_parser("start")
    args = parser.parse_args(argv)

    config = load_config()
    quotes = QuoteStore(config.database)
    if args.command == "report":
        return report(quotes)
    if args.command == "withdraw":
        print(quotes.withdraw(args.quote_id, args.reason, operator=args.operator)["status"])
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
