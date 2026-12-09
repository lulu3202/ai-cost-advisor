"""An append-only record of everything that happens. Nothing in the app edits or deletes it."""

import json
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

# The request being handled. Every event written during it carries this id.
current_trace: ContextVar[str | None] = ContextVar("current_trace", default=None)


class AuditLog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path

    def record(self, event: str, **details) -> None:
        line = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "trace_id": current_trace.get(), "event": event, **details}
        with self.path.open("a") as log:  # append only
            log.write(json.dumps(line, default=str) + "\n")

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines()]
