import pytest

from advisor.agent import BLOCKED, STEP_LIMIT, Agent, NotWaiting, find_amounts
from advisor.providers.base import Message, ProviderError
from tests.helpers import CHATBOT, COMPARE, FakeProvider, last_result, say, use


def make_agent(toolbox, *answers, max_steps=10):
    provider = FakeProvider(*answers)
    return Agent(lambda: provider, toolbox, max_steps)


@pytest.fixture
def draft(toolbox):
    return toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], "Acme")["id"]


def test_invented_amount_is_corrected_then_blocked(toolbox):
    agent = make_agent(toolbox, use("compare_models", **COMPARE), say("It costs $400."), say("It costs $465."))
    assert agent.send("Compare").reply == "It costs $465."

    agent = make_agent(toolbox, use("compare_models", **COMPARE), say("It costs $400."), say("Fine, $401."))
    turn = agent.send("Compare")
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
    fields = {k: v for k, v in COMPARE.items() if k != "include_unbenchmarked"} | {"max_latency_seconds": 1.5}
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
