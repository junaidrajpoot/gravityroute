"""Own integration workflows while sharing configuration publication ordering."""

import asyncio
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Literal

from loguru import logger

from gravityroute.application.antigravity_models import (
    antigravity_model_config,
    antigravity_models,
)
from gravityroute.application.errors import (
    ApplicationError,
    ApplicationUnavailableError,
    InvalidRequestError,
)
from gravityroute.application.ports import ModelCatalogPort
from gravityroute.config.paths import antigravity_connection_path
from gravityroute.config.server_urls import local_proxy_root_url
from gravityroute.config.settings import Settings
from gravityroute.core.async_rwlock import AsyncReadWriteLock
from gravityroute.core.async_tasks import run_sync_owned
from gravityroute.core.json_types import JsonObject
from gravityroute.harnesses import antigravity_app, antigravity_integration

from .provider_manager import ProviderRuntimeManager

IntegrationAction = Literal["status", "connect", "disconnect", "refresh"]


@dataclass
class _IntegrationUpdate:
    state: Literal["starting", "ready", "failed"] = "ready"
    changed: bool = False
    message: str | None = None
    task: asyncio.Task[None] | None = None
    access: AsyncReadWriteLock = field(default_factory=AsyncReadWriteLock)

    def snapshot(self) -> JsonObject:
        return {"state": self.state, "changed": self.changed, "message": self.message}

    def complete(self, changed: bool = False) -> None:
        self.state = "ready"
        self.changed = changed
        self.message = None


