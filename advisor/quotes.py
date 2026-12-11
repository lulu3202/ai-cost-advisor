"""Stores estimates and quotes, and enforces the status rules: draft, then published, then withdrawn.

A draft that should never have been saved can be discarded by an operator instead.
"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from advisor.audit import AuditLog

SCHEMA = """
CREATE TABLE IF NOT EXISTS estimates (id TEXT PRIMARY KEY, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quotes (
    id TEXT PRIMARY KEY, customer TEXT NOT NULL, status TEXT NOT NULL, estimate TEXT NOT NULL,
    created_at TEXT NOT NULL, published_at TEXT, withdrawn_at TEXT, withdraw_reason TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, quote_id TEXT NOT NULL, action TEXT NOT NULL, decided_at TEXT NOT NULL, used_at TEXT
);
"""


class QuoteError(ValueError):
    """A quote rule was broken."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class QuoteStore:
    def __init__(self, path: Path, audit: AuditLog | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.audit = audit or AuditLog(path.with_name("audit.jsonl"))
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
        self.audit.record("estimate_added", estimate_id=estimate_id, model=kept.get("model"),
                          monthly_cost=kept.get("monthly_cost"))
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
        self.audit.record("quote_saved", quote_id=quote_id, estimate_id=estimate_id, customer=customer.strip())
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

    def all(self) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT id, customer, status FROM quotes")]

    # ---------- Approvals: written only when a person presses Confirm ----------

    def record_approval(self, approval_id: str, quote_id: str, action: str) -> None:
        self._write("INSERT INTO approvals (id, quote_id, action, decided_at) VALUES (?, ?, ?, ?)",
                    approval_id, quote_id, action, now())
        self.audit.record("approval_recorded", approval_id=approval_id, quote_id=quote_id, action=action)

    def _use_approval(self, approval_id: str | None, quote_id: str, action: str) -> None:
        """Each approval works once, for exactly this quote and action."""
        used = approval_id and self._write(
            "UPDATE approvals SET used_at = ? WHERE id = ? AND quote_id = ? AND action = ? AND used_at IS NULL",
            now(), approval_id, quote_id, action)
        if not used:
            raise QuoteError(f"{action} on {quote_id} needs a person's approval.")

    # The status check is part of each UPDATE, so two requests can't both succeed.

    def publish(self, quote_id: str, approval_id: str | None = None) -> dict:
        self._use_approval(approval_id, quote_id, "publish_quote")
        changed = self._write("UPDATE quotes SET status = 'published', published_at = ? "
                              "WHERE id = ? AND status = 'draft'", now(), quote_id)
        if not changed:
            return self.require_status(quote_id, "draft")
        self.audit.record("quote_published", quote_id=quote_id, approval_id=approval_id)
        return self.get(quote_id)

    def withdraw(self, quote_id: str, reason: str, approval_id: str | None = None,
                 operator: str | None = None) -> dict:
        """Through the agent this needs an approval. An operator can also withdraw directly."""
        if not operator:
            self._use_approval(approval_id, quote_id, "withdraw_quote")
        changed = self._write("UPDATE quotes SET status = 'withdrawn', withdrawn_at = ?, withdraw_reason = ? "
                              "WHERE id = ? AND status = 'published'", now(), reason, quote_id)
        if not changed:
            return self.require_status(quote_id, "published")
        self.audit.record("quote_withdrawn", quote_id=quote_id, reason=reason, approval_id=approval_id,
                          operator=operator)
        return self.get(quote_id)

    def discard(self, quote_id: str, reason: str, operator: str) -> dict:
        """The operator's one-step undo for a draft saved by mistake. The row stays, marked discarded."""
        if not reason.strip() or not operator.strip():
            raise QuoteError("Discarding needs a reason and the operator's name.")
        changed = self._write("UPDATE quotes SET status = 'discarded', withdrawn_at = ?, withdraw_reason = ? "
                              "WHERE id = ? AND status = 'draft'", now(), reason, quote_id)
        if not changed:
            return self.require_status(quote_id, "draft")
        self.audit.record("quote_discarded", quote_id=quote_id, reason=reason, operator=operator)
        return self.get(quote_id)
