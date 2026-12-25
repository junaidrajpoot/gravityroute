"""Catalog consumers depend on their own work, not the slowest provider."""

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio

from gravityroute.api.app import create_app
from gravityroute.api.ports import ApiServices
from gravityroute.application.errors import ApplicationUnavailableError
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.application.ports import ModelCatalogPort
from gravityroute.application.readiness import InitializationWait
from gravityroute.config.loader import ManagedConfigStore, settings_from_env
from gravityroute.core.gateway_model_ids import no_thinking_gateway_model_id
from gravityroute.providers.base import BaseProvider
from gravityroute.providers.runtime.runtime import ProviderRuntime
from gravityroute.runtime.application import ApplicationRuntime
from gravityroute.runtime.configuration import ConfigurationService
from gravityroute.runtime.provider_manager import ProviderRuntimeManager
from tests.runtime.catalog_support import finish_publication
from tests.web_tools_support import StubWebToolsClient
from tests.wire_payload import array_payload, object_payload, response_object


@pytest_asyncio.fixture
async def catalog_runtime():
    entered, release = asyncio.Event(), asyncio.Event()
    settings = settings_from_env(
        {
            "MODEL": "nvidia_nim/configured",
            "MODEL_SONNET": "groq/configured",
            "NVIDIA_NIM_API_KEY": "test",
            "GROQ_API_KEY": "test",
            "PROXY_AUTH_ENABLED": False,
        }
    )

    async def construct(provider_id: str, *_):
        provider = MagicMock(spec=BaseProvider)

        async def models():
            if provider_id == "groq":
                entered.set()
                await release.wait()
            return frozenset(
                {
                    ProviderModelInfo("discovered"),
                    ProviderModelInfo("configured", supports_thinking=False),
                }
            )

        provider.list_model_infos = AsyncMock(side_effect=models)
        return provider

    manager = ProviderRuntimeManager(
        settings,
        runtime_factory=lambda settings, registry, history_cache=None: ProviderRuntime(
            settings, registry, provider_constructor=construct
        ),
    )
    runtime = ApplicationRuntime(
        manager,
        configuration=ConfigurationService(ManagedConfigStore()),
    )
    manager.start_model_list_refresh()
    try:
        await asyncio.wait_for(entered.wait(), 1)
        async with await manager.acquire() as lease:
            await lease.resolve_provider("nvidia_nim")
        yield runtime, release
    finally:
        release.set()
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/v1/models?view=responses"])
async def test_http_catalog_exposes_ready_models_while_another_provider_waits(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event], path: str
) -> None:
    runtime, release = catalog_runtime
    manager = runtime.provider_manager
    app = create_app(
        ApiServices(
            manager,
            runtime,
            web_tools=StubWebToolsClient(),
            integrations=runtime.integrations,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        response = await asyncio.wait_for(client.get(path), 1)
    assert response.status_code == 200
    ids = {
        object_payload(entry)["id"]
        for entry in array_payload(response_object(response)["data"])
    }
    assert {
        no_thinking_gateway_model_id("nvidia_nim/configured"),
        "nvidia_nim/discovered",
    } <= ids
    assert not release.is_set()
    assert object_payload(manager.catalog_status()["providers"])["groq"] == "starting"


@pytest.mark.asyncio
async def test_catalog_file_is_available_before_all_discovery(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event],
) -> None:
    runtime, release = catalog_runtime
    manager = runtime.provider_manager
    await asyncio.wait_for(manager.wait_for_catalog_file(InitializationWait()), 1)
    assert manager.catalog_status()["catalog_file"] == "ready"
    assert not release.is_set()


@pytest.mark.asyncio
async def test_slow_file_publication_does_not_delay_catalog_notifications(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event],
) -> None:
    entered, release = threading.Event(), threading.Event()
    notified = asyncio.Event()

    class Publisher:
        def publish(self, runtime: object):
            entered.set()
            assert release.wait(5)

    runtime, _ = catalog_runtime
    manager = runtime.provider_manager
    manager._model_catalog_publisher = Publisher()
    manager.set_catalog_changed_callback(notified.set)
    try:
        manager.cache_model_infos("nvidia_nim", [ProviderModelInfo("new")])
        await asyncio.wait_for(notified.wait(), 1)
        assert await asyncio.to_thread(entered.wait, 1)
        assert not release.is_set()
    finally:
        release.set()
        await manager.wait_for_catalog_file(InitializationWait())


