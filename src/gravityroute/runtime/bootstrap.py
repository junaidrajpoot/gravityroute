"""Single production composition root for the GravityRoute server."""

import os
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from gravityroute.api.app import create_app
from gravityroute.api.ports import ApiServices
from gravityroute.config.loader import ManagedConfigStore
from gravityroute.config.logging_config import configure_logging
from gravityroute.config.paths import server_log_path
from gravityroute.config.settings import Settings
from gravityroute.providers.base import BaseProvider, ProviderConfig
from gravityroute.providers.github_copilot.auth import CopilotAuthManager
from gravityroute.providers.history_negotiation import HistoryModeCache
from gravityroute.providers.openai_codex.auth import OpenAIAuthManager
from gravityroute.providers.runtime.runtime import ProviderRuntime, create_provider

if TYPE_CHECKING:
    from gravityroute.providers.admission import ProviderAdmission
    from gravityroute.providers.runtime.factory import ProviderFactory

from .application import ApplicationRuntime, RestartCallback
from .asgi import RuntimeASGIApp
from .configuration import ConfigurationService
from .integration_service import AntigravityCatalogPublisher
from .provider_manager import ProviderRuntimeManager
from .web_tools.client import HTTPWebToolsClient


def build_asgi_app(
    settings: Settings,
    restart_callback: RestartCallback | None = None,
) -> RuntimeASGIApp:
    """Construct the complete server application and its resource owner."""
    log_path = Path(os.getenv("LOG_FILE", server_log_path()))
    configure_logging(
        log_path,
        level=settings.log_level,
        verbose_third_party=settings.log_raw_api_payloads,
    )
    openai_auth = OpenAIAuthManager(proxy=settings.providers["openai"].proxy)
    copilot_auth = CopilotAuthManager()
    copilot_factory = partial(_load_copilot_provider, auth=copilot_auth)
    openai_factory = partial(_load_openai_provider, auth=openai_auth)
    provider_constructor = partial(
        create_provider,
        provider_loaders={
            "openai": openai_factory,
            "github_copilot": copilot_factory,
        },
    )
    runtime_factory = partial(
        ProviderRuntime,
        provider_constructor=provider_constructor,
    )
    provider_manager = ProviderRuntimeManager(
        settings,
        runtime_factory=runtime_factory,
        model_catalog_publisher=AntigravityCatalogPublisher(),
        connected_provider_ids=lambda: (
            *openai_auth.connected_provider_ids(),
            *copilot_auth.connected_provider_ids(),
        ),
    )
    runtime = ApplicationRuntime(
        provider_manager,
        configuration=ConfigurationService(ManagedConfigStore()),
        restart_callback=restart_callback,
        connected_accounts={"openai": openai_auth, "github_copilot": copilot_auth},
    )
    services = ApiServices(
        requests=provider_manager,
        admin=runtime,
        integrations=runtime.integrations,
        web_tools=HTTPWebToolsClient(),
    )
    return RuntimeASGIApp(create_app(services), runtime)


def _load_openai_provider(*, auth: OpenAIAuthManager) -> ProviderFactory:
    from gravityroute.providers.openai_codex.provider import OpenAICodexProvider

    def construct(
        config: ProviderConfig,
        _settings: Settings,
        admission: ProviderAdmission,
        history_cache: HistoryModeCache | None = None,
    ) -> BaseProvider:
        return OpenAICodexProvider(
            config, auth=auth, admission=admission, history_cache=history_cache
        )

    return construct


def _load_copilot_provider(*, auth: CopilotAuthManager) -> ProviderFactory:
    from gravityroute.providers.github_copilot.provider import GitHubCopilotProvider

    def construct(
        config: ProviderConfig,
        _settings: Settings,
        admission: ProviderAdmission,
        history_cache: HistoryModeCache | None = None,
    ) -> BaseProvider:
        return GitHubCopilotProvider(
            config, auth=auth, admission=admission, history_cache=history_cache
        )

    return construct
