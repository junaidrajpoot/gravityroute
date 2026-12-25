"""Typed capabilities consumed by application use cases."""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Protocol

from gravityroute.config.settings import Settings
from gravityroute.core.anthropic import MessagesRequest
from gravityroute.core.anthropic.passthrough import NativeMessagesRequest
from gravityroute.core.chat_completions.request import ChatRequest
from gravityroute.core.gemini import GeminiRequest
from gravityroute.core.json_types import JsonObject
from gravityroute.core.openai_responses import OpenAIResponsesRequest
from gravityroute.core.reasoning import ReasoningPolicy
from gravityroute.core.stream_output import StreamOutput
from gravityroute.core.stream_recovery import ContinuationSeed

from .model_metadata import ProviderModelInfo


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderCall:
    """Per-request inputs that every provider stream receives."""

    request_id: str
    response_model: str
    reasoning: ReasoningPolicy
    input_tokens: int
    # The client's own request headers; providers choose what, if anything, goes upstream.
    # They carry the client's credentials, so they stay out of the repr.
    request_headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    model_info: ProviderModelInfo | None = None
    continuation: ContinuationSeed | None = None


class ProviderPort(Protocol):
    """Minimal provider capability required to execute one request."""

    def stream_chat(
        self, request: ChatRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]: ...

    def stream_gemini(
        self, request: GeminiRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]: ...

    def stream_native_messages(
        self,
        request: NativeMessagesRequest,
        call: ProviderCall,
        *,
        reasoning_override: ReasoningPolicy | None,
    ) -> AsyncIterator[StreamOutput]: ...

    def stream_messages(
        self, request: MessagesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]: ...

    def stream_responses(
        self, request: OpenAIResponsesRequest, call: ProviderCall
    ) -> AsyncIterator[StreamOutput]: ...


ProviderResolver = Callable[[str, int], Awaitable[ProviderPort]]
ModelInfoLookup = Callable[[str, str], ProviderModelInfo | None]


class RequestRuntimeLease(Protocol):
    """One provider generation retained for a complete API response."""

    @property
    def generation_id(self) -> int: ...

    @property
    def settings(self) -> Settings: ...

    def is_provider_cached(self, provider_id: str, api_key_number: int = 1) -> bool: ...

    async def wait_for_token_estimation(self) -> None: ...

    async def resolve_provider(
        self, provider_id: str, api_key_number: int = 1
    ) -> ProviderPort: ...

    def model_info(
        self, provider_id: str, model_id: str
    ) -> ProviderModelInfo | None: ...

    async def release(self) -> None: ...


class ModelCatalogPort(Protocol):
    """A coherent read-only projection of model configuration and metadata."""

    def current_settings(self) -> Settings: ...

    def cached_model_info(
        self, provider_id: str, model_id: str
    ) -> ProviderModelInfo | None: ...

    def cached_prefixed_model_infos(self) -> tuple[ProviderModelInfo, ...]: ...


@dataclass(frozen=True, slots=True)
class ModelCatalogSnapshot:
    settings: Settings
    model_infos: tuple[ProviderModelInfo, ...]

    def current_settings(self) -> Settings:
        return self.settings

    def cached_prefixed_model_infos(self) -> tuple[ProviderModelInfo, ...]:
        return self.model_infos

    def cached_model_info(
        self, provider_id: str, model_id: str
    ) -> ProviderModelInfo | None:
        prefixed = f"{provider_id}/{model_id}"
        return next(
            (
                replace(info, model_id=model_id)
                for info in self.model_infos
                if info.model_id == prefixed
            ),
            None,
        )


class RequestRuntimePort(ModelCatalogPort, Protocol):
    """Provider generation and model metadata required by application requests."""

    async def acquire(self) -> RequestRuntimeLease: ...

    def catalog_snapshot(self) -> ModelCatalogSnapshot: ...

    async def wait_for_model_catalog(self, model: str) -> ModelCatalogSnapshot: ...

    def catalog_status(self) -> JsonObject: ...
