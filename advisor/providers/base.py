"""The provider interface. The agent only ever sees these types.

To add a provider, such as Claude, create advisor/providers/claude.py with:

    def create(model: str, options: dict) -> Provider

Then set provider = "claude" in config.toml.
"""

import importlib
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict  # JSON Schema


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text, exactly as the model wrote it


@dataclass
class Message:
    role: str  # "user", "assistant" or "tool"
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""  # on tool messages: the call this answers
    raw: Any = None  # on assistant messages: the provider's own copy


class ProviderError(Exception):
    """A model call failed. The message is safe to show the user."""


class Provider(Protocol):
    def complete(self, system: str, messages: list[Message], tools: list[Tool]) -> Message:
        """Sends the conversation and returns the assistant's next message."""


def load_provider(name: str, model: str, options: dict) -> Provider:
    return importlib.import_module(f"advisor.providers.{name}").create(model, options)
