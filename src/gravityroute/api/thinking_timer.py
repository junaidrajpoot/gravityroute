"""Start Antigravity's live "Thinking for 12s" timer while a model is quiet.

Antigravity shows a still "Working" until it receives ``reasoning_content``.
It never shows that text or sends it back, so one chunk is enough: it only
starts the timer.
"""

import asyncio
from collections.abc import AsyncIterator, Coroutine, Mapping
from time import monotonic
from typing import Any

from fastapi.responses import Response

from gravityroute.core.async_iterators import try_close_async_iterator
from gravityroute.core.chat_completions.response import ChatOutput
from gravityroute.core.json_types import JsonObject, json_object, load_json_value

from .response_streams import CHAT_SSE_RESPONSE_HEADERS, ManagedStreamingResponse
from .stream_frames import frame_data

TIMER_DELAY_SECONDS = 2.0
_VISIBLE_FIELDS = ("content", "tool_calls", "reasoning_content")


def shows_thinking_timer(headers: Mapping[str, str]) -> bool:
    return headers.get("user-agent", "").lower().startswith("antigravity/")


async def with_thinking_timer(
    opening: Coroutine[Any, Any, Response], *, model: str
) -> Response:
    """Serve ``opening``, starting the timer if nothing visible arrives soon.

    An error that arrives before the timer keeps its own status. After that
    the stream has started, and Antigravity would drop an error sent inside it
    and end silently, so the reason is given as the reply.
    """
    stream = _TimedStream(asyncio.create_task(opening), model)
    try:
        await asyncio.wait({stream.opening}, timeout=TIMER_DELAY_SECONDS)
        if stream.opening.done():
            response = stream.opening.result()
            if not isinstance(response, ManagedStreamingResponse):
                return response
    except BaseException:
        await stream.aclose()
        raise
    return ManagedStreamingResponse(
        stream, media_type="text/event-stream", headers=CHAT_SSE_RESPONSE_HEADERS
    )


class _TimedStream(AsyncIterator[str]):
    def __init__(self, opening: asyncio.Task[Response], model: str) -> None:
        self.opening = opening
        self._model = model
        self._body: AsyncIterator[Any] | None = None
        self._reading: asyncio.Task[str | None] | None = None
        self._timer_at: float | None = monotonic() + TIMER_DELAY_SECONDS
        self._closed = False

    def __aiter__(self) -> _TimedStream:
        return self

    async def __anext__(self) -> str:
        if self._closed:
            raise StopAsyncIteration
        if self._reading is None:
            self._reading = asyncio.create_task(self._read())
        if self._timer_at is not None:
            # Waiting never cancels the read, so no output can be lost.
            wait = max(0.0, self._timer_at - monotonic())
            await asyncio.wait({self._reading}, timeout=wait)
            if not self._reading.done():
                self._timer_at = None
                return _timer_frame(self._model)
        else:
            await asyncio.wait({self._reading})
        chunk = self._reading.result()
        self._reading = None
        if chunk is None:
            raise StopAsyncIteration
        if self._timer_at is not None and _needs_no_timer(chunk):
            self._timer_at = None
        return chunk

    async def _read(self) -> str | None:
        """Read the next chunk, or ``None`` when the reply is complete."""
        if self._body is None:
            # Shielded: ``aclose`` owns the opening task.
            response = await asyncio.shield(self.opening)
            if not isinstance(response, ManagedStreamingResponse):
                self._body = _nothing()
                return _failure_reply(self._model, bytes(response.body))
            self._body = aiter(response.body_iterator)
        chunk = await anext(self._body, None)
        if chunk is None or isinstance(chunk, str):
            return chunk
        return bytes(chunk).decode()

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        tasks = [task for task in (self._reading, self.opening) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        body = self._body
        opened = not self.opening.cancelled() and self.opening.exception() is None
        if body is None and opened:
            response = self.opening.result()
            if isinstance(response, ManagedStreamingResponse):
                body = aiter(response.body_iterator)
        if body is not None:
            error = await try_close_async_iterator(body)
            if error is not None:
                raise error


def _timer_frame(model: str) -> str:
    delta: JsonObject = {
        "role": "assistant",
        "reasoning_content": "Waiting for the model.",
    }
    return "".join(ChatOutput(model).delta(delta))


def _failure_reply(model: str, body: bytes) -> str:
    error = json_object(json_object(load_json_value(body.decode()))["error"])
    output = ChatOutput(model)
    text = f"GravityRoute could not get an answer: {error['message']}"
    return "".join(output.text(text) + output.finish("stop"))


def _needs_no_timer(chunk: str) -> bool:
    """Whether Antigravity shows this chunk itself, or the reply is ending."""
    for frame in chunk.split("\n\n"):
        payload = frame_data(frame)
        if payload is None:
            if "[DONE]" in frame:
                return True
            continue
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return True
        choice = choices[0]
        if not isinstance(choice, dict) or choice.get("finish_reason"):
            return True
        delta = choice.get("delta")
        if isinstance(delta, dict) and any(delta.get(key) for key in _VISIBLE_FIELDS):
            return True
    return False


async def _nothing() -> AsyncIterator[str]:
    return
    yield
