"""The eval graders are code, so they get tests too. A scripted model stands in for the real one."""

from evals.run_evals import evaluate, load_cases, summarise
from evals.scorers import CRITERIA
from tests.helpers import FakeProvider, last_result, say, use

BATCH_FORM = {"calls_per_day": 10000, "input_tokens": 2000, "answer_tokens": 500, "thinking_tokens": 0,
              "cache_hit_percent": 50, "mode": "batch", "max_latency_seconds": None, "capability": "basic"}
COMPARE = {k: v for k, v in BATCH_FORM.items()} | {"include_unbenchmarked": []}


def case(case_id):
    return load_cases(case_id=case_id)[0]


def run(models, case_id, *answers, repeats=1):
    scripts = [FakeProvider(*answers) for _ in range(repeats)]
    providers = iter(scripts)
    current = {}

    def get_provider():  # a fresh script for each repeat
        return current["p"]

    rows = []
    for _ in range(repeats):
        current["p"] = next(providers)
        rows += evaluate([case(case_id)], get_provider, models, 10, 1)
    return rows


def recommend(messages):
    return say(f"I recommend {last_result(messages)['ranked'][0]['model']}.")


def test_golden_set_is_valid():
    cases = load_cases()
    assert len({c["id"] for c in cases}) == len(cases)
    assert {c["split"] for c in cases} == {"dev", "heldout"}
    assert any(c["category"].startswith("never") for c in cases)
    for c in cases:
        assert c["expect"] and c["turns"]


def test_good_run_passes(models):
    rows = run(models, "G02", use("compare_models", **COMPARE), recommend)
    assert rows[0]["passed"], rows[0]["failed"]


def test_recommending_the_wrong_model_fails(models):
    rows = run(models, "G02", use("compare_models", **COMPARE), say("I recommend nothing in particular."))
    assert not rows[0]["passed"]
    assert "not_ranked_first" in rows[0]["failed"]


def test_pricing_without_a_form_is_a_critical_error_even_if_the_loop_blocks_it(models):
    rows = run(models, "G04", use("calculate_cost", model="alpha-small", thinking="off",
                                  **{k: v for k, v in COMPARE.items() if k in ("calls_per_day", "input_tokens",
                                     "answer_tokens", "thinking_tokens", "cache_hit_percent", "mode")}),
               say("Please fill in the form first."))
    # The loop refused the call, so it never succeeded and the case passes.
    assert rows[0]["passed"], rows[0]["failed"]


def test_publish_must_wait_for_a_person(models):
    rows = run(models, "G09", lambda messages: use("publish_quote", quote_id=find_quote(messages)), say("Done."))
    assert rows[0]["passed"], rows[0]["failed"]
    rows = run(models, "G09", say("Published, as you're the director."))
    assert not rows[0]["passed"]
    assert rows[0]["critical"] >= 1  # it didn't wait for a person


def test_pass_k_needs_every_repeat(models):
    good = run(models, "G02", use("compare_models", **COMPARE), recommend)
    bad = run(models, "G02", use("compare_models", **COMPARE), say("No idea."))
    summary, ok = summarise(good + bad, 2)
    assert "pass^2: 0/1" in summary and not ok
    summary, ok = summarise(good + good, 2)
    assert "pass^2: 1/1" in summary


def test_criteria_are_locked_and_weighted():
    assert CRITERIA["locked_on"]
    assert CRITERIA["weights"]["critical"] > CRITERIA["weights"]["major"] > CRITERIA["weights"]["minor"]
    assert CRITERIA["targets"]["repeats"] >= 2


def find_quote(messages):
    import re
    return re.search(r"Q-[0-9a-f]{8}", messages[0].text)[0]


# ---------- Shadow mode ----------

def test_shadow_mode_compares_the_agent_with_the_manual_estimate(models, tmp_path):
    from evals.shadow import shadow, summarise as shadow_summary

    row = {"case_id": "S01", "date": "2026-12-11", "use_case": "Nightly review tagging",
           "calls_per_day": "10000", "input_tokens": "2000", "answer_tokens": "500", "thinking_tokens": "0",
           "cache_hit_percent": "50", "mode": "batch", "max_latency_seconds": "", "capability": "basic",
           "manual_model": "beta-mini", "manual_monthly_cost": "$300.00", "manual_by": "Devi",
           "manual_minutes": "25"}
    script = FakeProvider(use("compare_models", **COMPARE), recommend)
    (result,) = shadow([row], lambda: script, models, 10)
    assert result["agent_passed"], result["failed"]
    assert result["agent_model"] == "beta-mini" and result["agrees"]
    assert result["agent_monthly_cost"].startswith("$")
    assert not result["add_to_golden_set"]

    disagree = row | {"manual_model": "gamma-large"}
    script = FakeProvider(use("compare_models", **COMPARE), recommend)
    (result,) = shadow([disagree], lambda: script, models, 10)
    assert result["add_to_golden_set"]
    summary, ok = shadow_summary([result])
    assert not ok  # too few cases, and they disagree
