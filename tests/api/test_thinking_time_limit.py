"""A model still only thinking after the limit hands the reply to the next one.

Seen live: a small free model answered a quick test fast, then streamed
thinking for 8 minutes on real work while Claude Desktop showed "Thinking".
"""

import asyncio
from collections.abc import AsyncIterator
from typing import override

from gravityroute.application.ports import ProviderCall
from gravityroute.config.model_refs import ModelFallback
from gravityroute.config.settings import Settings
from gravityroute.core.anthropic import MessagesRequest
from gravityroute.core.anthropic.sse import parse_sse_text
from gravityroute.core.anthropic.streaming import format_sse_event
from gravityroute.core.stream_output import StreamOutput
from gravityroute.core.stream_recovery import ContinuationSeed
from tests.api.model_fallback_support import (
    ControlledFallbackProvider,
    fallback_client,
    messages_payload,
)

THOUGHT = "Let me think about this. "


def _start(model: str) -> str:
    return format_sse_event(
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_slow",
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 3, "output_tokens": 0},
            },
        },
    )


class SeedRecorder(ControlledFallbackProvider):
    """Answers like a normal fallback and records the continuation it got."""

    def __init__(self, text: str) -> None:
        super().__init__(text=text)
        self.seeds: list[ContinuationSeed | None] = []

    @override
    async def stream_messages(
        self, request: MessagesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        self.seeds.append(call.continuation)
        async for chunk in super().stream_messages(request, call):
            yield chunk


class EndlessThinker(ControlledFallbackProvider):
    """Streams thinking forever, a little at a time, and never answers."""

    def __init__(self, *, then_answer_after: int | None = None) -> None:
        super().__init__()
        self.then_answer_after = then_answer_after

    @override
    async def stream_messages(
        self, request: MessagesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        self.stream_models.append(request.model)
        try:
            yield StreamOutput((_start(call.response_model or request.model),))
            yield StreamOutput(
                (
                    format_sse_event(
                        "content_block_start",
                        {
                            "type": "content_block_start",
                            "index": 0,
                            "content_block": {"type": "thinking", "thinking": ""},
                        },
                    ),
                )
            )
            count = 0
            while self.then_answer_after is None or count < self.then_answer_after:
                count += 1
                await asyncio.sleep(0.02)
                yield StreamOutput(
                    (
                        format_sse_event(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": 0,
                                "delta": {
                                    "type": "thinking_delta",
                                    "thinking": THOUGHT,
                                },
                            },
                        ),
                    )
                )
            for event, data in (
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                (
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": 1,
                        "content_block": {"type": "text", "text": ""},
                    },
                ),
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 1,
                        "delta": {"type": "text_delta", "text": "slow answer"},
                    },
                ),
                ("content_block_stop", {"type": "content_block_stop", "index": 1}),
                (
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                        "usage": {"input_tokens": 3, "output_tokens": 9},
                    },
                ),
                ("message_stop", {"type": "message_stop"}),
            ):
                yield StreamOutput((format_sse_event(event, data),))
        finally:
            self.close_calls += 1


def _settings(limit: float) -> Settings:
    return Settings(
        model="nvidia_nim/primary-model",
        model_fallbacks=(ModelFallback(model="groq/fallback-model"),),
        model_thinking_timeout_seconds=limit,
        model_stall_timeout_seconds=0,
    )


def test_overthinking_model_hands_the_reply_to_the_next_one() -> None:
    slow = EndlessThinker()
    fallback = SeedRecorder("fast answer")
    with fallback_client(slow, fallback, settings=_settings(0.3)) as client:
        response = client.post("/v1/messages", json=messages_payload(stream=True))

    assert response.status_code == 200
    events = parse_sse_text(response.text)
    names = [event.event for event in events]
    # One reply: the slow model's thinking, then the next model's answer.
    assert names.count("message_start") == 1
    assert names.count("message_stop") == 1
    assert THOUGHT in response.text
    assert "fast answer" in response.text
    assert slow.close_calls == 1
    # The next model was told what had been shown, to continue from there.
    seed = fallback.seeds[-1]
    assert seed is not None
    assert THOUGHT in seed.readable_text("thinking")


def test_model_that_starts_answering_in_time_is_kept() -> None:
    slow = EndlessThinker(then_answer_after=3)
    fallback = ControlledFallbackProvider(text="fast answer")
    with fallback_client(slow, fallback, settings=_settings(5)) as client:
        response = client.post("/v1/messages", json=messages_payload(stream=True))

    assert "slow answer" in response.text
    assert "fast answer" not in response.text
    assert fallback.stream_models == []


def test_zero_turns_the_limit_off() -> None:
    slow = EndlessThinker(then_answer_after=20)
    fallback = ControlledFallbackProvider(text="fast answer")
    with fallback_client(slow, fallback, settings=_settings(0)) as client:
        response = client.post("/v1/messages", json=messages_payload(stream=True))

    assert "slow answer" in response.text
    assert fallback.stream_models == []


def test_last_model_in_the_chain_is_never_cut_off() -> None:
    slow = EndlessThinker(then_answer_after=30)
    unused = ControlledFallbackProvider(text="unused")
    settings = Settings(
        model="nvidia_nim/primary-model",
        model_fallbacks=(),
        model_thinking_timeout_seconds=0.1,
        model_stall_timeout_seconds=0,
    )
    with fallback_client(slow, unused, settings=settings) as client:
        response = client.post("/v1/messages", json=messages_payload(stream=True))

    assert "slow answer" in response.text
