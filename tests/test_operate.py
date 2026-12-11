"""Operate: reports and warning rules read the record, never the model."""

import sqlite3
from contextlib import closing

from advisor.operate import changes, daily_counts, find_problems
from tests.helpers import CHATBOT
from tests.test_quotes import publish


def save(toolbox, customer="Acme"):
    return toolbox.save_quote(toolbox.calculate_cost("alpha-small", "off", **CHATBOT)["estimate_id"], customer)["id"]


def test_report_lists_changes_and_daily_counts(toolbox, quotes):
    publish(quotes, save(toolbox))
    events = quotes.audit.read()
    assert [e["event"] for e in changes(events)] == ["quote_saved", "quote_published"]
    (counts,) = daily_counts(events).values()
    assert counts["quote_published"] == 1


def test_no_warnings_for_quotes_made_through_the_agent(toolbox, quotes):
    publish(quotes, save(toolbox))
    assert find_problems(quotes) == []


def test_warns_about_changes_made_around_the_agent(toolbox, quotes):
    quote_id = save(toolbox)
    with closing(sqlite3.connect(quotes.path)) as db, db:
        db.execute("UPDATE quotes SET status = 'published' WHERE id = ?", (quote_id,))
        db.execute("INSERT INTO quotes (id, customer, status, estimate, created_at) "
                   "VALUES ('Q-00000000', 'Sneaky', 'draft', '{}', 'now')")
    problems = find_problems(quotes)
    assert any(f"{quote_id} is published with no approved publish" in p for p in problems)
    assert any("Q-00000000 was created outside the agent" in p for p in problems)


def test_discard_shows_in_the_report_with_no_warning(toolbox, quotes):
    quotes.discard(save(toolbox), "Saved by mistake", "ops@example.com")
    assert [e["event"] for e in changes(quotes.audit.read())][-1] == "quote_discarded"
    assert find_problems(quotes) == []


def test_smoke_test_passes_and_fails_for_the_right_reasons(tmp_path, monkeypatch, capsys):
    from advisor.config import load_config
    from advisor.operate import smoke

    config = load_config()
    config.database = tmp_path / "quotes.db"
    config.stop_file = tmp_path / "STOP"
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("advisor.operate.PRICE_MAX_AGE_DAYS", 10**6)  # the price dates are checked separately
    assert smoke(config) == 0

    config.stop_file.touch()
    monkeypatch.delenv("OPENAI_API_KEY")
    assert smoke(config) == 1
    output = capsys.readouterr().out
    assert "FAIL  the stop switch is off" in output
    assert "FAIL  the provider's API key is set" in output


def test_old_prices_fail_the_smoke_test(monkeypatch):
    import pytest

    from advisor.config import load_config
    from advisor.operate import fresh_prices

    monkeypatch.setattr("advisor.operate.PRICE_MAX_AGE_DAYS", -1)
    with pytest.raises(RuntimeError, match="update these in pricing.json"):
        fresh_prices(load_config())
