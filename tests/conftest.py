import contextlib
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from loguru import logger

from gravityroute.config import env_migrations, paths
from gravityroute.config.loader import clear_settings_cache
from gravityroute.core.json_types import JsonObject
from gravityroute.core.stream_delivery import (
    StreamDeliveryState,
    bind_stream_delivery,
)
from gravityroute.core.trace import TRACE_PAYLOAD_BINDING
from gravityroute.harnesses import (
    claude_desktop_integration,
    claude_integration,
    claude_onboarding,
    jetbrains_acp_integration,
)
from gravityroute.providers.base import ProviderConfig
from tests.providers.support import (
    immediate_admission,
    make_provider_config,
)

if TYPE_CHECKING:
    from loguru import Message

# Set deterministic process overrides before any test resolves Settings.
os.environ.setdefault("NVIDIA_NIM_API_KEY", "test_key")
os.environ.setdefault("MODEL", "nvidia_nim/test-model")
# Tests keep proxy authentication disabled unless a case enables it explicitly.
os.environ["ANTHROPIC_AUTH_TOKEN"] = ""


@pytest.fixture
def traces() -> Iterator[list[JsonObject]]:
    payloads: list[JsonObject] = []

    def sink(message: Message) -> None:
        payload: object = message.record["extra"].get(TRACE_PAYLOAD_BINDING)
        if isinstance(payload, dict):
            payloads.append(payload)

    handle = logger.add(sink, level="DEBUG")
    try:
        yield payloads
    finally:
        logger.remove(handle)


@pytest.fixture(autouse=True)
def _response_delivery_context(request: pytest.FixtureRequest):
    """Direct provider tests run inside an unreleased private response context."""
    if "api" in request.node.path.relative_to(Path(__file__).parent).parts:
        yield
        return
    with bind_stream_delivery(StreamDeliveryState()):
        yield


@pytest.fixture(autouse=True)
def _isolate_managed_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Keep every test away from real home, checkout, and running-server config."""

    config_dir = tmp_path / ".gravityroute"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setattr(
        jetbrains_acp_integration,
        "config_path",
        lambda: tmp_path / ".jetbrains/acp.json",
    )
    monkeypatch.setattr(
        jetbrains_acp_integration,
        "registry_path",
        lambda: tmp_path / "jetbrains/installed.json",
    )
    monkeypatch.setattr(
        jetbrains_acp_integration, "system_root", lambda: tmp_path / "jetbrains/systems"
    )
    monkeypatch.setattr(
        claude_desktop_integration, "config_root", lambda: tmp_path / "Claude-3p"
    )
    monkeypatch.setattr(claude_desktop_integration, "check_unmanaged", lambda: None)
    monkeypatch.setattr(
        claude_desktop_integration,
        "legacy_windows_root",
        lambda: tmp_path / "LegacyClaude-3p",
    )
    monkeypatch.setattr(paths, "config_dir_path", lambda: config_dir)
    monkeypatch.setattr(env_migrations, "legacy_env_paths", lambda: ())
    monkeypatch.setattr(env_migrations, "verified_checkout_env_path", lambda: None)
    monkeypatch.setattr(
        claude_integration, "settings_path", lambda: tmp_path / "vscode/settings.json"
    )
    monkeypatch.setattr(
        claude_onboarding, "state_path", lambda: tmp_path / ".claude.json"
    )
    clear_settings_cache()
    yield
    clear_settings_cache()


@pytest.fixture
def provider_config():

    return make_provider_config(
        api_key="test_key",
        base_url="https://test.api.nvidia.com/v1",
        http_read_timeout=300.0,
        http_write_timeout=10.0,
        http_connect_timeout=10.0,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )


@pytest.fixture
def nim_provider(provider_config: ProviderConfig):
    from gravityroute.providers.nvidia_nim import NvidiaNimProvider

    return NvidiaNimProvider(
        provider_config,
        admission=immediate_admission(),
    )


@pytest.fixture
def open_router_provider(provider_config: ProviderConfig):
    from gravityroute.providers.open_router import OpenRouterProvider

    return OpenRouterProvider(provider_config, admission=immediate_admission())


@pytest.fixture
def lmstudio_provider(provider_config: ProviderConfig):
    from gravityroute.providers.lmstudio import LMStudioProvider

    lmstudio_config = make_provider_config(
        api_key="lm-studio",
        base_url="http://localhost:1234/v1",
        http_read_timeout=provider_config.http_read_timeout,
        http_write_timeout=provider_config.http_write_timeout,
        http_connect_timeout=provider_config.http_connect_timeout,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )
    return LMStudioProvider(lmstudio_config, admission=immediate_admission())


@pytest.fixture
def llamacpp_provider(provider_config: object):
    from gravityroute.providers.openai_chat import create_openai_chat_provider

    llamacpp_config = make_provider_config(
        api_key="llamacpp",
        base_url="http://localhost:8080/v1",
        http_read_timeout=300.0,
        http_write_timeout=10.0,
        http_connect_timeout=10.0,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )
    return create_openai_chat_provider(
        "llamacpp",
        llamacpp_config,
        immediate_admission(),
    )


@pytest.fixture(autouse=True)
def _propagate_loguru_to_caplog(caplog: pytest.LogCaptureFixture):
    """Capture Loguru directly without re-entering the stdlib interceptor."""
    from loguru import logger as loguru_logger

    handler_id = loguru_logger.add(
        caplog.handler,
        format="{message}",
        filter=lambda record: record["level"].no >= caplog.handler.level,
    )
    yield
    with contextlib.suppress(ValueError):
        loguru_logger.remove(
            handler_id
        )  # Handler already removed (e.g. by test_logging_config)


@pytest.fixture(autouse=True)
def _fresh_candidate_health():
    """Model cooldowns are process-wide; no test may see another's failures."""
    from gravityroute.application.model_fallback.health import CANDIDATE_HEALTH

    CANDIDATE_HEALTH.clear()
    yield
    CANDIDATE_HEALTH.clear()


@pytest.fixture(autouse=True)
def _instant_fallback_rounds(monkeypatch: pytest.MonkeyPatch):
    """Whole-chain retry rounds keep their count but not their wall-clock wait."""
    from gravityroute.application.model_fallback import runner

    monkeypatch.setattr(runner, "ROUND_BACKOFF_SECONDS", (0.0,))


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """No test may open a real browser window; tests can inspect the calls."""
    import webbrowser

    opened: list[str] = []

    def fake_open(url: str, *_args: object, **_kwargs: object) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(webbrowser, "open", fake_open)
    return opened
