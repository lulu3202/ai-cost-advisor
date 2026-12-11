from uuid import uuid4

import pytest

from advisor.quotes import QuoteError, QuoteStore
from advisor.tools import ToolError, parse_arguments
from tests.helpers import CHATBOT, COMPARE


def approve(quotes, quote_id, action):
    """What happens when a person presses Confirm."""
    approval_id = f"A-{uuid4().hex}"
    quotes.record_approval(approval_id, quote_id, action)
    return approval_id


def publish(quotes, quote_id):
    return quotes.publish(quote_id, approve(quotes, quote_id, "publish_quote"))


def withdraw(quotes, quote_id, reason):
    return quotes.withdraw(quote_id, reason, approve(quotes, quote_id, "withdraw_quote"))


@pytest.fixture
def quote(toolbox):
    estimate = toolbox.calculate_cost("alpha-small", "off", **CHATBOT)
    return toolbox.save_quote(estimate["estimate_id"], "Acme")


def test_draft_published_withdrawn(quotes, quote):
    assert quote["status"] == "draft"
    assert quote["estimate"]["monthly_cost"] == "$465.00"
    assert publish(quotes, quote["id"])["status"] == "published"
    withdrawn = withdraw(quotes, quote["id"], "Wrong price")
    assert (withdrawn["status"], withdrawn["withdraw_reason"]) == ("withdrawn", "Wrong price")


def test_steps_cannot_be_repeated_or_skipped(quotes, quote):
    with pytest.raises(QuoteError):
        withdraw(quotes, quote["id"], "Still a draft")
    publish(quotes, quote["id"])
    with pytest.raises(QuoteError):
        quotes.publish(quote["id"], "A-again")
    withdraw(quotes, quote["id"], "Wrong price")
    with pytest.raises(QuoteError):
        publish(quotes, quote["id"])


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


# ---------- The tool itself needs a real yes ----------

def test_publish_and_withdraw_refuse_without_a_matching_approval(toolbox, quotes, quote):
    other = toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], "Beta")
    for approval_id in [None, "A-invented", approve(quotes, other["id"], "publish_quote"),
                        approve(quotes, quote["id"], "withdraw_quote")]:
        with pytest.raises(QuoteError, match="needs a person's approval"):
            toolbox.publish_quote(quote["id"], approval_id)
    assert quotes.get(quote["id"])["status"] == "draft"

    approval_id = approve(quotes, quote["id"], "publish_quote")
    toolbox.publish_quote(quote["id"], approval_id)
    with pytest.raises(QuoteError):  # an approval works once
        toolbox.publish_quote(quote["id"], approval_id)
    with pytest.raises(QuoteError, match="needs a person's approval"):
        toolbox.withdraw_quote(quote["id"], "No approval")


# ---------- Recover: the record, and an undo drill ----------

def test_every_change_is_in_the_audit_log(toolbox, quotes, quote):
    publish(quotes, quote["id"])
    withdraw(quotes, quote["id"], "Wrong price")
    events = [e["event"] for e in quotes.audit.read()]
    for event in ["estimate_added", "quote_saved", "approval_recorded", "quote_published", "quote_withdrawn"]:
        assert event in events


def test_audit_log_survives_a_restart(tmp_path, quotes, quote):
    before = quotes.audit.path.read_bytes()
    QuoteStore(quotes.path)  # what happens when the app starts again
    QuoteStore(quotes.path)
    assert quotes.audit.path.read_bytes() == before


def test_undo_drill_changes_only_the_wrong_quote(toolbox, quotes):
    ids = [toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], name)["id"]
           for name in ["Acme", "Beta", "Gamma"]]
    for quote_id in ids[:2]:
        publish(quotes, quote_id)
    before = {q: quotes.get(q) for q in ids}

    quotes.withdraw(ids[0], "Wrong price", operator="ops@example.com")  # the operator's one-step undo

    after = {q: quotes.get(q) for q in ids}
    assert after[ids[0]]["status"] == "withdrawn"
    assert {q: after[q] for q in ids[1:]} == {q: before[q] for q in ids[1:]}
    last = quotes.audit.read()[-1]
    assert (last["event"], last["operator"], last["reason"]) == ("quote_withdrawn", "ops@example.com", "Wrong price")


# ---------- Recover: a draft saved by mistake can be discarded in one logged step ----------

def test_discard_drill_changes_only_the_wrong_draft(toolbox, quotes):
    ids = [toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], name)["id"]
           for name in ["Acme", "Beta"]]
    before = quotes.get(ids[1])

    discarded = quotes.discard(ids[0], "Saved by mistake", "ops@example.com")

    assert discarded["status"] == "discarded"
    assert quotes.get(ids[1]) == before
    last = quotes.audit.read()[-1]
    assert (last["event"], last["operator"], last["reason"]) == ("quote_discarded", "ops@example.com",
                                                                 "Saved by mistake")
    with pytest.raises(QuoteError):  # a discarded quote can't be published, even with an approval
        publish(quotes, ids[0])


def test_discard_needs_a_draft_a_reason_and_an_operator(quotes, quote):
    with pytest.raises(QuoteError):
        quotes.discard(quote["id"], " ", "ops@example.com")
    publish(quotes, quote["id"])
    with pytest.raises(QuoteError):
        quotes.discard(quote["id"], "Too late", "ops@example.com")
