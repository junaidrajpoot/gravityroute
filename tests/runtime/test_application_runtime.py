import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import override
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gravityroute.application.connected_accounts import (
    ConnectedAccountState,
    ConnectedAccountStatus,
)
from gravityroute.application.errors import ApplicationUnavailableError
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.application.ports import ProviderCall
from gravityroute.config.admin.credentials import CredentialSubmission
from gravityroute.config.admin.persistence import PreparedAdminUpdate
from gravityroute.config.api_keys import normalize_api_keys
from gravityroute.config.loader import ManagedConfigSnapshot, settings_from_env
from gravityroute.config.settings import Settings
from gravityroute.core.anthropic.models import MessagesRequest
from gravityroute.core.openai_responses import OpenAIResponsesRequest
from gravityroute.core.stream_output import StreamOutput
from gravityroute.providers.admission_registry import ProviderAdmissionRegistry
from gravityroute.providers.base import BaseProvider
from gravityroute.providers.credential_validation import (
    CredentialCheck,
    CredentialStatus,
)
from gravityroute.providers.runtime import ProviderRuntime
from gravityroute.runtime.application import ApplicationRuntime
from gravityroute.runtime.configuration import ConfigurationService
from gravityroute.runtime.provider_manager import ProviderRuntimeManager
from tests.providers.support import make_provider_config


class TrackingRuntime(ProviderRuntime):
    def __init__(
        self,
        settings: Settings,
        admission_registry: ProviderAdmissionRegistry,
        history_cache: object = None,
    ) -> None:
        super().__init__(settings, admission_registry)
        self.cleanup_calls = 0

    @override
    async def cleanup(self) -> None:
        self.cleanup_calls += 1
        await super().cleanup()


class AdminModelProvider(BaseProvider):
    def __init__(
        self,
        model_infos: frozenset[ProviderModelInfo] = frozenset(),
        *,
        error: Exception | None = None,
    ) -> None:
        super().__init__(
            make_provider_config(
                api_key="test",
                base_url="https://provider.invalid/v1",
            )
        )
        self._model_infos = model_infos
        self._error = error

    async def cleanup(self) -> None:
        return None

    async def list_model_infos(self) -> frozenset[ProviderModelInfo]:
        if self._error is not None:
            raise self._error
        return self._model_infos

    async def stream_messages(
        self, request: MessagesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        if False:
            yield StreamOutput(("",))

    async def stream_responses(
        self, request: OpenAIResponsesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]:
        if False:
            yield StreamOutput(("",))


class TrackingFactory:
    def __init__(self) -> None:
        self.runtimes: list[TrackingRuntime] = []
        self.fail = False
        self.events: list[str] = []

    def __call__(
        self,
        settings: Settings,
        admission_registry: ProviderAdmissionRegistry,
        history_cache: object = None,
    ) -> ProviderRuntime:
        self.events.append(f"construct:{settings.model}")
        if self.fail:
            raise RuntimeError("candidate failed")
        runtime = TrackingRuntime(settings, admission_registry)
        self.runtimes.append(runtime)
        return runtime


def _settings(model: str, *, port: int = 8082, **env: str) -> Settings:
    return settings_from_env({"MODEL": model, "PORT": port, **env})


def _prepared(
    settings: Settings,
    tmp_path: Path,
    *,
    pending_fields: tuple[str, ...] = (),
) -> PreparedAdminUpdate:
    return PreparedAdminUpdate(
        target_values={"MODEL": settings.model},
        settings=settings,
        errors=(),
        pending_fields=pending_fields,
        path=tmp_path / ".env",
        expected=ManagedConfigSnapshot(settings, {}, {}, {}, tmp_path / ".env"),
    )


def _applied_response(pending_fields: tuple[str, ...] = ()) -> dict[str, object]:
    return {
        "applied": True,
        "valid": True,
        "errors": [],
        "env_preview": "MODEL=updated\n",
        "path": ".env",
        "pending_fields": list(pending_fields),
    }


def _runtime_with_admin_provider(
    provider: BaseProvider,
) -> tuple[ApplicationRuntime, ProviderRuntimeManager]:
    settings = _settings("nvidia_nim/fallback", NVIDIA_NIM_API_KEY="test-key")
    manager = ProviderRuntimeManager(
        settings,
        runtime_factory=lambda snapshot, admission_registry, history_cache=None: (
            ProviderRuntime(
                snapshot,
                admission_registry,
                None,
                {("nvidia_nim", 1): provider},
            )
        ),
    )
    return ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    ), manager


@pytest.mark.asyncio
async def test_provider_check_caches_and_returns_sorted_models() -> None:
    provider = AdminModelProvider(
        frozenset(
            {
                ProviderModelInfo("vendor/model-b"),
                ProviderModelInfo("vendor/model-a"),
            }
        )
    )
    runtime, manager = _runtime_with_admin_provider(provider)

    result = await runtime.test_provider("nvidia_nim")

    assert result == {
        "provider_id": "nvidia_nim",
        "ok": True,
        "models": ["vendor/model-a", "vendor/model-b"],
    }
    assert manager.cached_model_ids()["nvidia_nim"] == frozenset(
        {"vendor/model-a", "vendor/model-b"}
    )
    await manager.close()


