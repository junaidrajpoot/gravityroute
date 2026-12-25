import asyncio
import json
import subprocess
import threading
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from gravityroute.api.app import create_app
from gravityroute.api.ports import ApiServices
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.application.readiness import InitializationWait
from gravityroute.config.loader import ManagedConfigStore, settings_from_env
from gravityroute.config.paths import claude_desktop_disconnect_path
from gravityroute.core.gateway_model_ids import desktop_model_id
from gravityroute.harnesses import (
    claude_desktop_integration as desktop,
)
from gravityroute.harnesses import (
    claude_integration,
    claude_onboarding,
)
from gravityroute.harnesses import (
    jetbrains_acp_integration as jb,
)
from gravityroute.providers.base import BaseProvider
from gravityroute.providers.runtime.runtime import ProviderRuntime
from gravityroute.runtime.application import ApplicationRuntime
from gravityroute.runtime.configuration import ConfigurationService
from gravityroute.runtime.provider_manager import ProviderRuntimeManager
from tests.assertions import require_present
from tests.harnesses.test_integration_refresh import OLD_CLAUDE, TOKEN
from tests.harnesses.test_jetbrains_acp_integration import install, write
from tests.web_tools_support import StubWebToolsClient
from tests.wire_payload import (
    decode_object,
    object_payload,
    string_payload,
)


@pytest.fixture
def runtime():
    settings = settings_from_env(
        {
            "PORT": 8000,
            "ANTHROPIC_AUTH_TOKEN": TOKEN,
            "MODEL": "nvidia_nim/one",
            "NVIDIA_NIM_API_KEY": "test",
        }
    )
    provider = MagicMock(spec=BaseProvider)
    provider.list_model_infos = AsyncMock(
        return_value=frozenset({ProviderModelInfo("one")})
    )

    async def construct(
        _id, _settings, _admission_registry, _api_key_number, _history_cache=None
    ):
        if _id in {"lmstudio", "llamacpp", "ollama"}:
            raise ConnectionError("Local fixture is offline")
        return provider

    manager = ProviderRuntimeManager(
        settings,
        runtime_factory=lambda snapshot, admission_registry, history_cache=None: (
            ProviderRuntime(
                snapshot, admission_registry, provider_constructor=construct
            )
        ),
    )
    return ApplicationRuntime(
        manager,
        configuration=ConfigurationService(ManagedConfigStore()),
    )


def old_connections():
    claude = claude_integration.settings_path()
    claude.parent.mkdir(parents=True)
    claude.write_text(json.dumps(OLD_CLAUDE))
    return claude


