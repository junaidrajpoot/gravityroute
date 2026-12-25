"""Application-owned model metadata."""

from dataclasses import dataclass, field

from gravityroute.core.model_capabilities import ModelInputModality
from gravityroute.core.reasoning import ReasoningCapability


@dataclass(frozen=True, slots=True)
class ProviderModelInfo:
    """Provider model metadata used to shape the application model catalog."""

    model_id: str
    supports_thinking: bool | None = None
    input_modalities: frozenset[ModelInputModality] | None = None
    context_window_tokens: int | None = None
    max_output_tokens: int | None = None
    reasoning_capability: ReasoningCapability = ReasoningCapability.UNKNOWN
    # True for a free model, False for a paid one, None when the provider
    # gives no price and no free marker.
    free: bool | None = None


@dataclass(frozen=True, slots=True)
class ProviderModelRefreshResult:
    """Per-provider outcome of one model-catalog refresh."""

    refreshed_provider_ids: tuple[str, ...] = ()
    failed_provider_ids: tuple[str, ...] = ()
    failure_messages: dict[str, str] = field(default_factory=dict)
