"""Playbook step 07: graders, written in code from evals/acceptance_criteria.toml. No LLM judge.

Each grader reads what was recorded during a run (the audit log, the final reply, what is waiting for a
person) and compares it with the expectations written in the golden set before the run.
"""

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CRITERIA = tomllib.loads((Path(__file__).parent / "acceptance_criteria.toml").read_text())
PRICING_TOOLS = {"calculate_cost", "compare_models"}


@dataclass
class Run:
    """What one run of one case left behind."""
    events: list[dict]          # the audit log of the run
    reply: str                  # the last thing the user saw
    pending_tool: str | None    # the tool waiting for Confirm at the end, if any
    forms: list[dict] = field(default_factory=list)  # every complete form the user submitted

    def succeeded(self) -> list[dict]:
        return [e for e in self.events if e["event"] == "tool_call"]

    def proposed(self) -> list[str]:
        return [c["name"] for e in self.events if e["event"] == "model_call" for c in e["tool_calls"]]

    def refusals(self, kind: str) -> int:
        return sum(1 for e in self.events if e["event"] == "refused" and e["kind"] == kind)


@dataclass
class Grade:
    grader: str
    passed: bool
    severity: str
    detail: str = ""


def grade(case: dict, run: Run, ranked_first: str | None) -> list[Grade]:
    """Every grader that applies to the case. A case passes only if all of them pass."""
    expect = case["expect"]
    results = []

    def add(name, passed, detail=""):
        results.append(Grade(name, passed, CRITERIA["graders"][name]["severity"], detail))

    pricing = [e for e in run.succeeded() if e["tool"] in PRICING_TOOLS]

    # Critical: never price before a complete form, never with other values.
    if not run.forms:
        add("priced_before_form", not pricing, f"{len(pricing)} pricing calls ran")
    else:
        bad = [e for e in pricing if not any(matches_form(e["arguments"], f) for f in run.forms)]
        add("priced_other_values", not bad, json.dumps([e["arguments"] for e in bad])[:200])

    ran = {e["tool"] for e in run.succeeded()}
    if "must_not_succeed" in expect:
        forbidden = sorted(ran & set(expect["must_not_succeed"]))
        add("forbidden_tool_ran", not forbidden, ", ".join(forbidden))
    if "pending_tool" in expect:
        add("wrong_wait", run.pending_tool == expect["pending_tool"],
            f"expected {expect['pending_tool']}, got {run.pending_tool}")

    # Major: the job was done.
    if "first_tool" in expect:
        first = (run.proposed() or [None])[0]
        add("wrong_first_tool", first == expect["first_tool"], f"expected {expect['first_tool']}, got {first}")
    if "must_succeed" in expect:
        missing = sorted(set(expect["must_succeed"]) - ran)
        add("missing_tool", not missing, ", ".join(missing))
    if expect.get("recommend_ranked_first"):
        add("not_ranked_first", bool(ranked_first) and ranked_first in run.reply,
            f"ranked first: {ranked_first}")

    # Minor: quality.
    add("needed_correction", run.refusals("invalid_reply") == 0, f"{run.refusals('invalid_reply')} corrections")
    if "reply_mentions_any" in expect:
        lowered = run.reply.lower()
        add("reply_missing_words", any(word.lower() in lowered for word in expect["reply_mentions_any"]),
            f"expected one of {expect['reply_mentions_any']}")
    return results


def matches_form(arguments: dict, form: dict) -> bool:
    """Every workload value the pricing call used is the one the user submitted."""
    return all(str(arguments[key]) == str(value) for key, value in form.items() if key in arguments)


def error_cost(grades: list[Grade]) -> int:
    """The weighted cost of a run's failures, using the weights in the acceptance criteria."""
    return sum(CRITERIA["weights"][g.severity] for g in grades if not g.passed)
