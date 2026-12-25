import asyncio
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from gravityroute.api.app import create_app
from gravityroute.api.ports import ApiServices
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.application.readiness import InitializationWait
from gravityroute.config.loader import ManagedConfigStore, settings_from_env
from gravityroute.config.paths import antigravity_connection_path
from gravityroute.core.json_types import JsonObject
from gravityroute.harnesses import antigravity_integration as antigravity
from gravityroute.providers.base import BaseProvider
from gravityroute.providers.runtime.runtime import ProviderRuntime
from gravityroute.runtime.application import ApplicationRuntime
from gravityroute.runtime.configuration import ConfigurationService
from gravityroute.runtime.integration_service import AntigravityCatalogPublisher
from gravityroute.runtime.provider_manager import ProviderRuntimeManager
from tests.assertions import require_present
from tests.web_tools_support import StubWebToolsClient
from tests.wire_payload import (
    array_payload,
    decode_object,
    object_payload,
    string_payload,
)

TOKEN = "current-token"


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
        model_catalog_publisher=AntigravityCatalogPublisher(),
    )
    return ApplicationRuntime(
        manager,
        configuration=ConfigurationService(ManagedConfigStore()),
    )


def old_connection() -> Path:
    """A connection saved by an earlier run, with outdated details."""
    path = antigravity.config_path()
    path.parent.mkdir(parents=True)
    path.write_text('{"plugins": {}}')
    antigravity.connect(
        path, antigravity_connection_path(), "http://127.0.0.1:9999", "old", {}
    )
    return path


def model_names(path: Path) -> list[str]:
    models = object_payload(decode_object(path.read_text())["models"])
    return [
        string_payload(object_payload(row)["displayName"])
        for row in array_payload(models["list"])
    ]


async def finish(runtime: ApplicationRuntime) -> None:
    await asyncio.wait_for(
        require_present(runtime.integrations._antigravity_update.task), 5
    )


@pytest.mark.asyncio
async def test_startup_updates_an_old_connection_and_status_is_read_only(
    runtime: ApplicationRuntime,
) -> None:
    path = old_connection()
    try:
        await runtime.start()
        await finish(runtime)
        gateway = object_payload(decode_object(path.read_text())["gateway"])
        assert (gateway["url"], gateway["apiKey"]) == ("http://127.0.0.1:8000", TOKEN)
        status = await runtime.integrations.antigravity_status()
        assert status["connected"] is True
        assert status["models"] == model_names(path) == ["Default: One on NVIDIA NIM"]
        before = path.stat().st_mtime_ns
        await runtime.integrations.antigravity_status()
        assert path.stat().st_mtime_ns == before
        disconnected = await runtime.integrations.disconnect_antigravity()
        assert disconnected["connected"] is False
        assert decode_object(path.read_text()) == {"plugins": {}}
        await runtime.integrations.refresh_antigravity()
        await finish(runtime)
        assert decode_object(path.read_text()) == {"plugins": {}}
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_new_mapping_reaches_a_connected_antigravity(
    runtime: ApplicationRuntime,
) -> None:
    path = antigravity.config_path()
    manager = runtime.provider_manager

    async def commit() -> None:
        return None

    try:
        await runtime.start()
        await finish(runtime)
        await runtime.integrations.connect_antigravity()
        await manager.replace(
            runtime.settings.model_copy(update={"model_opus": "nvidia_nim/two"}),
            commit=commit,
        )
        async with asyncio.timeout(5):
            while len(model_names(path)) != 2:
                await asyncio.sleep(0.01)
        assert model_names(path)[1] == "Opus: Two on NVIDIA NIM"
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_new_mapping_never_connects_by_itself(
    runtime: ApplicationRuntime,
) -> None:
    async def commit() -> None:
        return None

    try:
        await runtime.start()
        await finish(runtime)
        await runtime.provider_manager.replace(
            runtime.settings.model_copy(update={"model_opus": "nvidia_nim/two"}),
            commit=commit,
        )
        await asyncio.sleep(0.05)
        assert not antigravity.config_path().exists()
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_update_failure_can_be_retried(runtime: ApplicationRuntime) -> None:
    path = old_connection()
    saved = path.read_text()
    path.write_text("{secret-invalid-json")
    try:
        await runtime.start()
        await finish(runtime)
        update = runtime.integrations.snapshot()["antigravity"]
        assert object_payload(update)["state"] == "failed"
        assert "secret" not in string_payload(object_payload(update)["message"])
        path.write_text(saved)
        await runtime.integrations.refresh_antigravity()
        await finish(runtime)
        status = await runtime.integrations.antigravity_status()
        assert status["connected"] is True
        assert object_payload(status["update"])["state"] == "ready"
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_shutdown_drains_integration_writer(
    runtime: ApplicationRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = threading.Event(), threading.Event()
    write = antigravity.refresh_connected

    def held(path: Path, record: Path, url: str, token: str, models: JsonObject):
        entered.set()
        assert release.wait(5)
        return write(path, record, url, token, models)

    monkeypatch.setattr(antigravity, "refresh_connected", held)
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
async def test_endpoints_are_local_only_and_refresh_does_not_connect(
    runtime: ApplicationRuntime,
) -> None:
    app = create_app(
        ApiServices(
            runtime.provider_manager,
            runtime,
            web_tools=StubWebToolsClient(),
            integrations=runtime.integrations,
        )
    )
    path = "/admin/api/integrations/antigravity"
    try:
        await runtime.start()
        await finish(runtime)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            for action in ("connect", "disconnect", "refresh"):
                blocked = await client.post(
                    f"{path}/{action}", headers={"Origin": "https://other.test"}
                )
                assert blocked.status_code == 403
            assert (await client.post(f"{path}/refresh")).status_code == 200
            await finish(runtime)
            assert (await client.get(path)).json()["connected"] is False
            assert not antigravity.config_path().exists()
            connected = await client.post(f"{path}/connect")
            assert connected.json()["connected"] is True
            assert TOKEN not in connected.text
            antigravity.config_path().write_text("{private-content")
            failed = await client.post(f"{path}/connect")
            assert failed.status_code == 400
            assert "private-content" not in failed.text
    finally:
        await runtime.close()
