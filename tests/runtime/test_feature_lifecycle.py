import asyncio
from unittest.mock import AsyncMock

import pytest

from gravityroute.application.errors import ApplicationUnavailableError
from gravityroute.runtime.application import ApplicationRuntime
from gravityroute.runtime.configuration import ConfigurationService
from gravityroute.runtime.provider_manager import ProviderRuntimeManager
from tests.runtime.test_application_runtime import _settings


@pytest.mark.asyncio
async def test_close_cancels_integration_refresh_before_acquiring_config_lock() -> None:
    manager = ProviderRuntimeManager(_settings("nvidia_nim/model"))
    runtime = ApplicationRuntime(
        manager,
        configuration=AsyncMock(spec=ConfigurationService),
    )
    close = None
    try:
        async with runtime._config_lock, runtime._config_publication.write():
            await runtime.start()
            refresh = runtime.integrations._antigravity_update.task
            assert refresh is not None and not refresh.done()
            close = asyncio.create_task(runtime.close())
            results = await asyncio.wait_for(
                asyncio.gather(refresh, return_exceptions=True), 5
            )
            assert all(isinstance(result, asyncio.CancelledError) for result in results)
            assert not close.done()
        assert await asyncio.wait_for(close, 5)
    finally:
        if close is not None:
            await close
        await runtime.close()


@pytest.mark.asyncio
async def test_draining_runtime_rejects_new_feature_work() -> None:
    runtime = ApplicationRuntime(
        ProviderRuntimeManager(_settings("nvidia_nim/model")),
        configuration=AsyncMock(spec=ConfigurationService),
    )
    try:
        runtime.begin_shutdown()
        with pytest.raises(ApplicationUnavailableError):
            await runtime.integrations.refresh_antigravity()
    finally:
        assert await runtime.close()
