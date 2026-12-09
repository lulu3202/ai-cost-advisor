import json
from dataclasses import replace
from decimal import Decimal

import pytest

from advisor.config import load_config
from advisor.costs import BENCHMARK_NOTE, CostError, Workload, check_model, compare, estimate, find_model, load_models
from tests.conftest import PRICING
from tests.helpers import CHATBOT

CHAT = Workload(**CHATBOT)
BATCH = replace(CHAT, mode="batch")


def ranking(result):
    return [(e["model"], e["monthly_cost"]) for e in result["ranked"]]


def reasons(result):
    return {m["model"]: m["reason"] for m in result["left_out"]}


# ---------- The seeded example ----------

def test_cost_breakdown(models):
    result = estimate(find_model(models, "alpha-small"), CHAT, "off")
    assert result["monthly_cost"] == "$465.00"
    assert result["breakdown"] == {"uncached_input": "$150.00", "cached_input": "$15.00", "answer": "$300.00", "thinking": "$0.00"}


def test_realtime_skips_the_cheapest_because_it_is_too_slow(models):
    result = compare(models, CHAT, "basic", 2)
    assert ranking(result) == [("alpha-small", "$465.00"), ("gamma-large", "$3,240.00")]
    assert "too slow" in reasons(result)["beta-mini"]
    assert [e["model"] for e in result["ask_user_whether_to_include"]] == ["delta-nano"]


def test_unbenchmarked_model_is_ranked_once_the_user_agrees(models):
    result = compare(models, CHAT, "basic", 2, ["delta-nano"])
    assert ranking(result)[0] == ("delta-nano", "$279.00")
    assert result["ranked"][0]["latency_warning"] == "latency not benchmarked"
    assert result["ask_user_whether_to_include"] == []


def test_batch_ignores_latency(models):
    result = compare(models, BATCH, "basic")
    assert ranking(result) == [("beta-mini", "$93.00"), ("alpha-small", "$232.50")]
    assert reasons(result) == {"delta-nano": "no batch price", "gamma-large": "no batch price"}


# ---------- Edge cases ----------

@pytest.mark.parametrize("cache, cost", [(0, "$600.00"), (100, "$330.00")])
def test_cache_extremes(models, cache, cost):
    assert estimate(find_model(models, "alpha-small"), replace(CHAT, cache_hit_percent=cache), "off")["monthly_cost"] == cost


def test_missing_cached_price_uses_full_price(models):
    model = find_model(models, "alpha-small")
    model["prices"]["realtime"]["cached_input"] = None
    result = estimate(model, CHAT, "off")
    assert result["monthly_cost"] == "$600.00"
    assert any("No cached price" in a for a in result["assumptions"])


@pytest.mark.parametrize("change", [
    {"calls_per_day": 0}, {"input_tokens": -1}, {"cache_hit_percent": 101}, {"mode": "sometimes"},
    {"answer_tokens": "500"}, {"answer_tokens": None}, {"answer_tokens": True}, {"thinking_tokens": -1}, {"answer_tokens": Decimal("NaN")},
])
def test_bad_workloads_are_refused(change):
    with pytest.raises((CostError, ArithmeticError)):
        Workload(**{**CHATBOT, **change})


def test_requests_too_large_for_the_listed_prices(models):
    result = compare(models, replace(CHAT, input_tokens=100_001), "basic", 2)
    assert result["ranked"] == []
    assert "only cover" in reasons(result)["alpha-small"]


def test_capability_and_nothing_fitting(models):
    assert ranking(compare(models, CHAT, "advanced", 2)) == [("gamma-large", "$3,240.00")]
    assert compare(models, CHAT, "advanced", 1)["ranked"] == []


def test_realtime_needs_a_latency_limit(models):
    with pytest.raises(CostError):
        compare(models, CHAT, "basic")


# ---------- Thinking ----------

def test_thinking_on_and_off_are_priced_separately(models):
    model = find_model(models, "beta-mini")
    model["latency"].append({**model["latency"][0], "effort": "none", "seconds": Decimal("1.2")})
    result = compare([model], replace(CHAT, thinking_tokens=300), "basic", 5)
    assert [(e["thinking"], e["monthly_cost"], e["breakdown"]["thinking"]) for e in result["ranked"]] == [
        ("off", "$186.00", "$0.00"), ("on", "$258.00", "$72.00")]

    result = compare([model], replace(CHAT, thinking_tokens=300), "basic", 2)
    assert [e["thinking"] for e in result["ranked"]] == ["off"]
    assert "too slow with thinking on" in reasons(result)["beta-mini"]


def test_model_that_cannot_think_is_never_charged_for_it(models):
    thinking = replace(CHAT, thinking_tokens=300)
    assert estimate(find_model(models, "alpha-small"), thinking, "off")["monthly_cost"] == "$465.00"
    with pytest.raises(CostError):
        estimate(find_model(models, "alpha-small"), thinking, "on")


def test_zero_thinking_warns_when_a_model_always_thinks(models):
    result = estimate(find_model(models, "beta-mini"), BATCH, "on")
    assert any("probably too low" in a for a in result["assumptions"])


# ---------- Latency ----------

def test_latency_shows_source_date_and_note(models):
    result = compare(models, CHAT, "basic", 2)
    figure = result["ranked"][0]["latency"][0]
    assert (figure["source_url"], figure["retrieved"]) == ("https://example.com/alpha-small", "2026-12-07")
    assert result["latency_note"] == BENCHMARK_NOTE


def test_only_fast_enough_effort_levels_are_listed(models):
    model = find_model(models, "beta-mini")
    model["latency"].append({**model["latency"][0], "effort": "none", "seconds": Decimal("1.2")})
    top = compare(models, CHAT, "basic", 2)["ranked"][0]
    assert top["model"] == "beta-mini"
    assert [f["effort"] for f in top["latency"]] == ["none"]
    assert top["thinking"] == "off"


def test_reasoning_model_must_use_time_to_first_answer_token(models):
    model = find_model(models, "beta-mini")
    model["latency"][0]["metric"] = "time_to_first_token"
    with pytest.raises(ValueError, match="time_to_first_answer_token"):
        check_model(model)


def test_real_pricing_file_is_valid():
    config = load_config()
    assert load_models(config.pricing_file, config.latency_file)


def test_latency_figures_can_come_from_their_own_file(tmp_path):
    figure = {"effort": "low", "metric": "time_to_first_answer_token", "seconds": 4.0,
              "source_url": "https://example.com/beta", "retrieved": "2026-12-07"}
    latency_file = tmp_path / "latency.json"
    latency_file.write_text(json.dumps({"models": {"beta-mini": [figure]}}))
    models = load_models(PRICING, latency_file)
    assert find_model(models, "beta-mini")["latency"][0]["seconds"] == 4
    assert find_model(models, "alpha-small")["latency"] == []
