"""Auto-set's test request tells busy, unpaid and working models apart."""

from collections.abc import AsyncIterator
from typing import override
from unittest.mock import patch

import pytest

from gravityroute.api import model_probe
from gravityroute.api.model_probe import probe_models
from gravityroute.application.ports import ProviderCall
from gravityroute.config.loader import settings_from_env
from gravityroute.core.anthropic import MessagesRequest
from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.fallback_scope import next_model_waiting
from gravityroute.core.stream_output import StreamOutput
from tests.api.model_fallback_support import ControlledFallbackProvider
from tests.api.support import create_test_app, provider_manager_for_app

REF = "groq/some-model"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "kind", "message", "expected"),
    [
        (
            429,
            FailureKind.RATE_LIMIT,
            "Insufficient balance or no resource package. Please recharge.",
            ("broken", "needs payment"),
        ),
        (
            402,
            FailureKind.PERMISSION,
            "Add credit to start",
            ("broken", "needs payment"),
        ),
        (429, FailureKind.RATE_LIMIT, "Too many requests", ("refused", "rate limit")),
        (
            429,
            FailureKind.RATE_LIMIT,
            "You exceeded your current quota",
            ("refused", "rate limit"),
        ),
    ],
)
async def test_probe_reads_payment_and_busy_failures(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    kind: FailureKind,
    message: str,
    expected: tuple[str, str],
) -> None:
    monkeypatch.setattr(model_probe, "RETRY_PAUSE_SECONDS", 0)
    failing = ControlledFallbackProvider(
        failure=ExecutionFailure(kind, status, message, retryable=status == 429)
    )
    app = create_test_app(settings_from_env({"GROQ_API_KEY": "key", "MODEL": REF}))
    lease = await provider_manager_for_app(app).acquire()
    try:
        with patch(
            "gravityroute.api.model_probe.resolve_provider", return_value=failing
        ):
            results = await probe_models([REF], lease)
    finally:
        await lease.release()
    assert results[REF] == expected
    # Only a plain rate limit is worth asking again; an unpaid model is not.
    assert len(failing.stream_models) == (2 if expected[1] == "rate limit" else 1)


@pytest.mark.asyncio
async def test_probe_does_not_wait_out_a_providers_own_retries() -> None:
    """Provider retries used up the 20s test, hiding "Insufficient balance"."""
    seen: list[bool] = []

    class Watching(ControlledFallbackProvider):
        @override
        async def stream_messages(
            self, request: MessagesRequest, call: ProviderCall
        ) -> AsyncIterator[StreamOutput]:
            seen.append(next_model_waiting())
            async for chunk in super().stream_messages(request, call):
                yield chunk

    app = create_test_app(settings_from_env({"GROQ_API_KEY": "key", "MODEL": REF}))
    lease = await provider_manager_for_app(app).acquire()
    try:
        with patch(
            "gravityroute.api.model_probe.resolve_provider",
            return_value=Watching(text="OK"),
        ):
            results = await probe_models([REF], lease)
    finally:
        await lease.release()
    assert results[REF][0] == "ok"
    assert seen == [True]