class IntegrationService:
    """Own integration state and background refreshes, borrowing runtime resources."""

    def __init__(
        self,
        provider_manager: ProviderRuntimeManager,
        *,
        config_publication: AsyncReadWriteLock,
        is_draining: Callable[[], bool],
        has_pending_restart: Callable[[], bool],
    ) -> None:
        self.provider_manager = provider_manager
        self._config_publication = config_publication
        self._is_draining = is_draining
        self._has_pending_restart = has_pending_restart
        self._antigravity_update = _IntegrationUpdate()

    @property
    def settings(self) -> Settings:
        return self.provider_manager.current_settings()

    def _updates(self) -> dict[str, _IntegrationUpdate]:
        return {
            "antigravity": self._antigravity_update,
        }

    def snapshot(self) -> JsonObject:
        return {name: update.snapshot() for name, update in self._updates().items()}

    async def start(self) -> None:
        await self.refresh_antigravity()

    def cancel_background_tasks(self) -> None:
        for update in self._updates().values():
            if update.task is not None and not update.task.done():
                update.task.cancel()

    async def wait_background_tasks(self) -> None:
        tasks = tuple(
            update.task
            for update in self._updates().values()
            if update.task is not None
        )
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.warning(
                    "Background initialization ended with exc_type={}",
                    type(result).__name__,
                )

    def _check_integration_available(self) -> None:
        if self._is_draining() or self._has_pending_restart():
            raise ApplicationUnavailableError(
                "Wait for GravityRoute to restart before changing the integration."
            )

    async def _read_status(
        self,
        update: _IntegrationUpdate,
        operation: Callable[[str, str, bool], JsonObject],
        *,
        mask_when_unready: bool = False,
    ) -> JsonObject:
        for _ in range(2):
            async with update.access.read():
                self._check_integration_available()
                generation = self.provider_manager.current_generation_id
                url = local_proxy_root_url(self.settings)
                token = self.settings.proxy_auth_token
                ready = update.state == "ready"
                failure: ValueError | OSError | None = None
                result: JsonObject = {}
                try:
                    result = await run_sync_owned(partial(operation, url, token, ready))
                except (ValueError, OSError) as exc:
                    failure = exc
                self._check_integration_available()
                if generation != self.provider_manager.current_generation_id or (
                    mask_when_unready and not ready and update.state == "ready"
                ):
                    continue
                if failure is not None:
                    raise failure
                if mask_when_unready and update.state != "ready":
                    result["connected"] = None
                result["update"] = update.snapshot()
                return result
        raise ApplicationUnavailableError(
            "GravityRoute configuration changed during the check. Retry shortly."
        )

    async def _run_integration(
        self,
        update: _IntegrationUpdate,
        action: IntegrationAction,
        operation: Callable[[str, str, bool], JsonObject],
        *,
        mask_when_unready: bool = False,
    ) -> JsonObject:
        if action == "status":
            return await self._read_status(
                update, operation, mask_when_unready=mask_when_unready
            )
        async with update.access.write(), self._config_publication.read():
            self._check_integration_available()
            url = local_proxy_root_url(self.settings)
            token = self.settings.proxy_auth_token
            result = await run_sync_owned(partial(operation, url, token, True))
            update.complete(action == "refresh" and result.get("changed") is True)
            return result

    def _start_integration_update(
        self,
        update: _IntegrationUpdate,
        operation: Callable[[], Awaitable[JsonObject]],
    ) -> JsonObject:
        self._check_integration_available()
        if update.task is None or update.task.done():
            update.state, update.changed, update.message = "starting", False, None

            async def run() -> None:
                try:
                    result = await operation()
                    update.complete(result.get("changed") is True)
                except ApplicationError as exc:
                    update.state, update.message = "failed", exc.message
                except Exception as exc:
                    update.state = "failed"
                    update.message = (
                        "Could not update integration settings. Retry shortly."
                    )
                    logger.warning(
                        "Integration update failed: exc_type={}", type(exc).__name__
                    )

            update.task = asyncio.create_task(run(), name="gr-integration-update")
        return {"update": update.snapshot()}

    async def antigravity_status(self) -> JsonObject:
        return await self._antigravity("status")

    async def connect_antigravity(self) -> JsonObject:
        return await self._antigravity("connect")

    async def disconnect_antigravity(self) -> JsonObject:
        return await self._antigravity("disconnect")

    async def restart_antigravity(self) -> JsonObject:
        """Reopen Antigravity so it reads the settings already saved."""
        self._check_integration_available()
        try:
            return {"restarted": [*await run_sync_owned(antigravity_app.restart)]}
        except antigravity_app.RestartError:
            raise ApplicationUnavailableError(
                "Your choice is saved, but Antigravity did not close. It may be "
                "asking you something or running a task. Quit and reopen it yourself."
            ) from None
        except OSError, subprocess.SubprocessError:
            raise ApplicationUnavailableError(
                "Your choice is saved, but Antigravity could not be restarted. Quit "
                "and reopen it yourself."
            ) from None

    async def refresh_antigravity(self) -> JsonObject:
        return self._start_integration_update(
            self._antigravity_update, partial(self._antigravity, "refresh")
        )

    async def _antigravity(self, action: IntegrationAction) -> JsonObject:
        snapshot = self.provider_manager.catalog_snapshot()

        def operate(url: str, token: str, ready: bool) -> JsonObject:
            path = antigravity_integration.config_path()
            record = antigravity_connection_path()
            models = antigravity_models(snapshot.settings, snapshot)
            config = antigravity_model_config(models)
            if action == "refresh":
                return {
                    "changed": antigravity_integration.refresh_connected(
                        path, record, url, token, config
                    )
                }
            if action == "connect":
                result = antigravity_integration.connect(
                    path, record, url, token, config
                )
            elif action == "disconnect":
                result = antigravity_integration.disconnect(path, record)
            else:
                result = antigravity_integration.status(path, record)
            result["models"] = [model.display_name for model in models]
            result["app"] = {
                "can_restart": antigravity_app.can_restart(),
                "running": [app.name for app in running_antigravity()],
            }
            return result

        try:
            return await self._run_integration(
                self._antigravity_update, action, operate, mask_when_unready=True
            )
        except ValueError:
            raise InvalidRequestError(
                "Could not configure Antigravity. Check the JSON in "
                "~/.gemini/config/config.json and make sure GravityRoute has a "
                "server API token."
            ) from None
        except OSError:
            raise ApplicationUnavailableError(
                "Could not access Antigravity's config file. Check file permissions "
                "and try again."
            ) from None


def running_antigravity() -> tuple[antigravity_app.RunningApp, ...]:
    """A failed process check must not hide the connection status."""
    try:
        return antigravity_app.running_apps()
    except OSError, subprocess.SubprocessError:
        return ()


class AntigravityCatalogPublisher:
    """Send model and mapping changes to a connected Antigravity right away."""

    def publish(self, runtime: ModelCatalogPort) -> None:
        settings = runtime.current_settings()
        if antigravity_integration.refresh_connected(
            antigravity_integration.config_path(),
            antigravity_connection_path(),
            local_proxy_root_url(settings),
            settings.proxy_auth_token,
            antigravity_model_config(antigravity_models(settings, runtime)),
        ):
            logger.info("Updated Antigravity's model list")
