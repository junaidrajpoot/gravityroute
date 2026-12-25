"""Remember candidates that just failed so long jobs stop waiting on them.

A long Claude Code job sends hundreds of requests. Without memory, every one of
them tries a rate-limited or broken primary first, waits through its retries and
only then falls back. Cooling a failed candidate down moves it to the back of
the order for a short time; it is never removed, so a chain with one model, or
one where everything is cooling, still runs in its configured order.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from threading import Lock

from gravityroute.core.failures import ExecutionFailure, FailureKind

from ..routing import ProviderModelCandidate

# Failures a few seconds or minutes are likely to fix. Generic upstream errors
# (a 404 for an unknown model, a malformed stream) count only when the provider
# layer marked them retryable.
TRANSIENT_KINDS = frozenset(
    {
        FailureKind.RATE_LIMIT,
        FailureKind.OVERLOADED,
        FailureKind.TIMEOUT,
        FailureKind.UNAVAILABLE,
    }
)
# Failures that need someone to change a key or plan: keep them out longer.
_ACCOUNT_KINDS = frozenset({FailureKind.AUTHENTICATION, FailureKind.PERMISSION})
_ACCOUNT_MULTIPLIER = 10
# A model that keeps failing stays out longer each time (1x, 2x, 4x...), up to
# this multiple: one that is down all session stops costing every request a
# stall, and a success brings it straight back.
_REPEAT_MULTIPLIER_CAP = 10


def is_transient(failure: ExecutionFailure) -> bool:
    """Whether trying this model again soon may work (cooldown decisions)."""
    return failure.retryable or failure.kind in TRANSIENT_KINDS


def worth_another_round(failure: ExecutionFailure) -> bool:
    """Whether to rerun the whole chain: only what the provider says is retryable.

    A rate limit with a long provider-declared cooldown arrives non-retryable,
    so the client gets it at once instead of after pointless waits.
    """
    return failure.retryable


@dataclass
class CandidateHealth:
    """Process-wide cooldowns keyed by provider model and API key number."""

    clock: Callable[[], float] = time.monotonic
    _until: dict[tuple[str, int], float] = field(default_factory=dict)
    _strikes: dict[tuple[str, int], int] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock)

    @staticmethod
    def _key(candidate: ProviderModelCandidate) -> tuple[str, int]:
        target = candidate.target
        return target.provider_model_ref, target.api_key_number

    def record_failure(
        self,
        candidate: ProviderModelCandidate,
        failure: ExecutionFailure,
        cooldown_seconds: float,
    ) -> None:
        if cooldown_seconds <= 0:
            return
        if failure.kind in _ACCOUNT_KINDS:
            seconds = cooldown_seconds * _ACCOUNT_MULTIPLIER
        elif is_transient(failure):
            seconds = cooldown_seconds
        else:
            # The request itself was the problem (too long, unsupported input):
            # the model is healthy for other requests.
            return
        key = self._key(candidate)
        with self._lock:
            strikes = self._strikes.get(key, 0)
            self._strikes[key] = strikes + 1
            if failure.kind not in _ACCOUNT_KINDS:
                seconds *= min(1 << strikes, _REPEAT_MULTIPLIER_CAP)
            self._until[key] = self.clock() + seconds

    def record_success(self, candidate: ProviderModelCandidate) -> None:
        with self._lock:
            self._until.pop(self._key(candidate), None)
            self._strikes.pop(self._key(candidate), None)

    def cooling(self, candidate: ProviderModelCandidate) -> bool:
        key = self._key(candidate)
        with self._lock:
            until = self._until.get(key)
            if until is None:
                return False
            if until <= self.clock():
                del self._until[key]
                return False
            return True

    def order(
        self, candidates: Sequence[ProviderModelCandidate]
    ) -> list[tuple[int, ProviderModelCandidate]]:
        """Return (configured index, candidate), healthy ones first, stable."""
        indexed = list(enumerate(candidates))
        cooling = [self.cooling(candidate) for candidate in candidates]
        return [item for item in indexed if not cooling[item[0]]] + [
            item for item in indexed if cooling[item[0]]
        ]

    def clear(self) -> None:
        with self._lock:
            self._until.clear()
            self._strikes.clear()


CANDIDATE_HEALTH = CandidateHealth()
