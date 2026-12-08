"""The full conversation through the web server, with a scripted model."""

from fastapi.testclient import TestClient

from advisor.config import Config
from advisor.web import create_app
from tests.conftest import PRICING
from tests.helpers import COMPARE, FORM, FakeProvider, last_result, say, use


def make_browser(tmp_path, *answers):
    config = Config("fake", "fake", {}, 10, PRICING, tmp_path / "quotes.db")
    provider = FakeProvider(*answers)
    return TestClient(create_app(config, lambda: provider), base_url="http://localhost")


def test_from_vague_request_to_withdrawn_quote(tmp_path):
    quote_id = {}

    def save(messages):
        return use("save_quote", estimate_id=last_result(messages)["ranked"][0]["estimate_id"], customer_name="Acme")

    def saved(messages):
        quote_id["id"] = last_result(messages)["id"]
        return say("Saved.")

    browser = make_browser(
        tmp_path,
        say("How many requests a day?"),
        use("compare_models", **COMPARE), say("alpha-small, at $465.00 a month."),
        save, saved,
        lambda _: use("publish_quote", quote_id=quote_id["id"]), say("Published."),
        lambda _: use("withdraw_quote", quote_id=quote_id["id"], reason="Wrong model"), say("Withdrawn."),
    )
    chat_id = None

    def send(message, **extra):
        nonlocal chat_id
        data = browser.post("/api/chat", json={"chat_id": chat_id, "message": message, **extra}).json()
        chat_id = data["chat_id"]
        return data

    def confirm(data):
        body = {"chat_id": chat_id, "action_id": data["pending"]["id"], "approved": True}
        return browser.post("/api/confirm", json=body).json()["cards"][0]["result"]["status"]

    assert send("I need a chatbot")["reply"] == "How many requests a day?"
    data = send("Here is the form", workload=FORM | {"max_latency_seconds": "2"})
    assert data["reply"] == "alpha-small, at $465.00 a month."
    assert data["cards"][0]["result"]["ranked"][0]["model"] == "alpha-small"
    assert send("Save it for Acme")["cards"][0]["result"]["status"] == "draft"
    assert confirm(send("Publish it")) == "published"
    assert confirm(send("Withdraw it, wrong model")) == "withdrawn"


def test_page_and_errors(tmp_path):
    browser = make_browser(tmp_path)
    assert "AI Cost Advisor" in browser.get("/").text
    assert browser.post("/api/chat", json={"chat_id": "unknown", "message": "Hi"}).status_code == 404
    assert browser.get("/", headers={"host": "evil.example"}).status_code == 400
