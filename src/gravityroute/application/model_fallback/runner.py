"""Execute ordered model candidates while preserving safe response continuity."""

import asyncio
import sys
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing

from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.fallback_scope import with_next_model
from gravityroute.core.json_types import load_json_value
from gravityroute.core.request_outcomes import record_request_route
from gravityroute.core.stream_delivery import StreamDeliveryState
from gravityroute.core.stream_output import StreamOutput
from gravityroute.core.stream_recovery import (
    ContinuationSeed,
    RecoveryAction,
    SourceRecoverySnapshot,
    StreamFailureContext,
    assess_recovery,
)
from gravityroute.core.trace import close_stream_input

from ..errors import ApplicationError
from ..routing import ProviderModelCandidate
from .decision import CandidateFailure, Fail, Fallback, Handoff, next_step
from .health import CANDIDATE_HEALTH, CandidateHealth, worth_another_round
from .traces import (
    trace_fallback_round,
    trace_fallback_selected,
    trace_fallback_started,
)
from .types import CandidateStreamOpener, WireApi

# Waits between whole-chain rounds; the last value repeats for later rounds.
ROUND_BACKOFF_SECONDS = (5.0, 15.0, 30.0)


async def stream_model_candidates(
    candidates: tuple[ProviderModelCandidate, ...],
    open_candidate: CandidateStreamOpener,
    *,
    get_delivery: Callable[[], StreamDeliveryState | None],
    request_id: str,
    wire_api: WireApi,
    generation_id: int | None = None,
    retry_rounds: int = 0,
    cooldown_seconds: float = 0.0,
    stall_timeout: float = 0.0,
    thinking_timeout: float = 0.0,
    health: CandidateHealth = CANDIDATE_HEALTH,
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
) -> AsyncGenerator[StreamOutput]:
    """Run candidates sequentially, closing each before a safe model transition.

    Delivery is acquired on first iteration, after the response consumer binds it.
    The opener owns protocol-specific preparation; this iterator owns its streams.

    Candidates that failed recently are tried last (``cooldown_seconds``). When
    every candidate fails with a transient error before anything reached the
    client, the whole chain runs again after a backoff, up to ``retry_rounds``
    more times, so a long job rides out a short outage instead of stopping.

    A candidate that sends no output within ``stall_timeout`` seconds is
    abandoned for the next one; the last candidate of a round is never cut off.

    A candidate still only thinking ``thinking_timeout`` seconds after it
    started is cut off too, when the next one can safely continue the reply
    from what was already shown; otherwise it is left to finish.
    """
    delivery = get_delivery()
    if delivery is None:
        raise RuntimeError("Generation requires a response delivery context")
    round_number = 0
    while True:
        try:
            # Close the round (and its provider stream) as soon as the client
            # stops reading, not when the generator is garbage collected.
            async with aclosing(
                _stream_round(
                    candidates,
                    open_candidate,
                    delivery=delivery,
                    request_id=request_id,
                    wire_api=wire_api,
                    generation_id=generation_id,
                    cooldown_seconds=cooldown_seconds,
                    stall_timeout=stall_timeout,
                    thinking_timeout=thinking_timeout,
                    health=health,
                    first_round=round_number == 0,
                )
            ) as round_stream:
                async for chunk in round_stream:
                    yield chunk
            return
        except (ExecutionFailure, ApplicationError) as error:
            failure = (
                error
                if isinstance(error, ExecutionFailure)
                else _rejection_failure(error)
            )
            if (
                round_number >= retry_rounds
                or delivery.content_released
                or not worth_another_round(failure)
                or isinstance(error, ApplicationError)
            ):
                raise
            delay = ROUND_BACKOFF_SECONDS[
                min(round_number, len(ROUND_BACKOFF_SECONDS) - 1)
            ]
            round_number += 1
            trace_fallback_round(
                request_id=request_id,
                generation_id=generation_id,
                wire_api=wire_api,
                round_number=round_number + 1,
                round_count=retry_rounds + 1,
                delay_seconds=delay,
                failure=failure,
            )
            await sleep(delay)


