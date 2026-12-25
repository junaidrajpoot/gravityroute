"""Own integration workflows while sharing configuration publication ordering."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Literal

from loguru import logger

from gravityroute.api.model_catalog import ONE_MILLION_TOKENS
from gravityroute.application.errors import (
    ApplicationError,
    ApplicationUnavailableError,
    InvalidRequestError,
)
from gravityroute.config.paths import claude_desktop_disconnect_path
from gravityroute.config.server_urls import local_proxy_root_url
from gravityroute.config.settings import Settings
from gravityroute.core.async_rwlock import AsyncReadWriteLock
from gravityroute.core.async_tasks import run_sync_owned
from gravityroute.core.json_types import JsonObject
from gravityroute.harnesses import (
    claude_desktop_integration,
    claude_integration,
    claude_onboarding,
    claude_user_settings,
    jetbrains_acp_integration,
)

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
        self._claude_update = _IntegrationUpdate()
        self._desktop_update = _IntegrationUpdate()
        self._jetbrains_update = _IntegrationUpdate()

    @property
    def settings(self) -> Settings:
        return self.provider_manager.current_settings()

    def _updates(self) -> dict[str, _IntegrationUpdate]:
        return {
            "claude-vscode": self._claude_update,
            "claude-desktop": self._desktop_update,
            "jetbrains-acp": self._jetbrains_update,
        }

    def snapshot(self) -> JsonObject:
        return {name: update.snapshot() for name, update in self._updates().items()}

    def _context_state_path(self) -> Path:
        return claude_desktop_disconnect_path().with_name("claude-context-window.json")

    def sync_claude_context(self) -> None:
        sync_claude_context(self.settings, self._context_state_path())

    async def start(self) -> None:
        await run_sync_owned(self.sync_claude_context)
        await self.refresh_claude_vscode()
        await self.refresh_claude_desktop()
        await self.refresh_jetbrains_acp()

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

    async def claude_vscode_status(self) -> JsonObject:
        return await self._claude_vscode("status")

    async def connect_claude_vscode(self) -> JsonObject:
        return await self._claude_vscode("connect")

    async def disconnect_claude_vscode(self) -> JsonObject:
        return await self._claude_vscode("disconnect")

    async def claude_onboarding_status(self) -> JsonObject:
        return await self._claude_onboarding(complete=False)

    async def complete_claude_onboarding(self) -> JsonObject:
        return await self._claude_onboarding(complete=True)

    async def _claude_onboarding(self, *, complete: bool) -> JsonObject:
        def operate() -> JsonObject:
            operation = (
                claude_onboarding.complete if complete else claude_onboarding.status
            )
            return operation(claude_onboarding.state_path())

        try:
            if complete:
                async with (
                    self._claude_update.access.write(),
                    self._config_publication.read(),
                ):
                    self._check_integration_available()
                    return await run_sync_owned(operate)
            async with self._claude_update.access.read():
                self._check_integration_available()
                result = await run_sync_owned(operate)
                self._check_integration_available()
                return result
        except ValueError:
            raise InvalidRequestError(
                "Could not read Claude onboarding state. Check the JSON in .claude.json."
            ) from None
        except OSError:
            raise ApplicationUnavailableError(
                "Could not access .claude.json. Check file permissions and try again."
            ) from None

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

    async def refresh_claude_vscode(self) -> JsonObject:
        return self._start_integration_update(
            self._claude_update, partial(self._claude_vscode, "refresh")
        )

    async def jetbrains_acp_status(self) -> JsonObject:
        return await self._jetbrains_acp("status")

    async def connect_jetbrains_acp(self) -> JsonObject:
        return await self._jetbrains_acp("connect")

    async def disconnect_jetbrains_acp(self) -> JsonObject:
        return await self._jetbrains_acp("disconnect")

    async def refresh_jetbrains_acp(self) -> JsonObject:
        return self._start_integration_update(
            self._jetbrains_update, partial(self._jetbrains_acp, "refresh")
        )

    async def _jetbrains_acp(self, action: IntegrationAction) -> JsonObject:
        def operate(url: str, token: str, ready: bool) -> JsonObject:
            path = jetbrains_acp_integration.config_path()
            window = self.settings.claude_context_window
            if action == "refresh":
                return {
                    "changed": jetbrains_acp_integration.refresh_connected(
                        path, url, token, window
                    )
                }
            return jetbrains_acp_integration.configure(
                path,
                url,
                token,
                None if action == "status" else action == "connect",
                window,
            )

        try:
            return await self._run_integration(self._jetbrains_update, action, operate)
        except jetbrains_acp_integration.SetupError as exc:
            raise InvalidRequestError(str(exc)) from None
        except ValueError:
            raise InvalidRequestError(
                "Could not read JetBrains ACP configuration. Check the JSON in acp.json and the installed Claude Agent metadata."
            ) from None
        except OSError:
            raise ApplicationUnavailableError(
                "Could not access JetBrains ACP files. Finish any configuration edits, check file permissions, and retry."
            ) from None

    async def claude_desktop_status(self) -> JsonObject:
        return await self._claude_desktop("status")

    async def connect_claude_desktop(self) -> JsonObject:
        return await self._claude_desktop("connect")

    async def disconnect_claude_desktop(self) -> JsonObject:
        return await self._claude_desktop("disconnect")

    async def refresh_claude_desktop(self) -> JsonObject:
        return self._start_integration_update(
            self._desktop_update, partial(self._claude_desktop, "refresh")
        )

    async def _claude_desktop(self, action: IntegrationAction) -> JsonObject:
        def desktop_connected(root: Path, url: str, token: str) -> bool:
            # A connection made before this version has no window record yet.
            status = claude_desktop_integration.configure(
                root, url, token, None, disconnect_path=claude_desktop_disconnect_path()
            )
            return status.get("connected") is True

        def operate(url: str, token: str, ready: bool) -> JsonObject:
            root = claude_desktop_integration.config_root()
            # Desktop's Code tab reads ~/.claude/settings.json, not our env.
            window_state = claude_desktop_disconnect_path().with_name(
                "claude-context-window.json"
            )
            prefer_1m = self.settings.claude_context_window >= ONE_MILLION_TOKENS
            if action == "refresh":
                changed = claude_desktop_integration.refresh_connected(
                    root,
                    url,
                    token,
                    disconnect_path=claude_desktop_disconnect_path(),
                    prefer_1m=prefer_1m,
                )
                result: JsonObject = {"changed": changed}
            else:
                result = claude_desktop_integration.configure(
                    root,
                    url,
                    token,
                    None if action == "status" else action == "connect",
                    disconnect_path=claude_desktop_disconnect_path(),
                    prefer_1m=prefer_1m,
                )
            if action == "disconnect" and not self.settings.claude_settings_context:
                claude_user_settings.remove(window_state)
            elif action == "connect" or (
                action == "refresh"
                and (window_state.exists() or desktop_connected(root, url, token))
            ):
                claude_user_settings.apply(
                    self.settings.claude_context_window, window_state
                )
            return result

        try:
            return await self._run_integration(
                self._desktop_update, action, operate, mask_when_unready=True
            )
        except claude_desktop_integration.ManagedDesktopError:
            raise InvalidRequestError(
                "Claude Desktop is managed by an organization, or its policy could not be read. GravityRoute can configure only unmanaged Desktop installations."
            ) from None
        except claude_desktop_integration.PendingDisconnectError:
            raise InvalidRequestError(
                "Finish disconnecting Claude Desktop before connecting again."
            ) from None
        except claude_desktop_integration.PendingMigrationError:
            raise InvalidRequestError(
                "Claude Desktop has data in its previous Windows location. Launch Claude Desktop once so it can migrate that data, fully quit it, then retry Connect."
            ) from None
        except ValueError:
            raise InvalidRequestError(
                "Could not configure Claude Desktop. Check its configuration JSON and GravityRoute disconnect record, and ensure GravityRoute uses a localhost address and a nonempty managed token."
            ) from None
        except OSError:
            raise ApplicationUnavailableError(
                "Could not access Claude Desktop settings or the GravityRoute disconnect record. Fully quit Claude Desktop, check file permissions, and retry."
            ) from None

    async def _claude_vscode(self, action: IntegrationAction) -> JsonObject:
        def operate(url: str, token: str, ready: bool) -> JsonObject:
            path = claude_integration.settings_path()
            if action == "status" and not ready:
                return {
                    "connected": None,
                    "paths": {
                        "vscode_settings": str(path.resolve()),
                        "claude_state": str(claude_onboarding.state_path().absolute()),
                    },
                }
            window = self.settings.claude_context_window
            if action == "refresh":
                return {
                    "changed": claude_integration.refresh_connected(
                        path, url, token, window
                    )
                }
            if action == "connect":
                claude_integration.configure(path, url, token, context_window=window)
                claude_onboarding.complete(claude_onboarding.state_path())
            result = claude_integration.configure(
                path,
                url,
                token,
                None if action == "status" else action == "connect",
                window,
            )
            if action == "status":
                result["paths"] = {
                    "vscode_settings": str(path.resolve()),
                    "claude_state": str(claude_onboarding.state_path().absolute()),
                }
            return result

        try:
            return await self._run_integration(
                self._claude_update, action, operate, mask_when_unready=True
            )
        except ValueError:
            files = (
                "VS Code settings.json and .claude.json"
                if action == "connect"
                else "VS Code settings.json"
            )
            raise InvalidRequestError(
                f"Could not read Claude integration settings. Check the JSON in {files}."
            ) from None
        except OSError:
            files = (
                "VS Code settings.json or .claude.json"
                if action == "connect"
                else "VS Code settings.json"
            )
            raise ApplicationUnavailableError(
                f"Could not access {files}. Check file permissions and try again."
            ) from None


def sync_claude_context(settings: Settings, state: Path) -> None:
    """Keep (or remove) the context window in Claude's user settings.

    Claude Desktop's Code tab reads ~/.claude/settings.json but not GravityRoute's
    environment, so this is how it learns the window for gateway models.
    """
    try:
        if settings.claude_settings_context:
            claude_user_settings.apply(settings.claude_context_window, state)
        else:
            claude_user_settings.remove(state)
    except (OSError, ValueError) as exc:
        logger.warning(
            "Could not update Claude settings for the context window: {}",
            type(exc).__name__,
        )
