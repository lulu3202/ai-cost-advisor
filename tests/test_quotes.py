import pytest

from advisor.quotes import QuoteError
from advisor.tools import ToolError, parse_arguments
from tests.helpers import CHATBOT, COMPARE


@pytest.fixture
def quote(toolbox):
    estimate = toolbox.calculate_cost("alpha-small", "off", **CHATBOT)
    return toolbox.save_quote(estimate["estimate_id"], "Acme")


def test_draft_published_withdrawn(quotes, quote):
    assert quote["status"] == "draft"
    assert quote["estimate"]["monthly_cost"] == "$465.00"
    assert quotes.publish(quote["id"])["status"] == "published"
    withdrawn = quotes.withdraw(quote["id"], "Wrong price")
    assert (withdrawn["status"], withdrawn["withdraw_reason"]) == ("withdrawn", "Wrong price")


def test_steps_cannot_be_repeated_or_skipped(quotes, quote):
    with pytest.raises(QuoteError):
        quotes.withdraw(quote["id"], "Still a draft")
    quotes.publish(quote["id"])
    with pytest.raises(QuoteError):
        quotes.publish(quote["id"])
    quotes.withdraw(quote["id"], "Wrong price")
    with pytest.raises(QuoteError):
        quotes.publish(quote["id"])


def test_quote_needs_a_real_estimate_and_a_customer(toolbox):
    with pytest.raises(QuoteError):
        toolbox.save_quote("E-invented", "Acme")
    estimate = toolbox.calculate_cost("alpha-small", "off", **CHATBOT)
    with pytest.raises(QuoteError):
        toolbox.save_quote(estimate["estimate_id"], "  ")


def test_latency_figures_stay_out_of_quotes(toolbox):
    top = toolbox.compare_models(**COMPARE)["ranked"][0]
    assert top["latency"]
    assert "latency" not in toolbox.save_quote(top["estimate_id"], "Acme")["estimate"]


@pytest.mark.parametrize("name, raw", [
    ("delete_everything", "{}"),
    ("publish_quote", "not json"),
    ("publish_quote", "[]"),
    ("publish_quote", "{}"),
    ("publish_quote", '{"quote_id": 5}'),
    ("publish_quote", '{"quote_id": "Q-1", "approved": true}'),
    ("calculate_cost", '{"model": "alpha-small"}'),
    ("calculate_cost", '{"model": "alpha-small", "thinking": "off", "thinking_tokens": 0, "calls_per_day": NaN, "input_tokens": 1, '
                       '"answer_tokens": 1, "cache_hit_percent": 0, "mode": "batch"}'),
])
def test_bad_tool_arguments_are_refused(name, raw):
    with pytest.raises(ToolError):
        parse_arguments(name, raw)
