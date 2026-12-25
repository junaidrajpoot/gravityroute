"""A candidate that rejects the request hands the job to the next fallback.

Regression: a Gemini primary that could not represent a history another
provider wrote raised InvalidRequestError, which skipped every fallback.
"""

from collections.abc import AsyncIterator

import pytest

from gravityroute.application.errors import InvalidRequestError
from gravityroute.application.model_fallback import stream_model_candidates
from gravityroute.application.model_fallback.types import (
    CandidateStreamOpener,
)
from gravityroute.application.routing import (
    ProviderModelCandidate,
    ProviderModelTarget,
)
from gravityroute.core.stream_delivery import (
    StreamDeliveryState,
    bind_stream_delivery,
    current_stream_delivery,
)
from gravityroute.core.stream_output import StreamOutput
from gravityroute.core.stream_recovery import ContinuationSeed

CANDIDATES = (
    ProviderModelCandidate(ProviderModelTarget("gemini", "g", "gemini/g")),
    ProviderModelCandidate(ProviderModelTarget("open_router", "o", "open_router/o")),
)


async def _ok() -> AsyncIterator[StreamOutput]:
    yield StreamOutput(("from-openrouter",))


async def _rejects_on_first_read() -> AsyncIterator[StreamOutput]:
    raise InvalidRequestError("Gemini cannot represent this history")
    yield StreamOutput(())  # pragma: no cover


async def _collect(
    open_candidate: CandidateStreamOpener,
) -> list[tuple[object, ...]]:
    with bind_stream_delivery(StreamDeliveryState()):
        return [
            chunk.frames
            async for chunk in stream_model_candidates(
                CANDIDATES,
                open_candidate,
                get_delivery=current_stream_delivery,
                request_id="rejection",
                wire_api="messages",
            )
        ]


@pytest.mark.asyncio
async def test_rejection_while_opening_falls_back() -> None:
    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        if index == 0:
            raise InvalidRequestError("Gemini cannot represent this history")
        return _ok()

    assert await _collect(open_candidate) == [("from-openrouter",)]


@pytest.mark.asyncio
async def test_rejection_on_first_read_falls_back() -> None:
    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        return _rejects_on_first_read() if index == 0 else _ok()

    assert await _collect(open_candidate) == [("from-openrouter",)]


@pytest.mark.asyncio
async def test_last_candidate_rejection_reaches_the_client_unchanged() -> None:
    async def open_candidate(
        index: int,
        candidate: ProviderModelCandidate,
        continuation: ContinuationSeed | None,
    ) -> AsyncIterator[StreamOutput]:
        raise InvalidRequestError(f"rejected by {index}")

    with pytest.raises(InvalidRequestError, match="rejected by 1"):
        await _collect(open_candidate)
