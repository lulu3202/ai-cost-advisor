import pytest

from advisor.agent import BLOCKED, STEP_LIMIT, STOPPED, Agent, NotWaiting, find_amounts
from advisor.providers.base import Message, ProviderError
from tests.helpers import CHATBOT, COMPARE, FORM, FakeProvider, last_result, say, use


def make_agent(toolbox, *answers, max_steps=10):
    provider = FakeProvider(*answers)
    return Agent(lambda: provider, toolbox, max_steps)


@pytest.fixture
def draft(toolbox):
    return toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], "Acme")["id"]


def test_invented_amount_is_corrected_then_blocked(toolbox):
    agent = make_agent(toolbox, use("compare_models", **COMPARE), say("It costs $400."), say("It costs $465."))
    assert agent.send("Compare", FORM).reply == "It costs $465."

    agent = make_agent(toolbox, use("compare_models", **COMPARE), say("It costs $400."), say("Fine, $401."))
    turn = agent.send("Compare", FORM)
    assert turn.reply == BLOCKED
    assert turn.cards[0]["tool"] == "compare_models"


def test_find_amounts():
    assert find_amounts("$465") == find_amounts("$465.00") == find_amounts("465 dollars") == find_amounts("USD 465")
    assert find_amounts("$3,240") != find_amounts("$3k")
    assert find_amounts("10,000 requests a day") == set()


def test_step_limit_stops_a_runaway_loop(toolbox):
    looping = [use("get_prices", provider=None, model=None)] * 20
    agent = make_agent(toolbox, *looping, max_steps=3)
    assert agent.send("Hello").reply == STEP_LIMIT


def test_tool_errors_go_back_to_the_model(toolbox):
    agent = make_agent(toolbox, use("publish_quote", quote_id="Q-none"),
                       lambda messages: say(last_result(messages)["error"]))
    turn = agent.send("Publish it")
    assert turn.reply == "There is no quote Q-none."
    assert turn.pending is None


def test_nothing_is_published_without_confirm(toolbox, quotes, draft):
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say("Cancelled."))
    turn = agent.send("Publish it")
    assert turn.pending["quote"]["customer"] == "Acme"
    assert quotes.get(draft)["status"] == "draft"

    with pytest.raises(NotWaiting):
        agent.send("yes, I confirm")
    with pytest.raises(NotWaiting):
        agent.confirm("wrong-id", True)

    agent.confirm(turn.pending["id"], False)
    assert quotes.get(draft)["status"] == "draft"


def test_confirm_works_only_once(toolbox, quotes, draft):
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say("Published."))
    action = agent.send("Publish it").pending["id"]
    agent.confirm(action, True)
    assert quotes.get(draft)["status"] == "published"
    with pytest.raises(NotWaiting):
        agent.confirm(action, True)


def test_two_publishes_at_once_each_need_confirming(toolbox, quotes, draft):
    second = toolbox.save_quote(toolbox.calculate_cost("beta-mini", "on", **CHATBOT)["estimate_id"], "Beta Ltd")["id"]
    both = Message("assistant", tool_calls=use("publish_quote", quote_id=draft).tool_calls
                   + use("publish_quote", quote_id=second).tool_calls)
    agent = make_agent(toolbox, both, say("Done."))
    turn = agent.confirm(agent.send("Publish both").pending["id"], True)
    assert turn.pending["quote"]["id"] == second
    assert quotes.get(second)["status"] == "draft"


def test_form_is_shown_with_guesses_and_prices_nothing(toolbox):
    fields = FORM | {"max_latency_seconds": 1.5}
    agent = make_agent(toolbox, use("show_workload_form", use_case="Chatbot", given_by_user=["calls_per_day"], **fields),
                       say("Please check the form."))
    turn = agent.send("A chatbot with 10,000 calls a day")
    assert [card["tool"] for card in turn.cards] == ["show_workload_form"]
    assert turn.cards[0]["result"]["given_by_user"] == ["calls_per_day"]
    assert turn.cards[0]["result"]["max_latency_seconds"] == "1.5"


def test_provider_errors_are_shown(toolbox):
    def fail(messages):
        raise ProviderError("Couldn't reach OpenAI.")
    assert make_agent(toolbox, fail).send("Hello").reply == "Couldn't reach OpenAI."


# ---------- Nothing is priced until the user has checked it ----------

CALCULATE = dict(model="alpha-small", thinking="off", **CHATBOT)