@pytest.mark.asyncio
async def test_jetbrains_startup_refresh_and_failed_discovery_allow_disconnect(
    runtime: ApplicationRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(jb.registry_path(), jb.system_root())

    def run_probe(
        args: Sequence[str], **options: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, "v24.19.0", "")

    monkeypatch.setattr(jb.subprocess, "run", run_probe)
    write(
        jb.config_path(),
        {
            "agent_servers": {
                "Claude Code (GravityRoute)": {
                    "command": "old-node",
                    "env": {"GR_JETBRAINS_ACP": "1", "ANTHROPIC_AUTH_TOKEN": "old"},
                }
            }
        },
    )
    try:
        await runtime.start()
        await asyncio.wait_for(
            require_present(runtime.integrations._jetbrains_update.task), 5
        )
        status = await runtime.integrations.jetbrains_acp_status()
        assert status["connected"] is True
        assert object_payload(status["update"])["changed"] is True
        entry = object_payload(
            decode_object(jb.config_path().read_text())["agent_servers"]
        )["Claude Code (GravityRoute)"]
        assert (
            object_payload(object_payload(entry)["env"])["ANTHROPIC_AUTH_TOKEN"]
            == TOKEN
        )
        assert (
            object_payload(object_payload(entry)["env"])["ANTHROPIC_BASE_URL"]
            == "http://127.0.0.1:8000"
        )
        jb.registry_path().unlink()
        await runtime.integrations.refresh_jetbrains_acp()
        await asyncio.wait_for(
            require_present(runtime.integrations._jetbrains_update.task), 5
        )
        status = await runtime.integrations.jetbrains_acp_status()
        assert object_payload(status["update"])["state"] == "failed"
        assert status["connected"] is True
        assert (await runtime.integrations.disconnect_jetbrains_acp())[
            "connected"
        ] is False
    finally:
        await runtime.close()


async def finish(runtime: ApplicationRuntime):
    await asyncio.wait_for(require_present(runtime.integrations._claude_update.task), 5)


@pytest.mark.asyncio
async def test_startup_refreshes_old_connections_and_status_is_read_only(
    runtime: ApplicationRuntime,
) -> None:
    claude = old_connections()
    try:
        await runtime.start()
        await finish(runtime)
        status = await runtime.integrations.claude_vscode_status()
        assert status["connected"] is True
        assert status["update"] == {
            "state": "ready",
            "changed": True,
            "message": None,
        }
        before = claude.stat().st_mtime_ns
        await runtime.integrations.claude_vscode_status()
        assert claude.stat().st_mtime_ns == before
        assert not claude_onboarding.state_path().exists()
        await runtime.integrations.disconnect_claude_vscode()
        assert (
            object_payload(
                (await runtime.integrations.claude_vscode_status())["update"]
            )["changed"]
            is False
        )
        await runtime.integrations.refresh_claude_vscode()
        await require_present(runtime.integrations._claude_update.task)
        assert (await runtime.integrations.claude_vscode_status())["connected"] is False
    finally:
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ['{"hasCompletedOnboarding":false}', "{invalid"])
async def test_startup_preserves_global_onboarding(
    runtime: ApplicationRuntime, source: str
) -> None:
    old_connections()
    state = claude_onboarding.state_path()
    state.write_text(source)
    try:
        await runtime.start()
        await finish(runtime)
        assert (await runtime.integrations.claude_vscode_status())["connected"] is True
        assert state.read_text() == source
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_update_failure_is_isolated_and_retry_finishes(
    runtime: ApplicationRuntime,
) -> None:
    claude = old_connections()
    claude.write_text("{secret-invalid-json")
    try:
        await runtime.start()
        await finish(runtime)
        status = await runtime.integrations.claude_vscode_status()
        assert object_payload(status["update"])["state"] == "failed"
        assert "secret" not in string_payload(
            object_payload(status["update"])["message"]
        )
        claude.write_text(json.dumps(OLD_CLAUDE))
        assert (
            object_payload(
                (await runtime.integrations.claude_vscode_status())["update"]
            )["state"]
            == "failed"
        )
        assert "CLAUDE_CODE_DISABLE_ADVISOR_TOOL" not in claude.read_text()
        await runtime.integrations.refresh_claude_vscode()
        task = runtime.integrations._claude_update.task
        await runtime.integrations.refresh_claude_vscode()
        assert runtime.integrations._claude_update.task is task
        await asyncio.wait_for(require_present(task), 5)
        assert (await runtime.integrations.claude_vscode_status())["connected"] is True
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_shutdown_drains_integration_writer(
    runtime: ApplicationRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = threading.Event(), threading.Event()
    write = claude_integration.refresh_connected

    def held(path: Path, proxy_root_url: str, auth_token: str, context_window: int):
        entered.set()
        assert release.wait(5)
        return write(path, proxy_root_url, auth_token, context_window)

    monkeypatch.setattr(claude_integration, "refresh_connected", held)
    close = None
    try:
        await runtime.start()
        assert await asyncio.to_thread(entered.wait, 5)
        close = asyncio.create_task(runtime.close())
        await asyncio.sleep(0)
        assert not close.done()
        release.set()
        assert await asyncio.wait_for(close, 5)
    finally:
        release.set()
        if close is not None:
            await close
        else:
            await runtime.close()


@pytest.mark.asyncio
async def test_unbounded_initialization_wait_remains_owned_on_cancel() -> None:
    release = asyncio.Event()
    work = asyncio.create_task(release.wait())
    wait = InitializationWait(None)
    observer = asyncio.create_task(wait.wait(work))
    try:
        await asyncio.sleep(0)
        observer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await observer
        assert not work.done()
        release.set()
        assert await wait.wait(work)
        assert wait.remaining is None
    finally:
        release.set()
        await work


@pytest.mark.asyncio
@pytest.mark.parametrize("integration", ["claude-vscode"])
async def test_refresh_endpoint_is_local_only_and_does_not_connect(
    runtime: ApplicationRuntime, integration: str
) -> None:
    app = create_app(
        ApiServices(
            runtime.provider_manager,
            runtime,
            web_tools=StubWebToolsClient(),
            integrations=runtime.integrations,
        )
    )
    try:
        await runtime.start()
        await finish(runtime)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            path = f"/admin/api/integrations/{integration}"
            blocked = await client.post(
                path + "/refresh", headers={"Origin": "https://other.test"}
            )
            assert blocked.status_code == 403
            response = await client.post(path + "/refresh")
            assert response.status_code == 200
            assert response.json()["update"]["state"] == "starting"
            await finish(runtime)
            assert (await client.get(path)).json()["connected"] is False
        assert not claude_integration.settings_path().exists()
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_desktop_startup_rotates_selected_profile_and_disconnect_stays_off(
    runtime: ApplicationRuntime,
) -> None:
    root = desktop.config_root()
    desktop.configure(
        root,
        "http://localhost:9999",
        "old-token",
        True,
        disconnect_path=claude_desktop_disconnect_path(),
    )
    profile = root / "configLibrary" / f"{desktop.GR_ID}.json"
    config = decode_object(profile.read_text())
    models = [
        {"name": desktop_model_id("nvidia_nim/one"), "labelOverride": "Pinned model"},
        {"name": desktop_model_id("nvidia_nim/two"), "maxEffort": "high"},
    ]
    config["inferenceModels"] = models
    profile.write_text(json.dumps(config))
    try:
        await runtime.start()
        await require_present(runtime.integrations._desktop_update.task)
        refreshed = decode_object(profile.read_text())
        assert refreshed["inferenceModels"] == models
        assert refreshed["inferenceGatewayApiKey"] == TOKEN
        assert refreshed["inferenceGatewayBaseUrl"] == "http://127.0.0.1:8000"
        result = await runtime.integrations.claude_desktop_status()
        assert result["connected"] is True
        assert object_payload(result["update"])["changed"] is True
        before = {p: p.stat().st_mtime_ns for p in root.rglob("*.json")}
        await runtime.integrations.claude_desktop_status()
        assert before == {p: p.stat().st_mtime_ns for p in root.rglob("*.json")}
        await runtime.integrations.disconnect_claude_desktop()
        await runtime.integrations.refresh_claude_desktop()
        await require_present(runtime.integrations._desktop_update.task)
        assert (await runtime.integrations.claude_desktop_status())[
            "connected"
        ] is False
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_desktop_failure_does_not_block_other_startup(
    runtime: ApplicationRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object):
        raise ValueError("private-invalid-file")

    monkeypatch.setattr(desktop, "refresh_connected", fail)
    try:
        await runtime.start()
        await require_present(runtime.integrations._desktop_update.task)
        await finish(runtime)
        assert runtime.integrations._desktop_update.state == "failed"
        assert "private-invalid-file" not in require_present(
            runtime.integrations._desktop_update.message
        )
        assert runtime.integrations._claude_update.state == "ready"
    finally:
        await runtime.close()
