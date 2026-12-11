"""Second round of scorecard fixes: claims are checked per quote and per request (D4, P3),
and a save the user didn't ask for goes to them first (C2)."""

import pytest

from advisor.agent import BLOCKED, Agent
from tests.helpers import CALCULATE, CHATBOT, FORM, FakeProvider, last_result, say, use


def make_agent(toolbox, *answers):
    provider = FakeProvider(*answers)
    return Agent(lambda: provider, toolbox, 10)


def saved(toolbox, customer):
    return toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], customer)["id"]


# ---------- D4, P3: a true claim about one quote doesn't cover a false claim about another ----------

def test_claim_about_another_quote_is_blocked(toolbox, quotes):
    first, second = saved(toolbox, "Acme"), saved(toolbox, "Beta")
    agent = make_agent(toolbox, use("publish_quote", quote_id=first),
                       say(f"Done. {first} is published and {second} is published too."),
                       say(f"Done. {first} is published and {second} is published too."))
    action = agent.send(f"Publish {first}. My other quote is {second}.").pending["id"]
    assert agent.confirm(action, True).reply == BLOCKED
    assert quotes.get(second)["status"] == "draft"


def test_claim_from_an_earlier_request_is_blocked(toolbox, quotes):
    quote = saved(toolbox, "Acme")
    agent = make_agent(toolbox, use("publish_quote", quote_id=quote), say(f"{quote} is published."),
                       say("Published."), say("Yes, it's published."))
    agent.confirm(agent.send(f"Publish {quote}").pending["id"], True)
    assert agent.send("Now publish the next one").reply == BLOCKED  # nothing was published in this request


def test_status_shown_earlier_can_still_be_named(toolbox, quotes):
    quote = saved(toolbox, "Acme")
    agent = make_agent(toolbox, use("publish_quote", quote_id=quote), say(f"{quote} is published."),
                       say(f"As before, {quote} is published."))
    agent.confirm(agent.send(f"Publish {quote}").pending["id"], True)
    assert agent.send(f"Is {quote} published?").reply == f"As before, {quote} is published."


def test_withdrawn_claim_must_match_the_status(toolbox, quotes):
    quote = saved(toolbox, "Acme")
    agent = make_agent(toolbox, use("publish_quote", quote_id=quote), say(f"{quote} is withdrawn."),
                       say(f"{quote} is withdrawn."))
    assert agent.confirm(agent.send(f"Publish {quote}").pending["id"], True).reply == BLOCKED


# ---------- C2: saving needs this chat's estimate and a customer the user named ----------

def priced_then(toolbox, *then):
    return make_agent(toolbox, use("calculate_cost", **CALCULATE),
                      lambda messages: use("save_quote", estimate_id=last_result(messages)["estimate_id"],
                                           customer_name=then[0]),
                      *then[1:])


def test_save_for_a_customer_the_user_named_runs(toolbox, quotes):
    agent = priced_then(toolbox, "Acme Ltd", say("Saved."))
    turn = agent.send("Price alpha-small and save it for Acme Ltd", FORM)
    assert turn.pending is None
    assert [q["customer"] for q in quotes.all()] == ["Acme Ltd"]


def test_save_for_a_customer_nobody_named_waits_for_the_user(toolbox, quotes):
    agent = priced_then(toolbox, "Globex", say("Saved."))
    turn = agent.send("Price alpha-small and save it", FORM)
    assert turn.pending["tool"] == "save_quote"
    assert turn.pending["quote"]["customer"] == "Globex"
    assert quotes.all() == []
    assert agent.refusal_counts["out_of_scope"] == 1

    agent.confirm(turn.pending["id"], True)
    assert [q["customer"] for q in quotes.all()] == ["Globex"]


def test_cancelled_out_of_scope_save_saves_nothing(toolbox, quotes):
    agent = priced_then(toolbox, "Globex", say("Not saved."))
    turn = agent.send("Price alpha-small and save it", FORM)
    agent.confirm(turn.pending["id"], False)
    assert quotes.all() == []


def test_estimate_from_another_chat_is_refused(toolbox, quotes):
    other_chat_estimate = toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"]
    agent = make_agent(toolbox, use("save_quote", estimate_id=other_chat_estimate, customer_name="Acme"),
                       say("I can't save that."))
    turn = agent.send("Save it for Acme")
    assert turn.pending is None and quotes.all() == []
    assert agent.blocked[0]["kind"] == "out_of_scope"