@pytest.mark.asyncio
async def test_provider_check_returns_stable_failure_for_application_error() -> None:
    provider = AdminModelProvider(
        error=ApplicationUnavailableError(
            "NVIDIA_NIM_API_KEY is not set. Add it in the Admin UI."
        )
    )
    runtime, manager = _runtime_with_admin_provider(provider)

    result = await runtime.test_provider("nvidia_nim")

    assert result == {
        "provider_id": "nvidia_nim",
        "ok": False,
        "message": "The provider is unavailable. Check its configuration and access.",
    }
    assert "error_type" not in result
    await manager.close()


@pytest.mark.asyncio
async def test_provider_check_never_returns_unrecognized_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "CREDENTIAL[unrecognized-format-987654321]"
    provider = AdminModelProvider(
        error=RuntimeError(f"Provider rejected credential {secret}")
    )
    runtime, manager = _runtime_with_admin_provider(provider)

    with caplog.at_level(logging.WARNING):
        result = await runtime.test_provider("nvidia_nim")

    assert result == {
        "provider_id": "nvidia_nim",
        "ok": False,
        "message": "Could not load models. Check the provider's settings and retry.",
    }
    log_text = " | ".join(record.getMessage() for record in caplog.records)
    assert "provider=nvidia_nim" in log_text
    assert isinstance(result["message"], str)
    assert result["message"] in log_text
    assert secret not in log_text
    assert "error_type" not in result
    await manager.close()


@pytest.mark.asyncio
async def test_provider_apply_constructs_before_commit_then_publishes(
    tmp_path: Path,
) -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/old"),
        runtime_factory=factory,
    )
    runtime = ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    )
    prepared = _prepared(_settings("nvidia_nim/new"), tmp_path)
    factory.events.clear()

    def commit(_prepared_update: PreparedAdminUpdate) -> dict[str, object]:
        factory.events.append("commit")
        assert manager.current_generation_id == 1
        return _applied_response()

    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch.object(
            runtime._configuration,
            "commit",
            side_effect=commit,
        ),
    ):
        result = await runtime.apply_admin_config({"MODEL": "nvidia_nim/new"})

    assert factory.events == ["construct:nvidia_nim/new", "commit"]
    assert manager.current_generation_id == 2
    assert manager.current_settings().model == "nvidia_nim/new"
    assert result["restart"] == {
        "required": False,
        "automatic": False,
        "admin_url": None,
        "fields": [],
    }
    await manager.close()


@pytest.mark.asyncio
async def test_candidate_failure_never_commits_and_preserves_current(
    tmp_path: Path,
) -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/old"),
        runtime_factory=factory,
    )
    runtime = ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    )
    prepared = _prepared(_settings("nvidia_nim/new"), tmp_path)
    factory.fail = True

    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch.object(runtime._configuration, "commit") as commit,
        pytest.raises(RuntimeError, match="candidate failed"),
    ):
        await runtime.apply_admin_config({"MODEL": "nvidia_nim/new"})

    commit.assert_not_called()
    assert manager.current_generation_id == 1
    assert manager.current_settings().model == "nvidia_nim/old"
    await manager.close()


@pytest.mark.asyncio
async def test_persistence_failure_closes_candidate_and_preserves_current(
    tmp_path: Path,
) -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/old"),
        runtime_factory=factory,
    )
    runtime = ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    )
    prepared = _prepared(_settings("nvidia_nim/new"), tmp_path)

    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch.object(
            runtime._configuration,
            "commit",
            side_effect=OSError("disk full"),
        ),
        pytest.raises(OSError, match="disk full"),
    ):
        await runtime.apply_admin_config({"MODEL": "nvidia_nim/new"})

    assert manager.current_generation_id == 1
    assert factory.runtimes[0].cleanup_calls == 0
    assert factory.runtimes[1].cleanup_calls == 1
    await manager.close()


@pytest.mark.asyncio
async def test_restart_required_apply_commits_without_hot_publication(
    tmp_path: Path,
) -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/old"),
        runtime_factory=factory,
    )
    restart = MagicMock(return_value=None)
    runtime = ApplicationRuntime(
        manager,
        configuration=AsyncMock(spec=ConfigurationService),
        restart_callback=restart,
    )
    prepared = _prepared(
        _settings("nvidia_nim/old", port=9090),
        tmp_path,
        pending_fields=("PORT",),
    )
    with patch.object(
        runtime._configuration, "admin_values", AsyncMock(return_value={})
    ):
        instance_id = (await runtime.admin_status())["instance_id"]

    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch.object(
            runtime._configuration,
            "commit",
            return_value=_applied_response(("PORT",)),
        ) as commit,
    ):
        result = await runtime.apply_admin_config({"PORT": "9090"})

    commit.assert_called_once_with(prepared)
    assert manager.current_generation_id == 1
    assert len(factory.runtimes) == 1
    assert result["restart"] == {
        "required": True,
        "automatic": True,
        "admin_url": "http://127.0.0.1:9090/admin",
        "fields": ["PORT"],
        "instance_id": instance_id,
    }
    restart.assert_called_once_with()
    await manager.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("pending", [(), ("PORT",)])
