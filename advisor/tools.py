"""The tools: what the model is told about them, argument checks, and what they do."""

import json
from decimal import Decimal

from advisor import costs
from advisor.providers.base import Tool
from advisor.quotes import QuoteStore

NEEDS_CONFIRMATION = {"publish_quote", "withdraw_quote"}


class ToolError(ValueError):
    """The model used a tool wrongly."""


# ---------- What the model is told ----------

def define(name: str, description: str, **properties) -> Tool:
    return Tool(name, description, {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    })


def arg(types, description: str, **extra) -> dict:
    return {"type": types, "description": description, **extra}


WORKLOAD = {
    "calls_per_day": arg("number", "Average model calls per day. One user request may make several."),
    "input_tokens": arg("number", "Average input tokens per call, cached and uncached together."),
    "answer_tokens": arg("number", "Average visible answer tokens per call, without thinking."),
    "thinking_tokens": arg("number", "Average thinking tokens per call when thinking is on."),
    "cache_hit_percent": arg("number", "Share of input tokens read from cache. Write 50 for 50%."),
    "mode": arg("string", "realtime if someone is waiting, batch if it can take hours.", enum=costs.MODES),
}

TOOLS = [
    define("show_workload_form",
           "Show the user a form filled in with your best guesses, for them to check and submit.",
           use_case=arg("string", "The use case, in a few words."),
           **WORKLOAD,
           max_latency_seconds=arg(["number", "null"],
                                   "Longest acceptable wait before the answer starts. Null only for batch."),
           capability=arg("string", "Lowest capability that will do.", enum=costs.CAPABILITIES),
           given_by_user=arg("array", "Names of the fields whose values the user gave. The rest are marked as guesses.",
                             items={"type": "string"})),
    define("get_prices", "Get list prices per million tokens, with source and date.",
           provider=arg(["string", "null"], "Only this provider, or null for all."),
           model=arg(["string", "null"], "Only this model id, or null for all.")),
    define("calculate_cost", "Calculate one model's monthly cost. Every workload value must come from the user.",
           model=arg("string", "Model id."),
           thinking=arg("string", "Whether the model runs with thinking.", enum=["on", "off"]), **WORKLOAD),
    define("compare_models",
           "Rank the models that fit a workload, cheapest first. Every value must come from the user.",
           **WORKLOAD,
           max_latency_seconds=arg(["number", "null"],
                                   "Longest acceptable wait before the answer starts. Null only for batch."),
           capability=arg("string", "Lowest capability that will do.", enum=costs.CAPABILITIES),
           include_unbenchmarked=arg("array", "Models with no latency figure that the user agreed to include. "
                                              "Otherwise empty.", items={"type": "string"})),
    define("save_quote", "Save an estimate as a draft quote. Only when the user asks.",
           estimate_id=arg("string", "Id from calculate_cost or compare_models."),
           customer_name=arg("string", "Customer name given by the user.")),
    define("publish_quote", "Mark a draft quote ready to send. Only when the user asks. The page asks them to confirm.",
           quote_id=arg("string", "Quote id.")),
    define("withdraw_quote", "Take back a published quote. Only when the user asks. The page asks them to confirm.",
           quote_id=arg("string", "Quote id."), reason=arg("string", "Reason given by the user.")),
]


# ---------- Argument checks ----------

TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, Decimal)) and not isinstance(v, bool),
    "array": lambda v: isinstance(v, list) and all(isinstance(item, str) for item in v),
    "null": lambda v: v is None,
}


def parse_arguments(name: str, raw: str) -> dict:
    tool = next((t for t in TOOLS if t.name == name), None)
    if tool is None:
        raise ToolError(f"There is no tool called {name}.")
    try:
        # NaN and Infinity stay as text, so the number check below rejects them.
        arguments = json.loads(raw, parse_float=Decimal, parse_constant=str)
    except ValueError as error:
        raise ToolError("The arguments are not valid JSON.") from error

    rules = tool.parameters["properties"]
    if not isinstance(arguments, dict) or set(arguments) != set(rules):
        raise ToolError(f"The arguments must be exactly: {', '.join(rules)}. Ask the user for anything missing.")
    for key, rule in rules.items():
        types = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
        if not any(TYPE_CHECKS[t](arguments[key]) for t in types):
            raise ToolError(f"{key} must be a {' or '.join(types)}.")
        if "enum" in rule and arguments[key] not in rule["enum"]:
            raise ToolError(f"{key} must be one of: {', '.join(rule['enum'])}.")
    return arguments


# ---------- What the tools do ----------

class Toolbox:
    def __init__(self, models: list[dict], quotes: QuoteStore):
        self.models = models
        self.quotes = quotes

    def run(self, name: str, arguments: dict) -> dict:
        return getattr(self, name)(**arguments)

    def quote_to_confirm(self, name: str, arguments: dict) -> dict:
        """The quote the user is about to change. Fails if its status is wrong."""
        needed = "draft" if name == "publish_quote" else "published"
        return self.quotes.require_status(arguments["quote_id"], needed)

    def get_prices(self, provider, model) -> dict:
        found = [m for m in self.models
                 if provider in (None, m["provider"]) and model in (None, m["id"])]
        if not found:
            raise ToolError("No prices match. Use null for both to see every model.")
        return {"models": [{
            "model": m["id"],
            "provider": m["provider"],
            "capability": m["capability"],
            "prices_per_million_tokens": {mode: costs.show_prices(p) for mode, p in m["prices"].items()},
            "source_url": m["source_url"],
            "retrieved": m["retrieved"],
        } for m in found]}

    def show_workload_form(self, **fields) -> dict:
        """The page draws the form from this result. Nothing is calculated."""
        return {k: str(v) if isinstance(v, Decimal) else v for k, v in fields.items()}

    def calculate_cost(self, model, thinking, **workload) -> dict:
        result = costs.estimate(costs.find_model(self.models, model), costs.Workload(**workload), thinking)
        return result | {"estimate_id": self.quotes.add_estimate(result)}

    def compare_models(self, max_latency_seconds, capability, include_unbenchmarked, **workload) -> dict:
        result = costs.compare(self.models, costs.Workload(**workload), capability,
                               max_latency_seconds, include_unbenchmarked)
        for entry in result["ranked"]:
            entry["estimate_id"] = self.quotes.add_estimate(entry)
        return result

    def save_quote(self, estimate_id, customer_name) -> dict:
        return self.quotes.save(estimate_id, customer_name)

    # The agent adds approval_id after a person presses Confirm. The model can't send it.

    def publish_quote(self, quote_id, approval_id=None) -> dict:
        return self.quotes.publish(quote_id, approval_id)

    def withdraw_quote(self, quote_id, reason, approval_id=None) -> dict:
        return self.quotes.withdraw(quote_id, reason, approval_id)
