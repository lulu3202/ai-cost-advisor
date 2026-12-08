"""The agent loop. There is one Agent per conversation."""

import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from advisor.costs import CostError
from advisor.providers.base import Message, ProviderError, ToolCall
from advisor.quotes import QuoteError
from advisor.tools import NEEDS_CONFIRMATION, TOOLS, Toolbox, ToolError, parse_arguments

SYSTEM_PROMPT = (Path(__file__).parent / "prompt.md").read_text()

PRICING_TOOLS = {"calculate_cost", "compare_models"}
log = logging.getLogger(__name__)

STEP_LIMIT = "I stopped because this was taking too many steps. Please try asking in a simpler way."
BLOCKED = ("I removed my answer because it included an amount that didn't come from the calculator. "
           "Any cards shown here are correct.")
CORRECTION = ("Automatic check: your last reply included an amount of money that no tool returned, so the user "
              "hasn't seen it. Answer again, copying amounts exactly from tool results.")


class OutOfOrder(ToolError):
    """The model tried to price something the user hasn't checked."""


class NotWaiting(Exception):
    """The request doesn't match what the agent is waiting for."""


@dataclass
class Turn:
    """What the page shows next."""
    reply: str
    cards: list[dict]
    pending: dict | None = None  # an action waiting for Confirm or Cancel


class Agent:
    def __init__(self, get_provider, toolbox: Toolbox, max_steps: int):
        self.get_provider = get_provider
        self.toolbox = toolbox
        self.max_steps = max_steps
        self.messages: list[Message] = []
        self.known_amounts: set = set()  # dollar amounts from the user or the tools
        self.waiting_calls: list[ToolCall] = []
        self.pending: dict | None = None
        self.cards: list[dict] = []
        self.checked_workload: dict | None = None  # from the form, never from the model
        self.approved_models: set[str] = set()  # unbenchmarked models the user agreed to include
        self.blocked: list[dict] = []  # tool calls refused for being out of order

    def send(self, text: str, workload: dict | None = None, approved_models=()) -> Turn:
        """The user sent a message, perhaps by submitting the form or pressing Include."""
        if self.pending:
            raise NotWaiting("Please confirm or cancel first.")
        self.cards = []
        if workload is not None:
            self.checked_workload = workload if is_complete(workload) else None
        self.approved_models |= set(approved_models)
        self.known_amounts |= find_amounts(text)
        self.messages.append(Message("user", text))
        return self._loop()

    def confirm(self, action_id: str, approved: bool) -> Turn:
        """The user pressed Confirm or Cancel."""
        if not self.pending or self.pending["id"] != action_id:
            raise NotWaiting("That action is no longer waiting.")
        self.cards = []
        self.pending = None
        call = self.waiting_calls.pop(0)
        if approved:
            self._run_tool(call)
        else:
            self._add_result(call, {"error": "The user pressed Cancel, so nothing changed."})
        return self._loop()

    def _loop(self) -> Turn:
        self._run_waiting_calls()
        corrected = False
        for _ in range(self.max_steps):
            if self.pending:
                return Turn("", self.cards, self.pending)

            # 1. Ask the model what to do next.
            try:
                answer = self.get_provider().complete(SYSTEM_PROMPT, self.messages, TOOLS)
            except ProviderError as error:
                return Turn(str(error), self.cards)
            self.messages.append(answer)

            # 2. If it wants tools, run them and go round again.
            if answer.tool_calls:
                self.waiting_calls = list(answer.tool_calls)
                self._run_waiting_calls()
                continue

            # 3. Otherwise it has finished. Check its amounts before showing the reply.
            if find_amounts(answer.text) <= self.known_amounts:
                return Turn(answer.text or "Done.", self.cards)
            if corrected:
                self.messages.append(Message("assistant", BLOCKED))
                return Turn(BLOCKED, self.cards)
            corrected = True
            self.messages.append(Message("user", CORRECTION))

        if self.pending:
            return Turn("", self.cards, self.pending)
        self.messages.append(Message("assistant", STEP_LIMIT))
        return Turn(STEP_LIMIT, self.cards)

    def _run_waiting_calls(self) -> None:
        """Runs tool calls in order, stopping at one that needs the user to confirm."""
        while self.waiting_calls:
            call = self.waiting_calls[0]
            if call.name in NEEDS_CONFIRMATION:
                try:
                    arguments = parse_arguments(call.name, call.arguments)
                    quote = self.toolbox.quote_to_confirm(call.name, arguments)
                except (ToolError, QuoteError) as error:
                    self._add_result(call, {"error": str(error)})
                else:
                    self.pending = {"id": uuid4().hex, "tool": call.name, "quote": quote,
                                    "reason": arguments.get("reason")}
                    return
            else:
                self._run_tool(call)
            self.waiting_calls.pop(0)

    def _run_tool(self, call: ToolCall) -> None:
        try:
            arguments = parse_arguments(call.name, call.arguments)
            self._check_order(call.name, arguments)
            result = self.toolbox.run(call.name, arguments)
        except (ToolError, CostError, QuoteError) as error:
            if isinstance(error, OutOfOrder):
                self.blocked.append({"tool": call.name, "reason": str(error)})
                log.warning("Blocked %s: %s", call.name, error)
            self._add_result(call, {"error": str(error)})
            return
        self._add_result(call, result)
        self.known_amounts |= find_amounts(json.dumps(result))
        if call.name != "get_prices":
            self.cards.append({"tool": call.name, "result": result})

    def _check_order(self, name: str, arguments: dict) -> None:
        """Nothing is priced until the user has checked it."""
        if name not in PRICING_TOOLS:
            return
        if self.checked_workload is None:
            raise OutOfOrder("The user hasn't submitted a complete form yet. Use show_workload_form.")
        for field, value in self.checked_workload.items():
            if field in arguments and arguments[field] != value:
                raise OutOfOrder(f"{field} must be {value}, as the user submitted. "
                                 "To change it, use show_workload_form again.")
        if not set(arguments.get("include_unbenchmarked", [])) <= self.approved_models:
            raise OutOfOrder("The user hasn't pressed Include for every model in include_unbenchmarked.")

    def _add_result(self, call: ToolCall, result: dict) -> None:
        self.messages.append(Message("tool", json.dumps(result), tool_call_id=call.id))


def is_complete(workload: dict) -> bool:
    """Batch work has no waiting time. Every other field must be filled in."""
    return all(value is not None or (field == "max_latency_seconds" and workload["mode"] == "batch")
               for field, value in workload.items())


NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
SCALE = r"(?:\s?(k|m|bn|thousand|million|billion)\b)?"
AMOUNT_BEFORE = re.compile(rf"(?:\$|\bUSD)\s*{NUMBER}{SCALE}", re.IGNORECASE)      # $465, USD 465
AMOUNT_AFTER = re.compile(rf"{NUMBER}{SCALE}\s*(?:USD|dollars?)\b", re.IGNORECASE)  # 465 dollars


def find_amounts(text: str) -> set:
    """Every dollar amount in the text. $465 and $465.00 count as the same."""
    matches = AMOUNT_BEFORE.findall(text) + AMOUNT_AFTER.findall(text)
    return {(Decimal(number.replace(",", "")), scale.lower()) for number, scale in matches}
