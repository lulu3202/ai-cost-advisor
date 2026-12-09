"""Reads config.toml."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    provider: str
    model: str
    options: dict
    max_steps: int
    pricing_file: Path
    database: Path
    latency_file: Path | None = None
    stop_file: Path | None = None


def load_config(path: Path = ROOT / "config.toml") -> Config:
    data = tomllib.loads(path.read_text())
    model, app = data["model"], data["app"]
    return Config(
        provider=model["provider"],
        model=model["name"],
        options=model.get("options", {}),
        max_steps=app["max_steps"],
        pricing_file=path.parent / app["pricing_file"],
        database=path.parent / app["database"],
        latency_file=path.parent / app["latency_file"] if "latency_file" in app else None,
        stop_file=path.parent / app["stop_file"] if "stop_file" in app else None,
    )
