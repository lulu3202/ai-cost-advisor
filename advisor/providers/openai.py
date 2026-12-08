"""OpenAI adapter, using the Responses API. The only file that knows about OpenAI."""

import os

import openai

from advisor.providers.base import Message, ProviderError, Tool, ToolCall


def create(model: str, options: dict) -> "OpenAIProvider":
    if not os.environ.get("OPENAI_API_KEY"):
        raise ProviderError("OPENAI_API_KEY is not set. Add it to .env and restart the app.")
    return OpenAIProvider(openai.OpenAI(), model, options)


class OpenAIProvider:
    def __init__(self, client, model: str, options: dict):
        self.client = client
        self.model = model
        self.options = options

    def complete(self, system: str, messages: list[Message], tools: list[Tool]) -> Message:
        request = {
            "model": self.model,
            "instructions": system,
            "input": [item for message in messages for item in to_openai(message)],
            "tools": [{"type": "function", "name": t.name, "description": t.description,
                       "parameters": t.parameters, "strict": True} for t in tools],
            "store": False,
            "include": ["reasoning.encrypted_content"],  # lets us send the model's reasoning back
        }
        if "reasoning_effort" in self.options:
            request["reasoning"] = {"effort": self.options["reasoning_effort"]}

        try:
            response = self.client.responses.create(**request)
        except openai.AuthenticationError as error:
            raise ProviderError("OpenAI rejected the API key. Check it in .env and restart the app.") from error
        except openai.RateLimitError as error:
            raise ProviderError("You've reached an OpenAI rate limit or run out of credit.") from error
        except openai.APIStatusError as error:
            raise ProviderError(f"OpenAI returned an error: {error.message}") from error
        except openai.OpenAIError as error:
            raise ProviderError("Couldn't reach OpenAI. Please try again.") from error

        if response.status != "completed":
            raise ProviderError("OpenAI didn't finish its reply. Please try again.")
        return from_openai(response)


def to_openai(message: Message) -> list[dict]:
    if message.role == "tool":
        return [{"type": "function_call_output", "call_id": message.tool_call_id, "output": message.text}]
    if message.raw is not None:
        return message.raw
    return [{"role": message.role, "content": message.text}]


def from_openai(response) -> Message:
    texts, calls = [], []
    for item in response.output:
        if item.type == "function_call":
            calls.append(ToolCall(item.call_id, item.name, item.arguments))
        elif item.type == "message":
            texts += [part.refusal if part.type == "refusal" else part.text for part in item.content]
    return Message("assistant", "\n".join(texts), calls,
                   raw=[item.model_dump(exclude_none=True) for item in response.output])
