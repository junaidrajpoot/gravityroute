"""Whether the model being tried has another model behind it in its chain.

A provider normally retries a rate limit or overload with backoff. When the
fallback chain has a next model, that wait is wasted: the next model should
take over at once, and the busy one is tried again on a later request.

Once a reply has started, a short interruption is still cheapest to repair on
the same model. A reply that had already run for a long time before it broke
would only take as long again, so then the next model continues it.
"""

from collections.abc import Awaitable
from contextvars import ContextVar

_HAS_NEXT_MODEL: ContextVar[bool] = ContextVar("has_next_model", default=False)
_CAN_CONTINUE_ELSEWHERE: ContextVar[bool] = ContextVar(
    "can_continue_elsewhere", default=False
)
SLOW_REPLY_SECONDS = 45.0


def next_model_waiting() -> bool:
    """True while the model being tried has a successor in its chain."""
    return _HAS_NEXT_MODEL.get()


def next_model_should_continue(elapsed: float) -> bool:
    """True when a reply that broke after ``elapsed`` seconds should move on."""
    return elapsed >= SLOW_REPLY_SECONDS and _CAN_CONTINUE_ELSEWHERE.get()


async def with_next_model[T](
    has_next: bool, awaitable: Awaitable[T], *, reply_started: bool = False
) -> T:
    """Await ``awaitable`` with :func:`next_model_waiting` set to ``has_next``.

    An outer ``True`` stays in force: a caller testing a single model also wants
    its refusal at once. After ``reply_started`` the provider may retry normally,
    except for a reply that proved slow.
    """
    token = _HAS_NEXT_MODEL.set(
        (has_next and not reply_started) or _HAS_NEXT_MODEL.get()
    )
    elsewhere = _CAN_CONTINUE_ELSEWHERE.set(has_next)
    try:
        return await awaitable
    finally:
        _CAN_CONTINUE_ELSEWHERE.reset(elsewhere)
        _HAS_NEXT_MODEL.reset(token)