@pytest.mark.parametrize("status", list(CredentialStatus))
async def test_credential_checks_gate_both_apply_paths(
    tmp_path: Path, pending: tuple[str, ...], status: CredentialStatus
) -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/old"), runtime_factory=factory
    )
    runtime = ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    )
    prepared = replace(
        _prepared(_settings("nvidia_nim/new"), tmp_path, pending_fields=pending),
        changed_keys=("GROQ_API_KEY",),
        credential_submissions=(
            CredentialSubmission("GROQ_API_KEY", normalize_api_keys("new")),
        ),
    )
    checks = (
        CredentialCheck("GROQ_API_KEY", status, "Safe result"),
        CredentialCheck("OPENROUTER_API_KEY", CredentialStatus.VERIFIED, "Accepted"),
    )
    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch(
            "gravityroute.runtime.application.check_credentials",
            AsyncMock(return_value=checks),
        ) as check,
        patch.object(
            runtime._configuration,
            "commit",
            return_value=_applied_response(pending),
        ) as commit,
    ):
        result = await runtime.apply_admin_config({"GROQ_API_KEY": "new"})
    check.assert_awaited_once_with(prepared.settings, prepared.credential_submissions)
    assert result["credential_checks"] == [
        {
            "key": check.key,
            "index": check.index,
            "status": check.status.value,
            "message": check.message,
        }
        for check in checks
    ]
    if status == CredentialStatus.REJECTED:
        commit.assert_not_called()
        assert result["applied"] is False
        assert manager.current_generation_id == 1
    else:
        commit.assert_called_once_with(prepared)
        assert result["applied"] is True
        assert manager.current_generation_id == (1 if pending else 2)
    await manager.close()


@pytest.mark.asyncio
async def test_cancelled_credential_check_never_commits(tmp_path: Path) -> None:
    manager = ProviderRuntimeManager(_settings("nvidia_nim/old"))
    runtime = ApplicationRuntime(
        manager, configuration=AsyncMock(spec=ConfigurationService)
    )
    prepared = replace(
        _prepared(_settings("nvidia_nim/new"), tmp_path), changed_keys=("GROQ_API_KEY",)
    )
    with (
        patch.object(
            runtime._configuration,
            "prepare",
            return_value=prepared,
        ),
        patch(
            "gravityroute.runtime.application.check_credentials",
            AsyncMock(side_effect=asyncio.CancelledError),
        ),
        patch.object(runtime._configuration, "commit") as commit,
        pytest.raises(asyncio.CancelledError),
    ):
        await runtime.apply_admin_config({"GROQ_API_KEY": "new"})
    commit.assert_not_called()
    assert manager.current_generation_id == 1
    await manager.close()


@pytest.mark.asyncio
async def test_close_retries_connected_account_without_reclosing_providers() -> None:
    factory = TrackingFactory()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/model"),
        runtime_factory=factory,
    )
    account = MagicMock()
    account.status.return_value = MagicMock(revision=0)
    account.close = AsyncMock(side_effect=[RuntimeError("auth cleanup failed"), None])
    runtime = ApplicationRuntime(
        manager,
        configuration=AsyncMock(spec=ConfigurationService),
        connected_accounts={"openai": account},
    )

    assert await runtime.close() is False
    assert manager._closed is True
    assert factory.runtimes[0].cleanup_calls == 1

    assert await runtime.close() is True
    assert account.close.await_count == 2
    assert factory.runtimes[0].cleanup_calls == 1
    assert runtime.is_closed is True


@pytest.mark.asyncio
async def test_connected_account_status_reports_cached_model_count() -> None:
    account = MagicMock()
    account.is_connected.return_value = True
    account.status.return_value = ConnectedAccountStatus(
        provider_id="openai",
        state=ConnectedAccountState.CONNECTED,
        connected=True,
        revision=1,
        email="person@example.com",
    )
    account.close = AsyncMock()
    manager = ProviderRuntimeManager(
        _settings("nvidia_nim/model"),
        connected_provider_ids=lambda: ("openai",),
    )
    manager.cache_model_infos(
        "openai",
        {
            ProviderModelInfo(model_id="gpt-one"),
            ProviderModelInfo(model_id="gpt-two"),
        },
    )
    runtime = ApplicationRuntime(
        manager,
        configuration=AsyncMock(spec=ConfigurationService),
        connected_accounts={"openai": account},
    )

    status = await runtime.connected_account_status("openai")

    assert status.email == "person@example.com"
    assert status.model_count == 2
    assert status.as_dict()["model_count"] == 2
    assert await runtime.close() is True
