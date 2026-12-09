"""The web server: one page, a chat endpoint and a confirm endpoint."""

from decimal import Decimal
from functools import cache
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from advisor.agent import Agent, NotWaiting
from advisor.config import Config, load_config
from advisor.costs import load_models
from advisor.providers.base import load_provider
from advisor.quotes import QuoteStore
from advisor.tools import Toolbox

PAGE = Path(__file__).parent / "static" / "index.html"


class CheckedWorkload(BaseModel):
    """The form, as the user submitted it. An empty field means they're not sure."""
    calls_per_day: Decimal | None
    input_tokens: Decimal | None
    answer_tokens: Decimal | None
    thinking_tokens: Decimal | None
    cache_hit_percent: Decimal | None
    mode: str | None
    max_latency_seconds: Decimal | None
    capability: str | None


class ChatRequest(BaseModel):
    chat_id: str | None = None  # empty for a new chat
    message: str = Field(min_length=1, max_length=20_000)
    workload: CheckedWorkload | None = None  # sent when the user submits the form
    approved_models: list[str] = []  # sent when the user presses Include


class ConfirmRequest(BaseModel):
    chat_id: str
    action_id: str
    approved: bool


def create_app(config: Config, get_provider=None) -> FastAPI:
    app = FastAPI(title="AI Cost Advisor")
    # Only answer requests addressed to this machine.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    toolbox = Toolbox(load_models(config.pricing_file, config.latency_file), QuoteStore(config.database))
    chats: dict[str, tuple[Agent, Lock]] = {}  # kept in memory, so a restart clears them

    if get_provider is None:
        @cache
        def get_provider():
            return load_provider(config.provider, config.model, config.options)

    def take_turn(chat_id, action):
        if chat_id not in chats:
            raise HTTPException(404, "This chat has ended. Refresh the page to start a new one.")
        agent, lock = chats[chat_id]
        with lock:
            try:
                turn = action(agent)
            except NotWaiting as error:
                raise HTTPException(409, str(error)) from error
            return {"chat_id": chat_id, "reply": turn.reply, "cards": turn.cards, "pending": turn.pending}

    @app.get("/")
    def page():
        return FileResponse(PAGE)

    @app.post("/api/chat")
    def chat(request: ChatRequest):
        chat_id = request.chat_id
        if chat_id is None:
            chat_id = uuid4().hex
            chats[chat_id] = (Agent(get_provider, toolbox, config.max_steps, config.stop_file, requester=f"chat:{chat_id}"), Lock())
        workload = request.workload.model_dump() if request.workload else None
        return take_turn(chat_id, lambda agent: agent.send(request.message, workload, request.approved_models))

    @app.post("/api/confirm")
    def confirm(request: ConfirmRequest):
        return take_turn(request.chat_id, lambda agent: agent.confirm(request.action_id, request.approved))

    return app


def main_app() -> FastAPI:
    return create_app(load_config())
