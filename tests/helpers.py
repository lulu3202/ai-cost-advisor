import json

from advisor.providers.base import Message, ToolCall

# The seeded example: a support chatbot.
CHATBOT = dict(calls_per_day=10_000, input_tokens=2_000, answer_tokens=500, thinking_tokens=0,
               cache_hit_percent=50, mode="realtime")
COMPARE = dict(**CHATBOT, max_latency_seconds=2, capability="basic", include_unbenchmarked=[])
FORM = {k: v for k, v in COMPARE.items() if k != "include_unbenchmarked"}  # what the user submits


class FakeProvider:
    """Stands in for the model. Each answer is a Message, or a function of the conversation that returns one."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def complete(self, system, messages, tools):
        answer = self.answers.pop(0)
        return answer(messages) if callable(answer) else answer


def say(text):
    return Message("assistant", text)


def use(tool, **arguments):
    return Message("assistant", tool_calls=[ToolCall(f"call-{tool}", tool, json.dumps(arguments))])


def last_result(messages):
    return json.loads([m for m in messages if m.role == "tool"][-1].text)
CALCULATE = dict(model="alpha-small", thinking="off", **CHATBOT)
