"""The OpenAI adapter, using the real openai package with the network replaced."""

import json

import httpx
import pytest
from openai import OpenAI

from advisor.providers.base import Message, ProviderError, load_provider
from advisor.providers.openai import OpenAIProvider
from advisor.tools import TOOLS

CALL = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "status": "completed",
        "name": "publish_quote", "arguments": '{"quote_id": "Q-1"}'}
THOUGHT = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "secret"}


def make_provider(handler):
    client = OpenAI(api_key="test", max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return OpenAIProvider(client, "test-model", {"reasoning_effort": "low"})


def test_tool_calls_there_and_back():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "resp_1", "object": "response", "created_at": 0, "status": "completed", "model": "test-model",
            "output": [THOUGHT, CALL], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        })

    provider = make_provider(handler)
    user = Message("user", "Publish Q-1")
    answer = provider.complete("Be helpful", [user], TOOLS)
    assert answer.tool_calls[0].name == "publish_quote"
    assert answer.tool_calls[0].arguments == '{"quote_id": "Q-1"}'
    assert sent[0]["model"] == "test-model"
    assert sent[0]["reasoning"] == {"effort": "low"}
    assert len(sent[0]["tools"]) == len(TOOLS)

    provider.complete("Be helpful", [user, answer, Message("tool", "{}", tool_call_id="call_1")], TOOLS)
    assert sent[1]["input"] == [
        {"role": "user", "content": "Publish Q-1"}, THOUGHT, CALL,
        {"type": "function_call_output", "call_id": "call_1", "output": "{}"},
    ]


def test_errors_become_readable():
    provider = make_provider(lambda request: httpx.Response(401, json={"error": {"message": "bad key"}}))
    with pytest.raises(ProviderError, match="rejected the API key"):
        provider.complete("", [Message("user", "Hi")], TOOLS)


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="not set"):
        load_provider("openai", "test-model", {})
