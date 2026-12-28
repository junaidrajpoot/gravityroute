"""Antigravity gets a live timer for a quiet model; the reply is unchanged."""

import asyncio
from collections.abc import AsyncIterator, Callable
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gravityroute.api import thinking_timer
from gravityroute.api.response_streams import ManagedStreamingResponse
from gravityroute.application.ports import ProviderCall
from gravityroute.config.settings import Settings
from gravityroute.core.chat_completions.request import ChatRequest
from gravityroute.core.chat_completions.response import ChatOutput
from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.json_types import (
    JsonObject,
    json_object,
    json_objects,
    load_json_value,
)
from gravityroute.core.stream_output import StreamOutput
from tests.api.support import create_test_app, provider_manager_for_app

type Stream = Callable[[ChatRequest, ProviderCall], AsyncIterator[StreamOutput]]

ANTIGRAVITY = "antigravity/hub/2.43.0 (aidev_client; os_type=darwin)"
QUIET = 0.15


@pytest.fixture(autouse=True)
def fast_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(thinking_timer, "TIMER_DELAY_SECONDS", 0.05)


def app_with(stream: Stream, settings: Settings | None = None) -> FastAPI:
    provider = Mock()
    provider.cleanup = AsyncMock()
    provider.list_model_infos = AsyncMock(return_value=frozenset())
    provider.stream_chat = stream
    return create_test_app(
        settings or Settings(MODEL="groq/first"), providers={"groq": provider}
    )


def post(
    app: FastAPI, user_agent: str = ANTIGRAVITY
) -> tuple[int, list[JsonObject], list[JsonObject]]:
    """Return the status, every event and every delta of one streamed reply."""
    body = {
        "model": "public",
        "stream": True,
        "messages": [{"role": "user", "content": "Hello"}],
    }
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions", json=body, headers={"User-Agent": user_agent}
        )
        assert provider_manager_for_app(app)._current.active_leases == 0
    if not response.headers["content-type"].startswith("text/event-stream"):
        return response.status_code, [json_object(load_json_value(response.text))], []
    events = [
        json_object(load_json_value(line[6:]))
        for line in response.text.splitlines()
        if line.startswith("data: ") and line != "data: [DONE]"
    ]
    deltas = [
        json_object(choice["delta"])
        for event in events
        for choice in json_objects(event.get("choices", []))
    ]
    return response.status_code, events, deltas


def timers(deltas: list[JsonObject]) -> int:
    return sum("reasoning_content" in delta for delta in deltas)


def answer(deltas: list[JsonObject]) -> str:
    return "".join(str(delta.get("content") or "") for delta in deltas)


def replying(*pauses: float) -> Stream:
    async def stream(
        request: ChatRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        output = ChatOutput(call.response_model)
        yield StreamOutput(tuple(output.start()))
        for pause, text in zip(pauses, ("Hello ", "world"), strict=True):
            await asyncio.sleep(pause)
            yield StreamOutput(tuple(output.text(text)))
        yield StreamOutput(tuple(output.finish("stop")))

    return stream


@pytest.mark.parametrize(
    ("pauses", "user_agent", "expected"),
    [
        ((QUIET, 0), ANTIGRAVITY, 1),
        ((0, QUIET), ANTIGRAVITY, 0),
        ((0, 0), ANTIGRAVITY, 0),
        ((QUIET, 0), "OpenAI/Python 2.0", 0),
    ],
    ids=["quiet-start", "quiet-later", "fast", "other-client"],
)
def test_timer_starts_only_for_a_quiet_start_in_antigravity(
    pauses: tuple[float, float], user_agent: str, expected: int
) -> None:
    status, _, deltas = post(app_with(replying(*pauses)), user_agent)
    assert (status, answer(deltas), timers(deltas)) == (200, "Hello world", expected)


def failure() -> ExecutionFailure:
    return ExecutionFailure(
        kind=FailureKind.OVERLOADED, status_code=529, message="busy", retryable=True
    )


def test_a_backup_still_takes_over_after_the_timer_started() -> None:
    async def stream(
        request: ChatRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        if request.model == "first":
            await asyncio.sleep(QUIET)
            raise failure()
        async for chunk in replying(QUIET, 0)(request, call):
            yield chunk

    settings = Settings(MODEL="groq/first", MODEL_FALLBACKS=[{"model": "groq/second"}])
    status, _, deltas = post(app_with(stream, settings))
    assert (status, answer(deltas), timers(deltas)) == (200, "Hello world", 1)


@pytest.mark.parametrize("quiet", [0, QUIET])
def test_a_failure_is_always_visible(quiet: float) -> None:
    async def stream(
        request: ChatRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        await asyncio.sleep(quiet)
        if quiet >= 0:
            raise failure()
        yield StreamOutput(())

    settings = Settings(MODEL="groq/first", MODEL_FALLBACK_RETRY_ROUNDS=0)
    status, events, deltas = post(app_with(stream, settings))
    if quiet:
        # Antigravity drops errors inside a started stream.
        assert (status, timers(deltas)) == (200, 1)
        assert answer(deltas) == "GravityRoute could not get an answer: busy"
        assert next(json_objects(events[-1]["choices"]))["finish_reason"] == "stop"
    else:
        assert status == 529
        assert "busy" in str(json_object(events[0]["error"])["message"])


@pytest.mark.asyncio
@pytest.mark.parametrize("opened", [False, True])
async def test_closing_stops_the_model(opened: bool) -> None:
    closed = asyncio.Event()

    async def wait_forever() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def body() -> AsyncIterator[str]:
        await wait_forever()
        yield "never"

    async def opening() -> ManagedStreamingResponse:
        if not opened:
            await wait_forever()
        return ManagedStreamingResponse(body())

    response = await thinking_timer.with_thinking_timer(opening(), model="m")
    assert isinstance(response, ManagedStreamingResponse)
    assert "reasoning_content" in str(await anext(aiter(response.body_iterator)))
    await response.aclose()
    assert closed.is_set()
