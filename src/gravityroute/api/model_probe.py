"""Send one tiny request to each candidate model to see whether it answers.

Each probe goes through the same executor real requests use, with the
model's fallbacks, retry rounds and stall timeout turned off, so a success
means that exact model answered. Probes run a few at a time and stop early on
the first output, so a probe costs one short request per model.
"""

import asyncio
import re
import uuid
from collections.abc import Iterable
from dataclasses import replace

from loguru import logger

from gravityroute.application.errors import ApplicationError
from gravityroute.application.execution import ProviderExecutor
from gravityroute.application.model_recommendation import Health
from gravityroute.application.ports import RequestRuntimeLease
from gravityroute.application.routing import ModelRouter, supports_native_messages
from gravityroute.core.anthropic import MessagesRequest, get_token_count
from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.fallback_scope import with_next_model
from gravityroute.core.stream_delivery import StreamDeliveryState, bind_stream_delivery

from .dependencies import resolve_provider

PROBE_TIMEOUT_SECONDS = 20.0
# Answering later than this counts as slow: it moves behind quick models.
FAST_ANSWER_SECONDS = 8.0
# A refused model gets one more try after this pause: testing several models at
# once can itself trip a free tier's per-second limit.
RETRY_PAUSE_SECONDS = 4.0
_RATE_LIMITED = FailureKind.RATE_LIMIT.value.replace("_", " ")
_BUSY_KINDS = frozenset(
    {
        FailureKind.RATE_LIMIT,
        FailureKind.OVERLOADED,
        FailureKind.TIMEOUT,
        FailureKind.UNAVAILABLE,
    }
)

# Some providers report an empty balance as a rate limit (Z.ai code 1113), so
# the wording decides: waiting never fixes these.
_NEEDS_PAYMENT = re.compile(
    r"insufficient[ _](balance|credit|quota|funds)|no resource package|"
    r"add credit|payment required",
    re.IGNORECASE,
)


def _probe_request(ref: str) -> MessagesRequest:
    return MessagesRequest.model_validate(
        {
            "model": ref,
            "max_tokens": 8,
            "messages": [{"role": "user", "content": "Reply with OK."}],
        }
    )


async def _probe_one(
    ref: str, lease: RequestRuntimeLease, router: ModelRouter
) -> tuple[Health, str]:
    if supports_native_messages(ref.partition("/")[0]):
        return Health.OK, "not tested (native Anthropic route)"
    executor = ProviderExecutor(
        lambda provider_id, key: resolve_provider(provider_id, key, lease=lease),
        token_counter=get_token_count,
        generation_id=lease.generation_id,
        model_info_lookup=lease.model_info,
    )
    routed = router.resolve_messages_request(_probe_request(ref))
    # Test this model alone: no fallbacks, retry rounds or stall hand-over.
    routed = replace(
        routed,
        resolved=replace(
            routed.resolved,
            fallbacks=(),
            retry_rounds=0,
            stall_timeout_seconds=0,
            thinking_timeout_seconds=0,
        ),
    )
    started = asyncio.get_running_loop().time()
    try:
        with bind_stream_delivery(StreamDeliveryState()):
            async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                stream = executor.stream_messages(
                    routed, raw_log_payload=dict, request_id=f"probe_{uuid.uuid4().hex}"
                )
                answered = False
                try:
                    # Report a refusal at once instead of retrying it with
                    # backoff, so its reason is read before time runs out.
                    chunks = aiter(stream)
                    while True:
                        try:
                            chunk = await with_next_model(True, anext(chunks))
                        except StopAsyncIteration:
                            break
                        if any(chunk.frames):
                            answered = True
                            break
                finally:
                    close = getattr(stream, "aclose", None)
                    if close is not None:
                        await close()
        if answered:
            seconds = asyncio.get_running_loop().time() - started
            if seconds > FAST_ANSWER_SECONDS:
                return Health.BUSY, f"slow: answered in {seconds:.0f}s"
            return Health.OK, f"answered in {seconds:.1f}s"
        return Health.BROKEN, "returned nothing"
    except TimeoutError:
        return Health.REFUSED, f"no answer within {PROBE_TIMEOUT_SECONDS:.0f}s"
    except ExecutionFailure as failure:
        if failure.status_code == 402 or _NEEDS_PAYMENT.search(failure.message):
            return Health.BROKEN, "needs payment"
        state = (
            Health.REFUSED
            if failure.retryable or failure.kind in _BUSY_KINDS
            else Health.BROKEN
        )
        return state, failure.kind.value.replace("_", " ")
    except ApplicationError as error:
        return Health.BROKEN, error.message
    except Exception as exc:  # A probe must never break the recommendation.
        logger.warning("Model probe failed: ref={} error={}", ref, type(exc).__name__)
        return Health.BROKEN, type(exc).__name__


async def probe_models(
    refs: Iterable[str], lease: RequestRuntimeLease
) -> dict[str, tuple[Health, str]]:
    """Probe each model once; providers in parallel, each at its own pace.

    A provider admits only PROVIDER_MAX_CONCURRENCY requests at once, so more
    probes than that would wait in its queue and time out without the model
    ever being asked. The timeout starts when a probe actually begins.
    """
    router = ModelRouter(lease.settings)
    per_provider = max(1, lease.settings.provider_max_concurrency)
    gates: dict[str, asyncio.Semaphore] = {}

    async def run(ref: str) -> tuple[str, tuple[Health, str]]:
        gate = gates.setdefault(ref.partition("/")[0], asyncio.Semaphore(per_provider))
        async with gate:
            result = await _probe_one(ref, lease, router)
            if result == (Health.REFUSED, _RATE_LIMITED):
                await asyncio.sleep(RETRY_PAUSE_SECONDS)
                result = await _probe_one(ref, lease, router)
            return ref, result

    unique = list(dict.fromkeys(refs))
    return dict(await asyncio.gather(*(run(ref) for ref in unique)))