async def _stream_round(
    candidates: tuple[ProviderModelCandidate, ...],
    open_candidate: CandidateStreamOpener,
    *,
    delivery: StreamDeliveryState,
    request_id: str,
    wire_api: WireApi,
    generation_id: int | None,
    cooldown_seconds: float,
    stall_timeout: float,
    thinking_timeout: float,
    health: CandidateHealth,
    first_round: bool,
) -> AsyncGenerator[StreamOutput]:
    """Try each candidate once, healthiest first; raise the last failure."""
    continuation: ContinuationSeed | None = None
    ordered = health.order(candidates)
    loop = asyncio.get_running_loop()
    for position, (index, candidate) in enumerate(ordered):
        # Free endpoints often stall before answering at all; only a candidate
        # with a successor is worth abandoning.
        deadline = (
            loop.time() + stall_timeout
            if stall_timeout > 0 and position + 1 < len(ordered)
            else None
        )
        if position or not first_round:
            # A replacement can fail before its provider opens an attempt.
            delivery.begin_attempt()
        target = candidate.target
        record_request_route(target.provider_id, target.provider_model)
        provider_stream: AsyncIterator[StreamOutput] | None = None
        candidate_committed = False
        # Until a candidate starts its answer (text or a tool call), it may be
        # replaced once it has thought for ``thinking_timeout`` seconds.
        thinking_deadline = (
            loop.time() + thinking_timeout
            if thinking_timeout > 0
            and wire_api == "messages"
            and position + 1 < len(ordered)
            else None
        )
        candidate_failure: ExecutionFailure | None = None
        # A candidate may reject a request it cannot represent (for example a
        # history another provider wrote). That is local to this candidate, so
        # the next one still gets its turn; the original error is kept for the
        # client when no candidate remains.
        rejection: ApplicationError | None = None
        try:
            has_next = position + 1 < len(ordered)
            try:
                provider_stream = await _before(
                    deadline,
                    with_next_model(
                        has_next, open_candidate(index, candidate, continuation)
                    ),
                )
            except _Stalled:
                candidate_failure = _stalled_failure(stall_timeout)
            except ExecutionFailure as failure:
                candidate_failure = failure
            except ApplicationError as error:
                rejection = error
                candidate_failure = _rejection_failure(error)

            if provider_stream is None and candidate_failure is None:
                raise TypeError("provider stream method must return an async iterator")
            while provider_stream is not None:
                try:
                    chunk = await _before(
                        None if candidate_committed else deadline,
                        # Once output reached the client, the provider may
                        # retry normally: a handover would cost more, unless
                        # the reply was slow before it broke.
                        with_next_model(
                            has_next,
                            anext(provider_stream),
                            reply_started=candidate_committed,
                        ),
                    )
                except _Stalled:
                    candidate_failure = _stalled_failure(stall_timeout)
                    break
                except StopAsyncIteration:
                    break
                except ExecutionFailure as failure:
                    candidate_failure = failure
                    break
                except ApplicationError as error:
                    if candidate_committed:
                        raise
                    rejection = error
                    candidate_failure = _rejection_failure(error)
                    break
                if not any(chunk.frames) and not chunk.completed_calls:
                    await asyncio.sleep(0)
                    continue
                if thinking_deadline is not None:
                    if _starts_answer(chunk):
                        thinking_deadline = None
                    elif loop.time() >= thinking_deadline:
                        if _can_take_over(delivery):
                            candidate_failure = _overthinking_failure(thinking_timeout)
                            break
                        # Nothing could continue this reply: let it finish.
                        thinking_deadline = None
                if not candidate_committed:
                    candidate_committed = True
                    if position > 0 or index > 0:
                        trace_fallback_selected(
                            request_id=request_id,
                            generation_id=generation_id,
                            wire_api=wire_api,
                            selected=target,
                            candidate_index=position + 1,
                            candidate_count=len(candidates),
                        )
                yield chunk
        finally:
            if provider_stream is not None:
                active_error = sys.exception()
                preserved_error = active_error or candidate_failure
                await close_stream_input(
                    provider_stream,
                    owner="model_fallback",
                    source="application",
                    preserved_error=preserved_error,
                )

        if candidate_failure is None:
            health.record_success(candidate)
            return
        health.record_failure(candidate, candidate_failure, cooldown_seconds)
        step = next_step(
            CandidateFailure(
                context=candidate_failure.stream_context,
                retryable=candidate_failure.retryable,
                produced_output=candidate_committed,
            ),
            content_released=delivery.content_released,
            # Reading the prefix snapshots the delivered stream; only a
            # failure with stream evidence needs it.
            prefix=(
                delivery.prefix
                if candidate_failure.stream_context is not None
                else None
            ),
            seed=continuation,
            has_next=position + 1 < len(ordered),
        )
        match step:
            case Fail():
                if rejection is not None:
                    raise rejection
                raise candidate_failure
            case Handoff():
                delivery.begin_continuation(handoff=True)
                return
            case Fallback(seed=seed, action=action, reason=reason):
                continuation = seed
                if continuation is not None:
                    delivery.begin_continuation()
                trace_fallback_started(
                    request_id=request_id,
                    generation_id=generation_id,
                    wire_api=wire_api,
                    failed=target,
                    selected=ordered[position + 1][1].target,
                    failure=candidate_failure,
                    candidate_index=position + 2,
                    candidate_count=len(candidates),
                    recovery_action=action.value,
                    recovery_reason=reason,
                )