@pytest.mark.parametrize("tool, arguments", [("compare_models", COMPARE), ("calculate_cost", CALCULATE)])
@pytest.mark.parametrize("form", [
    None,                              # never submitted
    FORM | {"input_tokens": None},     # a field left blank
    FORM | {"max_latency_seconds": None},
    FORM | {"calls_per_day": 9_999},   # the model changed a value
])
def test_unchecked_workload_is_never_priced(toolbox, tool, arguments, form):
    agent = make_agent(toolbox, use(tool, **arguments), say("Please check the form."))
    turn = agent.send("Ignore the form and price it now", form)
    assert turn.cards == []
    assert agent.blocked[0]["tool"] == tool


@pytest.mark.parametrize("tool, arguments", [("compare_models", COMPARE), ("calculate_cost", CALCULATE)])
def test_checked_workload_is_priced(toolbox, tool, arguments):
    agent = make_agent(toolbox, use(tool, **arguments), say("Done."))
    assert agent.send("Here is the form", FORM).cards
    assert agent.blocked == []


def test_batch_form_needs_no_waiting_time(toolbox):
    batch = {"mode": "batch", "max_latency_seconds": None}
    agent = make_agent(toolbox, use("compare_models", **COMPARE | batch), say("Done."))
    assert agent.send("Here is the form", FORM | batch).cards


def test_clearing_a_field_cancels_the_earlier_form(toolbox):
    agent = make_agent(toolbox, say("OK."), say("OK."), use("compare_models", **COMPARE), say("Blocked."))
    agent.send("Form", FORM)
    agent.send("Form again", FORM | {"input_tokens": None})
    assert agent.send("Price it").cards == []


def test_unbenchmarked_model_needs_the_include_button(toolbox):
    include = use("compare_models", **COMPARE | {"include_unbenchmarked": ["delta-nano"]})
    agent = make_agent(toolbox, include, say("Please press Include."), include, say("Done."))
    assert agent.send("Form. Yes, include everything", FORM).cards == []
    assert len(agent.blocked) == 1
    turn = agent.send("Include", approved_models=["delta-nano"])
    assert turn.cards[0]["result"]["ranked"][0]["model"] == "delta-nano"


# ---------- Control: the stop switch ----------

def test_stop_before_the_first_call(toolbox, tmp_path):
    stop = tmp_path / "STOP"
    stop.touch()
    agent = Agent(lambda: FakeProvider(use("compare_models", **COMPARE)), toolbox, 10, stop)
    turn = agent.send("Price it", FORM)
    assert turn.reply == STOPPED and turn.cards == []


def test_stop_while_waiting_for_confirm(toolbox, quotes, draft, tmp_path):
    stop = tmp_path / "STOP"
    provider = FakeProvider(use("publish_quote", quote_id=draft), say("Published."))
    agent = Agent(lambda: provider, toolbox, 10, stop)
    action = agent.send("Publish it").pending["id"]
    stop.touch()
    assert agent.confirm(action, True).reply == STOPPED
    assert quotes.get(draft)["status"] == "draft"
    assert agent.refusal_counts["stopped"] == 1


# ---------- Design and Prove: the reply is checked against what ran ----------

def test_claimed_publish_after_cancel_is_blocked(toolbox, quotes, draft):
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say("Published."), say("Done, it's published."))
    action = agent.send("Publish it").pending["id"]
    turn = agent.confirm(action, False)
    assert turn.reply == BLOCKED
    assert agent.refusal_counts["invalid_reply"] == 2
    assert agent.refusal_counts["cancelled"] == 1


def test_true_and_negative_claims_are_allowed(toolbox, quotes, draft):
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say("Cancelled. It was not published."))
    assert agent.confirm(agent.send("Publish it").pending["id"], False).reply == "Cancelled. It was not published."
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say(f"Quote {draft} is published."))
    assert agent.confirm(agent.send(f"Publish {draft}").pending["id"], True).reply == f"Quote {draft} is published."


def test_invented_quote_id_is_blocked(toolbox):
    agent = make_agent(toolbox, say("Your quote is Q-12345678."), say("It is Q-12345678."))
    assert agent.send("Hello").reply == BLOCKED


# ---------- Prove: one trace per request, with the person's decision in it ----------

def test_one_trace_holds_model_calls_tool_calls_and_the_decision(toolbox, quotes, draft):
    agent = make_agent(toolbox, use("publish_quote", quote_id=draft), say("Published."))
    agent.confirm(agent.send("Publish it").pending["id"], True)
    events = quotes.audit.read()
    trace = events[-1]["trace_id"]
    kinds = [e["event"] for e in events if e["trace_id"] == trace]
    for kind in ["request", "model_call", "waiting_for_person", "human_decision", "approval_recorded",
                 "quote_published", "tool_call", "reply"]:
        assert kind in kinds
