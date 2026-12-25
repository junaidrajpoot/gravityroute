"""OpenRouter provider implementation."""

from collections.abc import Mapping
from typing import override

from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.config.constants import ANTHROPIC_DEFAULT_MAX_OUTPUT_TOKENS
from gravityroute.core.anthropic import ReasoningReplayMode
from gravityroute.core.diagnostics import extract_upstream_error_detail
from gravityroute.core.failures import ExecutionFailure, FailureKind
from gravityroute.core.json_types import load_json_value
from gravityroute.core.reasoning import ReasoningEffort
from gravityroute.providers.admission import ProviderAdmission
from gravityroute.providers.base import ProviderConfig
from gravityroute.providers.history_negotiation import HistoryModeCache
from gravityroute.providers.model_listing import extract_tool_capable_model_infos
from gravityroute.providers.openai_chat import (
    OpenAIChatBehavior,
    OpenAIChatProfile,
    OpenAIChatProvider,
    OpenAIChatRequestPolicy,
    ReasoningObject,
    validate_extra_body_does_not_override_canonical_fields,
)
from gravityroute.providers.reasoning_compatibility import (
    reasoning_control_rejected,
)

_REQUEST_POLICY = OpenAIChatRequestPolicy(
    provider_name="OPENROUTER",
    reasoning_replay=ReasoningReplayMode.REASONING_CONTENT,
    include_extra_body=True,
    extra_body_validator=validate_extra_body_does_not_override_canonical_fields,
    default_max_tokens=ANTHROPIC_DEFAULT_MAX_OUTPUT_TOKENS,
)


class OpenRouterChatBehavior(OpenAIChatBehavior):
    """OpenRouter Chat adaptation without HTTP ownership."""

    @override
    def media_rejected(self, error: Exception) -> bool:
        return super().media_rejected(error) or _image_routing_rejected(error)

    @override
    def failure_override(self, error: Exception) -> ExecutionFailure | None:
        if not _image_routing_rejected(error):
            return None
        return ExecutionFailure(
            FailureKind.INVALID_REQUEST,
            400,
            "No OpenRouter endpoint for this request supports image input. "
            "Remove the image or choose an image-capable model.",
            False,
        )

    @override
    def reasoning_disable_rejected(self, error: Exception) -> bool:
        detail = extract_upstream_error_detail(error)
        if detail.status_code not in {None, 200}:
            return False
        try:
            payload = load_json_value(detail.body_text or "")
        except ValueError:
            return False
        if not isinstance(payload, dict):
            return False
        error_body = payload.get("error", payload)
        if not isinstance(error_body, dict):
            return False
        code = error_body.get("code")
        return (
            isinstance(code, int)
            and code == 400
            and reasoning_control_rejected(error_body, ("reasoning",))
        )


class OpenRouterProvider(OpenAIChatProvider):
    """OpenRouter provider using the OpenAI-compatible Chat Completions API."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        admission: ProviderAdmission,
        history_cache: HistoryModeCache | None = None,
    ):
        super().__init__(
            config,
            behavior=OpenRouterChatBehavior(_PROFILE),
            admission=admission,
            history_cache=history_cache,
        )

    @override
    async def list_model_infos(self) -> frozenset[ProviderModelInfo]:
        """Advertise OpenRouter tool models with reasoning capability metadata."""
        payload = await self._list_models_payload()
        return extract_tool_capable_model_infos(
            payload, provider_name=self._provider_name
        )


_PROFILE = OpenAIChatProfile(
    _REQUEST_POLICY,
    ReasoningObject(tuple((effort, effort.value) for effort in ReasoningEffort)),
    structured_reasoning_details=True,
)


def _image_routing_rejected(error: Exception) -> bool:
    """Whether OpenRouter found no endpoint for the model that accepts images."""
    if getattr(error, "status_code", None) != 404:
        return False
    body = getattr(error, "body", None)
    if isinstance(body, Mapping) and "error" in body:
        if any(field in body for field in ("code", "message", "metadata")):
            return False
        body = body["error"]
    if not isinstance(body, Mapping):
        return False
    code = body.get("code")
    if not isinstance(code, int) or code != 404:
        return False
    if not isinstance(body.get("message"), str):
        return False
    metadata = body.get("metadata")
    return (
        isinstance(metadata, Mapping)
        and metadata.get("failed_routing_step") == "Filter by Image Support"
    )