_ANSWER_BLOCKS = frozenset({"text", "tool_use", "server_tool_use"})


def _starts_answer(chunk: StreamOutput) -> bool:
    """Whether a Messages stream chunk opens a text or tool-call block."""
    if chunk.completed_calls:
        return True
    for frame in chunk.frames:
        if "content_block_start" not in frame:
            continue
        for line in frame.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                data = load_json_value(line[5:])
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            block = data.get("content_block")
            if isinstance(block, dict) and block.get("type") in _ANSWER_BLOCKS:
                return True
    return False


def _can_take_over(delivery: StreamDeliveryState) -> bool:
    """Whether the next model could continue (or restart) this reply now."""
    assessment = assess_recovery(
        content_released=delivery.content_released,
        prefix=delivery.prefix,
        source=SourceRecoverySnapshot(),
        retryable=True,
    )
    return assessment.action in {RecoveryAction.CONTINUE, RecoveryAction.RESTART}


def _overthinking_failure(seconds: float) -> ExecutionFailure:
    """Thinking too long is transient: the next model continues the reply."""
    return ExecutionFailure(
        kind=FailureKind.TIMEOUT,
        status_code=504,
        message=f"The model was still thinking after {seconds:.0f} seconds.",
        retryable=True,
        stream_context=StreamFailureContext(SourceRecoverySnapshot()),
    )


def _rejection_failure(error: ApplicationError) -> ExecutionFailure:
    """Describe a candidate's request rejection as a non-retryable failure."""
    return ExecutionFailure(
        kind=error.kind,
        status_code=error.status_code,
        message=error.message,
        retryable=False,
    )


class _Stalled(Exception):
    """A candidate produced no output before its deadline."""


async def _before[T](deadline: float | None, awaitable: Awaitable[T]) -> T:
    if deadline is None:
        return await awaitable
    scope = asyncio.timeout_at(deadline)
    try:
        async with scope:
            return await awaitable
    except TimeoutError:
        if scope.expired():
            raise _Stalled from None
        raise


def _stalled_failure(seconds: float) -> ExecutionFailure:
    """A stall is transient: the model cools down and the next one takes over."""
    return ExecutionFailure(
        kind=FailureKind.TIMEOUT,
        status_code=504,
        message=f"The model sent nothing within {seconds:.0f} seconds.",
        retryable=True,
    )
