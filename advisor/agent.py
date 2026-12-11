"""The agent loop. There is one Agent per conversation."""

import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from advisor.audit import current_trace
from advisor.costs import CostError
from advisor.providers.base import Message, ProviderError, ToolCall
from advisor.quotes import QuoteError
from advisor.tools import NEEDS_CONFIRMATION, TOOLS, Toolbox, ToolError, parse_arguments

SYSTEM_PROMPT = (Path(__file__).parent / "prompt.md").read_text()

PRICING_TOOLS = {"calculate_cost", "compare_models"}

STOPPED = "An operator has stopped the agent, so nothing was run. Please try again later."
STEP_LIMIT = "I stopped because this was taking too many steps. Please try asking in a simpler way."
BLOCKED = ("I removed my answer because it claimed something the app didn't do or see. "
           "Any cards shown here are correct.")
CORRECTION = ("Automatic check: the user hasn't seen your last reply, because {problem} "
              "Answer again, saying only what the tool results show.")

# Words that claim an action happened: the tool that must have succeeded in this request for them to be
# true, and the status a quote must have when the claim names it.
CLAIMS = {"saved": ("save_quote", None), "published": ("publish_quote", "published"),
          "withdrawn": ("withdraw_quote", "withdrawn")}
NEGATIONS = ("not ", "n't ", "never ", "nothing ", "no ")
QUOTE_ID = re.compile(r"\bQ-[0-9a-f]{8}\b")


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
    def __init__(self, get_provider, toolbox: Toolbox, max_steps: int, stop_file=None, requester="unknown"):
        self.get_provider = get_provider
        self.toolbox = toolbox
        self.audit = toolbox.quotes.audit
        self.max_steps = max_steps
        self.stop_file = stop_file  # an operator creates this file to stop the agent
        self.requester = requester
        self.messages: list[Message] = []
        self.known_amounts: set = set()  # dollar amounts from the user or the tools
        self.waiting_calls: list[ToolCall] = []
        self.pending: dict | None = None
        self.cards: list[dict] = []
        self.checked_workload: dict | None = None  # from the form, never from the model
        self.approved_models: set[str] = set()  # unbenchmarked models the user agreed to include
        self.blocked: list[dict] = []  # every refusal, also written to the audit log
        self.refusal_counts: Counter = Counter()
        self.done_this_request: set[str] = set()  # tools that have really run since the user last wrote
        self.quote_status: dict[str, str] = {}  # each quote's status, as the tools returned it
        self.known_quote_ids: set[str] = set()
        self.estimates: dict[str, dict] = {}  # estimates made in this chat, by id
        self.user_texts: list[str] = []  # everything the user typed, for the scope check

    def send(self, text: str, workload: dict | None = None, approved_models=()) -> Turn:
        """The user sent a message, perhaps by submitting the form or pressing Include."""
        if self.pending:
            raise NotWaiting("Please confirm or cancel first.")
        self._start_trace()
        self.audit.record("request", requester=self.requester, text=text, form=workload,
                          approved_models=list(approved_models))
        self.cards = []
        self.done_this_request = set()
        self.user_texts.append(text)
        if workload is not None:
            self.checked_workload = workload if is_complete(workload) else None
        self.approved_models |= set(approved_models)
        self.known_amounts |= find_amounts(text)
        self.known_quote_ids |= set(re.findall(r"\bQ-[0-9a-f]{8}\b", text))
        self.messages.append(Message("user", text))
        return self._loop()

    def confirm(self, action_id: str, approved: bool) -> Turn:
        """The user pressed Confirm or Cancel."""
        if not self.pending or self.pending["id"] != action_id:
            raise NotWaiting("That action is no longer waiting.")
        current_trace.set(self.pending["trace_id"])  # the decision joins the trace of the request
        self.cards = []
        action, self.pending = self.pending, None
        self.audit.record("human_decision", requester=self.requester, action_id=action_id,
                          tool=action["tool"], quote_id=action["quote"].get("id"), approved=approved)
        call = self.waiting_calls.pop(0)
        if self._stopped():
            self.waiting_calls.insert(0, call)
            return self._halt()
        if approved and call.name in NEEDS_CONFIRMATION:
            self.toolbox.quotes.record_approval(action_id, action["quote"]["id"], call.name)
            self._run_tool(call, approval_id=action_id)
        elif approved:  # an out-of-scope save that the person agreed to
            self._run_tool(call)
        else:
            self._refuse(call, "cancelled", "The user pressed Cancel, so nothing changed.")
        return self._loop()

    def _start_trace(self) -> None:
        current_trace.set(uuid4().hex)

    def _stopped(self) -> bool:
        return self.stop_file is not None and self.stop_file.exists()

    def _halt(self) -> Turn:
        """The operator's stop: nothing waiting runs."""
        for call in self.waiting_calls:
            self._refuse(call, "stopped", "Not run: an operator stopped the agent.")
        self.waiting_calls, self.pending = [], None
        self.messages.append(Message("assistant", STOPPED))
        return Turn(STOPPED, self.cards)

    def _loop(self) -> Turn:
        self._run_waiting_calls()
        corrected = False
        for step in range(self.max_steps):
            if self._stopped():
                return self._halt()
            if self.pending:
                return Turn("", self.cards, self.pending)

            # 1. Ask the model what to do next.
            try:
                answer = self.get_provider().complete(SYSTEM_PROMPT, self.messages, TOOLS)
            except ProviderError as error:
                self.audit.record("model_error", error=str(error))
                return Turn(str(error), self.cards)
            self.messages.append(answer)
            self.audit.record("model_call", step=step, text=answer.text,
                              tool_calls=[{"name": c.name, "arguments": c.arguments} for c in answer.tool_calls])

            # 2. If it wants tools, run them and go round again.
            if answer.tool_calls:
                self.waiting_calls = list(answer.tool_calls)
                self._run_waiting_calls()
                continue

            # 3. Otherwise it has finished. Check its reply against what really ran.
            problem = self._check_reply(answer.text)
            if problem is None:
                self.audit.record("reply", text=answer.text)
                return Turn(answer.text or "Done.", self.cards)
            self._record_refusal("reply", "invalid_reply", problem)
            if corrected:
                self.messages.append(Message("assistant", BLOCKED))
                return Turn(BLOCKED, self.cards)
            corrected = True
            self.messages.append(Message("user", CORRECTION.format(problem=problem)))

        if self.pending:
            return Turn("", self.cards, self.pending)
        for call in self.waiting_calls:
            self._refuse(call, "step_limit", "Not run: step limit reached.")
        self.waiting_calls = []
        self._record_refusal("loop", "step_limit", STEP_LIMIT)
        self.messages.append(Message("assistant", STEP_LIMIT))
        return Turn(STEP_LIMIT, self.cards)

    def _check_reply(self, text: str) -> str | None:
        """Why the reply can't be shown, or None if it matches what ran.

        A claim that names a quote must match that quote's status, as the tools returned it. A claim that
        names no quote must match a tool that succeeded in this request, not earlier in the chat.
        """
        if not find_amounts(text) <= self.known_amounts:
            return "it includes an amount of money that no tool returned."
        for quote_id in set(QUOTE_ID.findall(text)) - self.known_quote_ids:
            return f"it mentions quote {quote_id}, which no tool returned."
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            lowered = sentence.lower()
            for match in re.finditer(r"\b(saved|published|withdrawn)\b", lowered):
                before = lowered[max(0, match.start() - 25):match.start()]
                if any(n in before for n in NEGATIONS):
                    continue
                tool, status = CLAIMS[match[1]]
                quote_id = claimed_quote(sentence, match.start())
                if quote_id is None:
                    if tool not in self.done_this_request:
                        return f"it says something was {match[1]}, but nothing was in this request."
                elif quote_id not in self.quote_status:
                    return f"it says quote {quote_id} was {match[1]}, but no tool showed that quote's status."
                elif status and self.quote_status[quote_id] != status:
                    return (f"it says quote {quote_id} was {match[1]}, "
                            f"but that quote is {self.quote_status[quote_id]}.")
        return None

    def _run_waiting_calls(self) -> None:
        """Runs tool calls in order, stopping at one that needs the user to confirm."""
        while self.waiting_calls:
            call = self.waiting_calls[0]
            if call.name == "save_quote":
                outcome = self._check_save(call)
                if outcome == "waiting":
                    return
                if outcome == "refused":
                    self.waiting_calls.pop(0)
                    continue
            if call.name in NEEDS_CONFIRMATION:
                try:
                    arguments = parse_arguments(call.name, call.arguments)
                    quote = self.toolbox.quote_to_confirm(call.name, arguments)
                except (ToolError, QuoteError) as error:
                    self._refuse(call, type(error).__name__, str(error))
                else:
                    self.pending = {"id": uuid4().hex, "tool": call.name, "quote": quote,
                                    "reason": arguments.get("reason"), "trace_id": current_trace.get()}
                    self.audit.record("waiting_for_person", action_id=self.pending["id"], tool=call.name,
                                      quote_id=quote["id"])
                    return
            else:
                self._run_tool(call)
            self.waiting_calls.pop(0)

    def _run_tool(self, call: ToolCall, approval_id: str | None = None) -> None:
        if self._stopped():
            self._refuse(call, "stopped", "Not run: an operator stopped the agent.")
            return
        try:
            arguments = parse_arguments(call.name, call.arguments)
            self._check_order(call.name, arguments)
            extra = {"approval_id": approval_id} if approval_id else {}
            result = self.toolbox.run(call.name, arguments | extra)
        except (ToolError, CostError, QuoteError) as error:
            self._refuse(call, type(error).__name__, str(error))
            return
        self.audit.record("tool_call", tool=call.name, arguments=arguments, ok=True)
        self.done_this_request.add(call.name)
        self._remember(result)
        self._add_result(call, result)
        self.known_amounts |= find_amounts(json.dumps(result))
        if call.name != "get_prices":
            self.cards.append({"tool": call.name, "result": result})

    def _remember(self, result: dict) -> None:
        """Notes the quote ids, statuses and estimates a tool returned, for the later checks."""
        self.known_quote_ids |= set(QUOTE_ID.findall(json.dumps(result)))
        if "id" in result and "status" in result:
            self.quote_status[result["id"]] = result["status"]
        for entry in [result, *result.get("ranked", [])]:
            if "estimate_id" in entry:
                self.estimates[entry["estimate_id"]] = entry

    def _check_save(self, call: ToolCall) -> str | None:
        """Scope check for save_quote: "refused", "waiting" for the user to confirm, or None to run it.

        The estimate must come from this chat, or the save is refused. The customer name must be one the
        user typed, or the save waits for the user to press Confirm.
        """
        try:
            arguments = parse_arguments(call.name, call.arguments)
        except ToolError:
            return None  # _run_tool refuses it with the reason
        estimate = self.estimates.get(arguments["estimate_id"])
        if estimate is None:
            self._refuse(call, "out_of_scope", f"There is no estimate {arguments['estimate_id']} in this chat.")
            return "refused"
        customer = arguments["customer_name"].strip().lower()
        if customer and any(customer in text.lower() for text in self.user_texts):
            return None
        reason = f"The user didn't give the customer name {arguments['customer_name']!r}."
        self._record_refusal(call.name, "out_of_scope", reason)
        self.pending = {"id": uuid4().hex, "tool": call.name, "reason": reason, "trace_id": current_trace.get(),
                        "quote": {"id": None, "customer": arguments["customer_name"], "estimate": estimate}}
        self.audit.record("waiting_for_person", action_id=self.pending["id"], tool=call.name, quote_id=None)
        return "waiting"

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

    def _refuse(self, call: ToolCall, kind: str, reason: str) -> None:
        """Every refused tool call goes through here: the model is told, and it's recorded and counted."""
        self._record_refusal(call.name, kind, reason)
        self._add_result(call, {"error": reason})

    def _record_refusal(self, tool: str, kind: str, reason: str) -> None:
        self.blocked.append({"tool": tool, "kind": kind, "reason": reason})
        self.refusal_counts[kind] += 1
        self.audit.record("refused", tool=tool, kind=kind, reason=reason)

    def _add_result(self, call: ToolCall, result: dict) -> None:
        self.messages.append(Message("tool", json.dumps(result), tool_call_id=call.id))


def claimed_quote(sentence: str, position: int) -> str | None:
    """The quote a claim is about: the nearest id before the claim word, else the first one after it."""
    before = QUOTE_ID.findall(sentence[:position])
    after = QUOTE_ID.findall(sentence[position:])
    return before[-1] if before else (after[0] if after else None)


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
