"""Tests that API and SSE logging avoid raw sensitive payloads by default."""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from gravityroute.api import request_errors
from gravityroute.api.handlers import MessagesHandler, TokenCountHandler
from gravityroute.config.settings import Settings
from gravityroute.core.anthropic import AnthropicStreamLedger
from gravityroute.core.anthropic.models import Message, MessagesRequest
from tests.mock_calls import positional_arguments
from tests.web_tools_support import StubWebToolsClient


@pytest.mark.asyncio
async def test_create_message_skips_full_payload_debug_log_by_default(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = Settings()
    assert settings.log_raw_api_payloads is False
    mock_provider = MagicMock()

    async def fake_stream(*_a, **_kw):
        yield "event: ping\ndata: {}\n\n"

    mock_provider.stream_messages = fake_stream

    def resolve_provider(_: str, _api_key_number: int):
        return mock_provider

    service = MessagesHandler(
        settings,
        provider_resolver=AsyncMock(side_effect=resolve_provider),
        web_tools=StubWebToolsClient(),
    )

    request = MessagesRequest(
        model="claude-3-haiku-20240307",
        max_tokens=10,
        messages=[Message(role="user", content="secret-user-text")],
    )

    with caplog.at_level(logging.DEBUG):
        await service.create(request)

    assert not any(
        record.message.startswith("FULL_PAYLOAD [") for record in caplog.records
    )


@pytest.mark.asyncio
async def test_create_message_logs_full_payload_when_opt_in(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = Settings(log_raw_api_payloads=True)
    mock_provider = MagicMock()

    async def fake_stream(*_a, **_kw):
        yield "event: ping\ndata: {}\n\n"

    mock_provider.stream_messages = fake_stream

    def resolve_provider(_: str, _api_key_number: int):
        return mock_provider

    service = MessagesHandler(
        settings,
        provider_resolver=AsyncMock(side_effect=resolve_provider),
        web_tools=StubWebToolsClient(),
    )
    request = MessagesRequest(
        model="claude-3-haiku-20240307",
        max_tokens=10,
        messages=[Message(role="user", content="visible")],
    )

    with caplog.at_level(logging.DEBUG):
        await service.create(request)

    payloads = [
        record.message
        for record in caplog.records
        if record.message.startswith("FULL_PAYLOAD [")
    ]
    assert len(payloads) == 1
    assert "visible" in payloads[0]


def test_stream_ledger_default_debug_has_no_serialized_json_content() -> None:
    with patch(
        "gravityroute.core.anthropic.streaming.emitter.logger.debug"
    ) as mock_debug:
        ledger = AnthropicStreamLedger("msg_x", "m", 1, log_raw_events=False)
        ledger.message_start()

    assert mock_debug.call_count == 0


def test_stream_ledger_raw_logging_includes_event_body_when_enabled() -> None:
    with patch(
        "gravityroute.core.anthropic.streaming.emitter.logger.debug"
    ) as mock_debug:
        ledger = AnthropicStreamLedger("msg_x", "m", 1, log_raw_events=True)
        ledger.message_start()

    assert mock_debug.call_count == 1
    message = str(mock_debug.call_args)
    assert "message_start" in message
    assert "role" in message


def _flatten_log_calls(mock_log: MagicMock) -> str:
    parts: list[str] = []
    for call in mock_log.call_args_list:
        parts.extend(str(arg) for arg in positional_arguments(call))
        parts.append(repr(call.kwargs))
    return " ".join(parts)


@pytest.mark.asyncio
async def test_create_message_unexpected_error_default_logs_exclude_exception_text() -> (
    None
):
    settings = Settings()
    assert settings.log_api_error_tracebacks is False
    secret = "upstream-secret-token-abc"

    mock_provider = MagicMock()

    def stream_boom(*_a, **_kw):
        raise RuntimeError(secret)

    mock_provider.stream_messages = stream_boom

    def resolve_provider(_: str, _api_key_number: int):
        return mock_provider

    service = MessagesHandler(
        settings,
        provider_resolver=AsyncMock(side_effect=resolve_provider),
        web_tools=StubWebToolsClient(),
    )
    request = MessagesRequest(
        model="claude-3-haiku-20240307",
        max_tokens=10,
        messages=[Message(role="user", content="hi")],
    )

    with patch.object(request_errors.logger, "error") as log_err:
        response = await service.create(request)

    blob = _flatten_log_calls(log_err)
    assert secret not in blob
    assert "RuntimeError" in blob
    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    assert response.headers["x-should-retry"] == "false"
    assert response.body


@pytest.mark.asyncio
async def test_create_message_unexpected_error_terminal_json_ignores_status_code() -> (
    None
):
    """Non-provider stream failures must not leak arbitrary HTTP status attributes."""

    class WeirdError(Exception):
        status_code = 418

    settings = Settings()
    mock_provider = MagicMock()

    def stream_boom(*_a, **_kw):
        raise WeirdError("no")

    mock_provider.stream_messages = stream_boom

    def resolve_provider(_: str, _api_key_number: int):
        return mock_provider

    service = MessagesHandler(
        settings,
        provider_resolver=AsyncMock(side_effect=resolve_provider),
        web_tools=StubWebToolsClient(),
    )
    request = MessagesRequest(
        model="claude-3-haiku-20240307",
        max_tokens=10,
        messages=[Message(role="user", content="hi")],
    )

    response = await service.create(request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    assert response.headers["x-should-retry"] == "false"
    payload = bytes(response.body).decode("utf-8")
    assert '"type":"api_error"' in payload
    assert '"message":"no"' in payload


def test_count_tokens_unexpected_error_default_logs_exclude_exception_text() -> None:
    settings = Settings()
    assert settings.log_api_error_tracebacks is False
    secret = "count-tokens-leak-xyz"

    def boom(*_a, **_kw):
        raise ValueError(secret)

    service = TokenCountHandler(
        settings,
        token_counter=boom,
    )
    from gravityroute.core.anthropic.models import TokenCountRequest

    req = TokenCountRequest(
        model="claude-3-haiku-20240307",
        messages=[Message(role="user", content="x")],
    )

    with (
        patch.object(request_errors.logger, "error") as log_err,
        pytest.raises(HTTPException),
    ):
        service.count(req)

    blob = _flatten_log_calls(log_err)
    assert secret not in blob
    assert "ValueError" in blob
