"""Runtime capabilities consumed by the HTTP API adapter."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from gravityroute.application.connected_accounts import (
    ConnectedAccountLoginMode,
    ConnectedAccountStatus,
)
from gravityroute.application.model_metadata import ProviderModelRefreshResult
from gravityroute.application.ports import RequestRuntimePort
from gravityroute.application.web_tools.ports import WebToolsPort
from gravityroute.config.admin.custom_providers import CustomProviderMutation
from gravityroute.config.admin.state import ConfigInputValue, ValueState
from gravityroute.core.json_types import JsonObject


class AdminIntegrationsPort(Protocol):
    """Integration actions exposed by the local Admin API."""

    async def antigravity_status(self) -> JsonObject: ...

    async def connect_antigravity(self) -> JsonObject: ...

    async def disconnect_antigravity(self) -> JsonObject: ...

    async def refresh_antigravity(self) -> JsonObject: ...

    async def restart_antigravity(self) -> JsonObject: ...


class AdminRuntimePort(Protocol):
    """Runtime operations exposed by the local Admin API."""

    async def apply_admin_config(
        self,
        updates: Mapping[str, ConfigInputValue],
        custom_provider: CustomProviderMutation | None = None,
    ) -> JsonObject: ...

    async def admin_config(self) -> JsonObject: ...

    async def admin_values(self) -> ValueState: ...

    def local_api_base(self, provider_id: str) -> str | None: ...

    async def admin_status(self) -> JsonObject: ...

    async def test_provider(self, provider_id: str) -> JsonObject: ...

    async def refresh_models(self) -> ProviderModelRefreshResult: ...

    async def connected_account_status(
        self, provider_id: str
    ) -> ConnectedAccountStatus: ...

    async def start_connected_account_login(
        self,
        provider_id: str,
        mode: ConnectedAccountLoginMode,
    ) -> ConnectedAccountStatus: ...

    async def cancel_connected_account_login(
        self, provider_id: str
    ) -> ConnectedAccountStatus: ...

    async def disconnect_connected_account(
        self, provider_id: str
    ) -> ConnectedAccountStatus: ...


@dataclass(frozen=True, slots=True)
class ApiServices:
    """Complete runtime boundary required to construct the API application."""

    requests: RequestRuntimePort
    admin: AdminRuntimePort
    web_tools: WebToolsPort
    integrations: AdminIntegrationsPort
