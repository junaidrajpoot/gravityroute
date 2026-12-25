"""Long jobs keep running through short outages.

Two behaviours: a model that just failed is tried last for a while, and a chain
whose every model failed transiently before any output runs again after a wait.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest

from gravityroute.application.errors import InvalidRequestError
from gravityroute.application.execution import stall_timeout as first_timeout
from gravityroute.application.model_fallback import stream_model_candidates
from gravityroute.application.model_fallback.health import CandidateHealth
from gravityroute.application.model_fallback.types import CandidateStreamOpener
from gravityroute.application.routing import (
    ProviderModelCandidate,
    ProviderModelTarget,
)
from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.stream_delivery import (
    StreamDeliveryState,
    bind_stream_delivery,
    current_stream_delivery,
)
from gravityroute.core.stream_output import StreamOutput
from gravityroute.core.stream_recovery import ContinuationSeed

PRIMARY = ProviderModelCandidate(ProviderModelTarget("gemini", "g", "gemini/g"))
FALLBACK = ProviderModelCandidate(
    ProviderModelTarget("open_router", "o", "open_router/o")
)
CANDIDATES = (PRIMARY, FALLBACK)


def _rate_limited(retryable: bool = True) -> ExecutionFailure:
    return ExecutionFailure(FailureKind.RATE_LIMIT, 429, "slow down", retryable)


async def _ok(text: str) -> AsyncIterator[StreamOutput]:
    yield StreamOutput((text,))


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def _collect(
    open_candidate: CandidateStreamOpener,
    *,
    health: CandidateHealth,
    retry_rounds: int = 0,
    cooldown_seconds: float = 60.0,
    stall_timeout: float = 0.0,
    sleeps: list[float] | None = None,
) -> list[tuple[object, ...]]:
    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    with bind_stream_delivery(StreamDeliveryState()):
        return [
            chunk.frames
            async for chunk in stream_model_candidates(
                CANDIDATES,
                open_candidate,
                get_delivery=current_stream_delivery,
                request_id="long-job",
                wire_api="messages",
                retry_rounds=retry_rounds,
                cooldown_seconds=cooldown_seconds,
                stall_timeout=stall_timeout,
                health=health,
                sleep=sleep,
            )
        ]


@pytest.mark.asyncio
async def test_failed_primary_is_tried_last_on_the_next_request() -> None:
    clock = Clock()
    health = CandidateHealth(clock=clock)
    opened: list[str] = []

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        opened.append(candidate.target.provider_id)
        if candidate is PRIMARY:
            raise _rate_limited()
        return _ok(candidate.target.provider_id)

    assert await _collect(open_candidate, health=health) == [("open_router",)]
    assert opened == ["gemini", "open_router"]

    opened.clear()
    assert await _collect(open_candidate, health=health) == [("open_router",)]
    assert opened == ["open_router"]


@pytest.mark.asyncio
async def test_cooled_primary_keeps_its_primary_request_index() -> None:
    health = CandidateHealth(clock=Clock())
    health.record_failure(PRIMARY, _rate_limited(), 60)
    indexes: list[tuple[int, str]] = []

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        indexes.append((index, candidate.target.provider_id))
        if candidate is FALLBACK:
            raise _rate_limited()
        return _ok("primary")

    assert await _collect(open_candidate, health=health) == [("primary",)]
    # Index 0 still means "the primary request", whatever the try order.
    assert indexes == [(1, "open_router"), (0, "gemini")]


@pytest.mark.asyncio
async def test_cooldown_expires() -> None:
    clock = Clock()
    health = CandidateHealth(clock=clock)
    health.record_failure(PRIMARY, _rate_limited(), 60)
    assert [c for _, c in health.order(CANDIDATES)] == [FALLBACK, PRIMARY]
    clock.now += 61
    assert [c for _, c in health.order(CANDIDATES)] == [PRIMARY, FALLBACK]


def test_request_specific_failures_do_not_cool_a_model() -> None:
    health = CandidateHealth(clock=Clock())
    too_long = ExecutionFailure(
        FailureKind.CONTEXT_WINDOW_EXCEEDED, 400, "too long", False
    )
    health.record_failure(PRIMARY, too_long, 60)
    assert not health.cooling(PRIMARY)


def test_success_clears_a_cooldown() -> None:
    health = CandidateHealth(clock=Clock())
    health.record_failure(PRIMARY, _rate_limited(), 60)
    health.record_success(PRIMARY)
    assert not health.cooling(PRIMARY)


@pytest.mark.asyncio
async def test_whole_chain_retries_after_a_transient_outage() -> None:
    health = CandidateHealth(clock=Clock())
    sleeps: list[float] = []
    attempts = 0

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        nonlocal attempts
        attempts += 1
        if attempts <= 4:  # Both models fail for two full rounds.
            raise _rate_limited()
        return _ok("recovered")

    frames = await _collect(
        open_candidate, health=health, retry_rounds=2, sleeps=sleeps
    )
    assert frames == [("recovered",)]
    assert len(sleeps) == 2


@pytest.mark.asyncio
async def test_retry_rounds_are_bounded() -> None:
    health = CandidateHealth(clock=Clock())
    sleeps: list[float] = []

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        raise _rate_limited()

    with pytest.raises(ExecutionFailure):
        await _collect(open_candidate, health=health, retry_rounds=1, sleeps=sleeps)
    assert len(sleeps) == 1


@pytest.mark.asyncio
async def test_rejections_are_not_retried() -> None:
    health = CandidateHealth(clock=Clock())
    sleeps: list[float] = []

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        raise InvalidRequestError("cannot represent")

    with pytest.raises(InvalidRequestError):
        await _collect(open_candidate, health=health, retry_rounds=3, sleeps=sleeps)
    assert sleeps == []


@pytest.mark.asyncio
async def test_no_retry_once_output_reached_the_client() -> None:
    health = CandidateHealth(clock=Clock())
    sleeps: list[float] = []

    async def fails_after_output() -> AsyncIterator[StreamOutput]:
        yield StreamOutput(("partial",))
        current = current_stream_delivery()
        assert current is not None
        current.release_content()
        raise _rate_limited()

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        return fails_after_output()

    with pytest.raises(ExecutionFailure):
        await _collect(open_candidate, health=health, retry_rounds=3, sleeps=sleeps)
    assert sleeps == []


@pytest.mark.asyncio
async def test_provider_declared_long_cooldown_is_not_retried() -> None:
    health = CandidateHealth(clock=Clock())
    sleeps: list[float] = []

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        raise _rate_limited(retryable=False)

    with pytest.raises(ExecutionFailure):
        await _collect(open_candidate, health=health, retry_rounds=3, sleeps=sleeps)
    assert sleeps == []
    # The model still moves to the back of the line for later requests.
    assert health.cooling(PRIMARY)


async def _silent_then(text: str, seconds: float) -> AsyncIterator[StreamOutput]:
    await asyncio.sleep(seconds)
    yield StreamOutput((text,))


@pytest.mark.asyncio
async def test_stalled_model_hands_over_and_cools_down() -> None:
    health = CandidateHealth(clock=Clock())

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        if candidate is PRIMARY:
            return _silent_then("too late", 5)
        return _ok("fallback")

    frames = await _collect(open_candidate, health=health, stall_timeout=0.05)
    assert frames == [("fallback",)]
    assert health.cooling(PRIMARY)


@pytest.mark.asyncio
async def test_stalled_connection_hands_over() -> None:
    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        if candidate is PRIMARY:
            await asyncio.sleep(5)
        return _ok(candidate.target.provider_id)

    frames = await _collect(
        open_candidate, health=CandidateHealth(clock=Clock()), stall_timeout=0.05
    )
    assert frames == [("open_router",)]


@pytest.mark.asyncio
async def test_last_model_is_never_cut_off() -> None:
    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        if candidate is PRIMARY:
            raise _rate_limited(retryable=False)
        return _silent_then("slow but complete", 0.2)

    frames = await _collect(
        open_candidate, health=CandidateHealth(clock=Clock()), stall_timeout=0.05
    )
    assert frames == [("slow but complete",)]


@pytest.mark.asyncio
async def test_output_already_flowing_is_never_cut_off() -> None:
    async def slow_stream() -> AsyncIterator[StreamOutput]:
        yield StreamOutput(("first",))
        await asyncio.sleep(0.2)
        yield StreamOutput(("second",))

    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        return slow_stream()

    frames = await _collect(
        open_candidate, health=CandidateHealth(clock=Clock()), stall_timeout=0.05
    )
    assert frames == [("first",), ("second",)]


def test_stall_timeout_grows_with_prompt_size() -> None:
    assert first_timeout(20, 0) == 20
    assert first_timeout(20, 900_000) == pytest.approx(155)
    assert first_timeout(0, 900_000) == 0


def test_repeated_failures_keep_a_model_out_longer_until_it_succeeds() -> None:
    clock = Clock()
    health = CandidateHealth(clock=clock)
    failure = ExecutionFailure(FailureKind.TIMEOUT, 504, "stalled", True)
    for expected in (60, 120, 240, 480, 600, 600):
        health.record_failure(PRIMARY, failure, 60)
        clock.now += expected - 1
        assert health.cooling(PRIMARY), expected
        clock.now += 1
        assert not health.cooling(PRIMARY), expected
    health.record_success(PRIMARY)
    health.record_failure(PRIMARY, failure, 60)
    clock.now += 60
    assert not health.cooling(PRIMARY)
