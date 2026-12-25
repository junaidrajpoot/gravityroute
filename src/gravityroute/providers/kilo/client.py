"""Kilo.ai provider implementation."""

from typing import override

from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.core.anthropic import ReasoningReplayMode
from gravityroute.core.reasoning import ReasoningEffort
from gravityroute.providers.admission import ProviderAdmission
from gravityroute.providers.base import ProviderConfig
from gravityroute.providers.history_negotiation import HistoryModeCache
from gravityroute.providers.openai_chat import (
    OpenAIChatProfile,
    OpenAIChatProvider,
    OpenAIChatRequestPolicy,
    ReasoningObject,
    validate_extra_body_does_not_override_canonical_fields,
)

from .models import extract_kilo_model_infos

_PROFILE = OpenAIChatProfile(
    OpenAIChatRequestPolicy(
        provider_name="KILO",
        reasoning_replay=ReasoningReplayMode.REASONING_CONTENT,
        include_extra_body=True,
        extra_body_validator=validate_extra_body_does_not_override_canonical_fields,
    ),
    ReasoningObject(tuple((effort, effort.value) for effort in ReasoningEffort)),
    reasoning_delta_field="reasoning",
    structured_reasoning_details=True,
)


class KiloProvider(OpenAIChatProvider):
    """Kilo gateway adapter with capability-aware discovery and reasoning."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        admission: ProviderAdmission,
        history_cache: HistoryModeCache | None = None,
    ) -> None:
        super().__init__(
            config, profile=_PROFILE, admission=admission, history_cache=history_cache
        )

    @override
    async def list_model_infos(self) -> frozenset[ProviderModelInfo]:
        """Advertise Kilo chat models that can execute GravityRoute agent requests."""
        payload = await self._list_models_payload()
        return extract_kilo_model_infos(
            payload,
            provider_name=self._provider_name,
        )