@pytest.mark.asyncio
async def test_file_publication_coalesces_changes_and_tracks_written_version(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event],
) -> None:
    runtime, _ = catalog_runtime
    manager = runtime.provider_manager
    entered, release = threading.Event(), threading.Event()
    snapshots = []

    class Publisher:
        def publish(self, runtime: ModelCatalogPort):
            snapshots.append(runtime)
            if len(snapshots) == 1:
                entered.set()
                assert release.wait(5)

    manager._model_catalog_publisher = Publisher()
    try:
        manager.cache_model_infos("nvidia_nim", [ProviderModelInfo("first")])
        assert await asyncio.to_thread(entered.wait, 1)
        for name in ("second", "third", "latest"):
            manager.cache_model_infos("nvidia_nim", [ProviderModelInfo(name)])
        assert manager.catalog_status()["catalog_file"] == "starting"
        release.set()
        version = await manager.wait_for_catalog_file(InitializationWait())
        assert version == (
            manager.current_generation_id,
            manager.catalog_status()["catalog_revision"],
        )
        assert len(snapshots) == 2
        assert snapshots[0].cached_model_info("nvidia_nim", "first") is not None
        assert snapshots[-1].cached_model_info("nvidia_nim", "latest") is not None
    finally:
        release.set()
        await manager.wait_for_catalog_file(InitializationWait())


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_next", [False, True])
async def test_file_waiter_follows_publication_started_after_previous_write(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event], fail_next: bool
) -> None:
    runtime, _ = catalog_runtime
    manager = runtime.provider_manager
    await finish_publication(manager)
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]
    snapshots: list[ModelCatalogPort] = []

    class Publisher:
        def publish(self, runtime: ModelCatalogPort):
            index = len(snapshots)
            snapshots.append(runtime)
            entered[index].set()
            assert release[index].wait(5)
            if index == 1 and fail_next:
                raise OSError("catalog write failed")

    manager._model_catalog_publisher = Publisher()
    manager.cache_model_infos("nvidia_nim", [ProviderModelInfo("first")])
    waiting = asyncio.create_task(manager.wait_for_catalog_file(InitializationWait()))
    try:
        assert await asyncio.to_thread(entered[0].wait, 1)
        assert manager._publication_task is not None
        manager._publication_task.add_done_callback(
            lambda _: manager.cache_model_infos(
                "nvidia_nim", [ProviderModelInfo("later")]
            )
        )
        release[0].set()
        assert await asyncio.to_thread(entered[1].wait, 1)
        assert not waiting.done()
        release[1].set()
        if fail_next:
            with pytest.raises(ApplicationUnavailableError, match="Could not publish"):
                await waiting
            assert manager.catalog_status()["catalog_file"] == "failed"
        else:
            version = await waiting
            assert version == (
                manager.current_generation_id,
                manager.catalog_status()["catalog_revision"],
            )
            assert snapshots[-1].cached_model_info("nvidia_nim", "later") is not None
            assert manager.catalog_status()["catalog_file"] == "ready"
        assert len(snapshots) == 2
    finally:
        for event in release:
            event.set()
        await asyncio.gather(waiting, return_exceptions=True)
        await finish_publication(manager)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_file_waiter_exit_preserves_owned_publication(
    catalog_runtime: tuple[ApplicationRuntime, asyncio.Event], cancel: bool
) -> None:
    runtime, _ = catalog_runtime
    manager = runtime.provider_manager
    entered, release = threading.Event(), threading.Event()

    class Publisher:
        def publish(self, runtime: object):
            entered.set()
            assert release.wait(5)

    manager._model_catalog_publisher = Publisher()
    manager.cache_model_infos("nvidia_nim", [ProviderModelInfo("new")])
    waiting = asyncio.create_task(
        manager.wait_for_catalog_file(InitializationWait(1 if cancel else 0.01))
    )
    try:
        assert await asyncio.to_thread(entered.wait, 1)
        if cancel:
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
        else:
            from gravityroute.application.errors import ApplicationUnavailableError

            with pytest.raises(ApplicationUnavailableError, match="still starting"):
                await waiting
        assert (
            manager._publication_task is not None
            and not manager._publication_task.done()
        )
    finally:
        release.set()
        await asyncio.gather(waiting, return_exceptions=True)
        await manager.wait_for_catalog_file(InitializationWait())
