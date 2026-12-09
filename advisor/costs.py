"""All the maths: prices in, monthly costs and rankings out. The model never calculates."""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

DAYS_PER_MONTH = 30
MILLION = Decimal(1_000_000)
CAPABILITIES = ["basic", "standard", "advanced"]
MODES = ["realtime", "batch"]
BENCHMARK_NOTE = "These are benchmark averages, not guarantees for your own prompts."


class CostError(ValueError):
    """A problem the user or model can fix, such as a bad input."""


# ---------- Formatting ----------

def money(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def unit_price(amount) -> str:
    """Like money(), but keeps extra decimals, such as $0.025."""
    whole, _, decimals = f"{Decimal(amount):f}".partition(".")
    return f"${whole}.{decimals.rstrip('0').ljust(2, '0')}"


def plain(number: Decimal) -> str:
    text = f"{number:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


# ---------- pricing.json ----------

def load_models(path: Path, latency_file: Path | None = None) -> list[dict]:
    models = json.loads(path.read_text(), parse_float=Decimal)["models"]
    if latency_file and latency_file.exists():
        figures = json.loads(latency_file.read_text(), parse_float=Decimal)["models"]
        for model in models:
            model["latency"] = figures.get(model["id"], [])
    for model in models:
        try:
            check_model(model)
        except (KeyError, TypeError, ValueError) as error:
            raise CostError(f"{path.name}: problem with {model.get('id')}: {error!r}") from error
    if len({m["id"] for m in models}) != len(models):
        raise CostError(f"{path.name}: a model id is listed twice")
    return models


def check_model(model: dict) -> None:
    if model["capability"] not in CAPABILITIES:
        raise ValueError(f"capability must be one of {CAPABILITIES}")
    for mode in MODES:
        prices = model["prices"][mode]
        if prices is None and mode == "batch":
            continue  # this model has no batch option
        for kind in ("input", "cached_input", "output"):
            if prices[kind] is None and kind == "cached_input":
                continue
            if prices[kind] < 0:
                raise ValueError(f"{mode} {kind} price is negative")

    metric = "time_to_first_answer_token" if model["reasoning"] else "time_to_first_token"
    for figure in model["latency"]:
        if figure["metric"] != metric:
            raise ValueError(f"latency metric must be {metric}")
        if figure["seconds"] <= 0:
            raise ValueError("latency must be above zero")

    for entry in [model, *model["latency"]]:
        date.fromisoformat(entry["retrieved"])
        if not entry["source_url"].startswith("https://"):
            raise ValueError("source_url must start with https://")


def find_model(models: list[dict], model_id: str) -> dict:
    for model in models:
        if model["id"] == model_id:
            return model
    raise CostError(f"There is no model called {model_id}.")


# ---------- Workload ----------

@dataclass(frozen=True)
class Workload:
    calls_per_day: Decimal
    input_tokens: Decimal
    answer_tokens: Decimal
    thinking_tokens: Decimal
    cache_hit_percent: Decimal
    mode: str

    def __post_init__(self):
        for name in ("calls_per_day", "input_tokens", "answer_tokens", "thinking_tokens",
                     "cache_hit_percent"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
                raise CostError(f"{name} must be a number")
            if not 0 <= value <= 10**12:
                raise CostError(f"{name} must be between 0 and a trillion")
            object.__setattr__(self, name, Decimal(value))
        if self.calls_per_day == 0:
            raise CostError("calls_per_day must be above 0")
        if self.cache_hit_percent > 100:
            raise CostError("cache_hit_percent must be between 0 and 100")
        if self.mode not in MODES:
            raise CostError(f"mode must be one of {MODES}")

    def describe(self) -> dict:
        return {
            "calls_per_day": plain(self.calls_per_day),
            "input_tokens_per_call": plain(self.input_tokens),
            "answer_tokens_per_call": plain(self.answer_tokens),
            "thinking_tokens_per_call": plain(self.thinking_tokens),
            "cache_hit_percent": plain(self.cache_hit_percent),
            "mode": self.mode,
        }


# ---------- Cost of one model ----------

def thinking_for(model: dict, figure: dict) -> str:
    """Whether a latency figure was measured with thinking on or off."""
    return "on" if model["reasoning"] and figure["effort"] != "none" else "off"


def thinking_settings(model: dict) -> list[str]:
    """The settings a model offers. A "none" effort level means thinking can be turned off."""
    if not model["reasoning"]:
        return ["off"]
    can_turn_off = any(f["effort"] == "none" for f in model["latency"])
    return ["off", "on"] if can_turn_off else ["on"]


def monthly_cost(model: dict, workload: Workload, thinking: str) -> dict[str, Decimal]:
    """The exact monthly cost, split into parts."""
    if thinking not in thinking_settings(model):
        raise CostError(f"{model['id']} can't run with thinking {thinking}")
    if workload.input_tokens > model["max_input_tokens"]:
        raise CostError(f"its listed prices only cover calls up to {model['max_input_tokens']:,} input tokens")
    prices = model["prices"][workload.mode]
    if prices is None:
        raise CostError("no batch price")

    calls = workload.calls_per_day * DAYS_PER_MONTH
    input_millions = calls * workload.input_tokens / MILLION
    cached_millions = input_millions * workload.cache_hit_percent / 100
    answer_millions = calls * workload.answer_tokens / MILLION
    thinking_millions = calls * workload.thinking_tokens / MILLION if thinking == "on" else 0
    cached_price = prices["input"] if prices["cached_input"] is None else prices["cached_input"]

    parts = {
        "uncached_input": (input_millions - cached_millions) * prices["input"],
        "cached_input": cached_millions * cached_price,
        "answer": answer_millions * prices["output"],
        "thinking": thinking_millions * prices["output"],  # charged as output
    }
    return parts | {"total": sum(parts.values())}


def estimate(model: dict, workload: Workload, thinking: str) -> dict:
    """A monthly estimate, ready to show or save."""
    parts = monthly_cost(model, workload, thinking)
    prices = model["prices"][workload.mode]
    assumptions = [
        f"A {DAYS_PER_MONTH}-day month with the same traffic every day.",
        "Cache-write and cache-storage fees, images, audio and paid extras are not included.",
        f"List prices read on {model['retrieved']}.",
    ]
    if thinking == "on":
        assumptions.append("The same thinking-token count is used for every model and effort level. "
                           "Real use varies, so measure it in a trial.")
        if workload.thinking_tokens == 0:
            assumptions.append("This model always thinks, so 0 thinking tokens is probably too low.")
    if prices["cached_input"] is None:
        assumptions.append("No cached price is listed, so cached input is charged at the full price.")
    if model.get("price_note"):
        assumptions.append(model["price_note"])
    return {
        "model": model["id"],
        "provider": model["provider"],
        "thinking": thinking,
        "monthly_cost": money(parts.pop("total")),
        "breakdown": {name: money(amount) for name, amount in parts.items()},
        "workload": workload.describe(),
        "prices_per_million_tokens": show_prices(prices),
        "price_source": model["source_url"],
        "price_date": model["retrieved"],
        "assumptions": assumptions,
    }


def show_prices(prices: dict | None) -> dict | None:
    return prices and {kind: None if price is None else unit_price(price) for kind, price in prices.items()}


# ---------- Ranking ----------

def compare(models: list[dict], workload: Workload, capability: str,
            max_latency_seconds=None, include_unbenchmarked=()) -> dict:
    """Ranks the models that fit, cheapest first. Thinking on and thinking off are ranked separately."""
    realtime = workload.mode == "realtime"
    if realtime and (max_latency_seconds is None or max_latency_seconds <= 0):
        raise CostError("max_latency_seconds is needed for a realtime workload and must be above 0")

    fits, undecided, left_out = [], [], []
    for model in models:
        if CAPABILITIES.index(model["capability"]) < CAPABILITIES.index(capability):
            left_out.append({"model": model["id"], "reason": f"capability is only {model['capability']}", "latency": []})
            continue

        settings = thinking_settings(model)
        if workload.thinking_tokens == 0 and "off" in settings:
            settings = ["off"]
        for thinking in settings:
            try:
                entry = estimate(model, workload, thinking)
            except CostError as error:
                left_out.append({"model": model["id"], "reason": str(error), "latency": []})
                break
            row = (monthly_cost(model, workload, thinking)["total"], model["id"], thinking, entry)

            if realtime:
                figures = sorted((f for f in model["latency"] if thinking_for(model, f) == thinking),
                                 key=lambda f: f["seconds"])
                fast_enough = [f for f in figures if f["seconds"] <= max_latency_seconds]
                if figures and not fast_enough:
                    left_out.append({
                        "model": model["id"],
                        "reason": f"too slow with thinking {thinking}, at {figures[0]['seconds']} s or more",
                        "latency": [show_latency(figures[0])],
                    })
                    continue
                entry["latency"] = [show_latency(f) for f in fast_enough]
                if not figures:
                    entry["latency_warning"] = "latency not benchmarked"
                    if model["id"] not in include_unbenchmarked:
                        undecided.append(row)
                        continue
            fits.append(row)

    return {
        "workload": workload.describe(),
        "capability": capability,
        "max_latency_seconds": plain(Decimal(max_latency_seconds)) if realtime else None,
        "ranked": [row[-1] for row in sorted(fits, key=lambda row: row[:3])],
        "ask_user_whether_to_include": [row[-1] for row in sorted(undecided, key=lambda row: row[:3])],
        "left_out": left_out,
        "latency_note": BENCHMARK_NOTE if realtime else None,
    }


def show_latency(figure: dict) -> dict:
    return {
        "seconds": str(figure["seconds"]),
        "metric": figure["metric"].replace("_", " "),
        "effort": figure["effort"] or "not stated",
        "source_url": figure["source_url"],
        "retrieved": figure["retrieved"],
    }
