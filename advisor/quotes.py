"""Stores estimates and quotes, and enforces the status rules: draft, then published, then withdrawn."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS estimates (id TEXT PRIMARY KEY, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quotes (
    id TEXT PRIMARY KEY, customer TEXT NOT NULL, status TEXT NOT NULL, estimate TEXT NOT NULL,
    created_at TEXT NOT NULL, published_at TEXT, withdrawn_at TEXT, withdraw_reason TEXT
);
"""


class QuoteError(ValueError):
    """A quote rule was broken."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class QuoteStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)

    def _write(self, sql: str, *values) -> int:
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(sql, values).rowcount

    def _read(self, sql: str, *values):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return db.execute(sql, values).fetchone()

    def add_estimate(self, details: dict) -> str:
        estimate_id = f"E-{uuid4().hex[:8]}"
        # Benchmark latency figures stay out of customer quotes.
        kept = {k: v for k, v in details.items() if k not in ("latency", "latency_warning")}
        self._write("INSERT INTO estimates VALUES (?, ?)", estimate_id, json.dumps(kept))
        return estimate_id

    def save(self, estimate_id: str, customer: str) -> dict:
        if not customer.strip():
            raise QuoteError("The customer name is empty.")
        row = self._read("SELECT details FROM estimates WHERE id = ?", estimate_id)
        if row is None:
            raise QuoteError(f"There is no estimate {estimate_id}. Calculate one first.")
        quote_id = f"Q-{uuid4().hex[:8]}"
        self._write("INSERT INTO quotes (id, customer, status, estimate, created_at) VALUES (?, ?, 'draft', ?, ?)",
                    quote_id, customer.strip(), row["details"], now())
        return self.get(quote_id)

    def get(self, quote_id: str) -> dict:
        row = self._read("SELECT * FROM quotes WHERE id = ?", quote_id)
        if row is None:
            raise QuoteError(f"There is no quote {quote_id}.")
        return dict(row) | {"estimate": json.loads(row["estimate"])}

    def require_status(self, quote_id: str, status: str) -> dict:
        quote = self.get(quote_id)
        if quote["status"] != status:
            raise QuoteError(f"Quote {quote_id} is {quote['status']}. It must be {status} for this.")
        return quote

    # The status check is part of each UPDATE, so two requests can't both succeed.

    def publish(self, quote_id: str) -> dict:
        changed = self._write("UPDATE quotes SET status = 'published', published_at = ? "
                              "WHERE id = ? AND status = 'draft'", now(), quote_id)
        return self.get(quote_id) if changed else self.require_status(quote_id, "draft")

    def withdraw(self, quote_id: str, reason: str) -> dict:
        changed = self._write("UPDATE quotes SET status = 'withdrawn', withdrawn_at = ?, withdraw_reason = ? "
                              "WHERE id = ? AND status = 'published'", now(), reason, quote_id)
        return self.get(quote_id) if changed else self.require_status(quote_id, "published")
