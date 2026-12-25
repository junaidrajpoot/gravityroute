"""Model-list response construction for GravityRoute clients."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from gravityroute.application.antigravity_models import antigravity_models
from gravityroute.application.model_catalog import (
    ModelCatalog,
    context_window_for_client,
    read_model_catalog,
)
from gravityroute.application.ports import ModelCatalogPort
from gravityroute.application.routing import supports_native_messages
from gravityroute.config.model_slots import GPT_SLOTS
from gravityroute.config.settings import Settings
from gravityroute.core.gateway_model_ids import (
    gateway_model_id,
    no_thinking_gateway_model_id,
)
from gravityroute.core.model_capabilities import ModelInputModality

DISCOVERED_MODEL_CREATED_AT = "1970-01-01T00:00:00Z"
# Keep clients waiting while GravityRoute owns transport retries and cancellation.
_INFERENCE_IDLE_TIMEOUT_SECONDS = 2_147_483
_REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


class ModelCatalogView(StrEnum):
    """Client-specific projections of the application model inventory."""

    ANTIGRAVITY = "antigravity"
    CLAUDE = "claude"
    MESSAGES = "messages"
    RESPONSES = "responses"


class ModelResponse(BaseModel):
    object: Literal["model"] = "model"
    created: int = 0
    owned_by: str = "gravityroute"
    created_at: str
    display_name: str
    id: str
    type: Literal["model"] = "model"
    provider_model_ref: str | None = None
    api_backend: Literal["responses"] | None = Field(
        default=None, serialization_alias="apiBackend"
    )
    max_retries: Literal[0] | None = Field(
        default=None, serialization_alias="maxRetries"
    )
    supports_reasoning_effort: bool | None = Field(
        default=None, serialization_alias="supportsReasoningEffort"
    )
    supports_reasoning: bool | None = Field(
        default=None, serialization_alias="supportsReasoning"
    )
    input_modalities: tuple[ModelInputModality, ...] | None = Field(
        default=None, serialization_alias="inputModalities"
    )
    context_window_tokens: int | None = Field(
        default=None, serialization_alias="contextWindow"
    )
    context_window_source: Literal["provider", "default"] | None = Field(
        default=None, serialization_alias="contextWindowSource"
    )
    max_output_tokens: int | None = Field(
        default=None, serialization_alias="maxCompletionTokens"
    )
    reasoning_efforts: tuple[str, ...] | None = Field(
        default=None, serialization_alias="reasoningEfforts"
    )
    inference_idle_timeout_seconds: int | None = Field(
        default=None, serialization_alias="inferenceIdleTimeoutSecs"
    )


class ModelsListResponse(BaseModel):
    object: Literal["list"] = "list"
    data: list[ModelResponse]
    first_id: str | None
    has_more: bool
    last_id: str | None
    default_model_id: str | None = None


SUPPORTED_CLAUDE_MODELS = [
    ModelResponse(
        id="claude-fable-5-2",
        display_name="Claude Fable 5.2",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
    ModelResponse(
        id="claude-opus-5-6",
        display_name="Claude Opus 5.6",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
    ModelResponse(
        id="claude-sonnet-5-6",
        display_name="Claude Sonnet 5.6",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
    ModelResponse(
        id="claude-opus-5-5",
        display_name="Claude Opus 5.5",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
    ModelResponse(
        id="claude-sonnet-5-5",
        display_name="Claude Sonnet 5.5",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
    ModelResponse(
        id="claude-haiku-5-5",
        display_name="Claude Haiku 5.5",
        created_at=DISCOVERED_MODEL_CREATED_AT,
    ),
]


def build_models_list_response(
    settings: Settings,
    runtime: ModelCatalogPort,
    *,
    view: ModelCatalogView = ModelCatalogView.ANTIGRAVITY,
) -> ModelsListResponse:
    """Return the application model inventory in the requested client view."""
    if view is ModelCatalogView.ANTIGRAVITY:
        return _build_antigravity_models_response(settings, runtime)
    catalog = read_model_catalog(runtime, settings)
    if view is ModelCatalogView.CLAUDE:
        return _build_claude_models_response(
            catalog, slot_models=gpt_slot_models(settings)
        )
    return _build_direct_models_response(catalog, view=view)


def _build_antigravity_models_response(
    settings: Settings, runtime: ModelCatalogPort
) -> ModelsListResponse:
    """List the same models that Connect writes into Antigravity's config."""
    models = [
        ModelResponse(
            id=model.model_id,
            display_name=model.display_name,
            created_at=DISCOVERED_MODEL_CREATED_AT,
            context_window_tokens=model.context_tokens,
            max_output_tokens=model.output_tokens,
        )
        for model in antigravity_models(settings, runtime)
    ]
    return ModelsListResponse(
        data=models,
        first_id=models[0].id,
        has_more=False,
        last_id=models[-1].id,
        default_model_id=models[0].id,
    )


def gpt_slot_models(settings: Settings) -> list[ModelResponse]:
    """Advertise each GPT slot that is mapped to a model."""
    models: list[ModelResponse] = []
    for slot in GPT_SLOTS:
        if getattr(settings, slot.model_field) is None or slot.client_id is None:
            continue
        models.append(
            ModelResponse(
                id=slot.client_id,
                display_name=slot.label,
                created_at=DISCOVERED_MODEL_CREATED_AT,
            )
        )
    return models


def _build_claude_models_response(
    catalog: ModelCatalog,
    *,
    slot_models: list[ModelResponse] | None = None,
) -> ModelsListResponse:
    """Keep shortcuts first and provider variants together in catalog order."""
    models = [*SUPPORTED_CLAUDE_MODELS, *(slot_models or ())]
    for model in catalog.models:
        ref = model.provider_model_ref
        native = supports_native_messages(ref.partition("/")[0])
        if native or model.supports_reasoning is not False:
            models.append(
                _discovered_model_response(
                    gateway_model_id(ref),
                    display_name=ref if native else model.display_name,
                )
            )
        if native:
            continue
        models.append(
            _discovered_model_response(
                no_thinking_gateway_model_id(ref),
                display_name=(
                    f"{model.display_name.removesuffix(' (no thinking)')} (no thinking)"
                ),
            )
        )
    return ModelsListResponse(
        data=models,
        first_id=models[0].id if models else None,
        has_more=False,
        last_id=models[-1].id if models else None,
    )


def _build_direct_models_response(
    catalog: ModelCatalog,
    *,
    view: ModelCatalogView,
) -> ModelsListResponse:
    models: list[ModelResponse] = []
    timeout_seconds = (
        _INFERENCE_IDLE_TIMEOUT_SECONDS if view is ModelCatalogView.RESPONSES else None
    )

    default_model_id = catalog.default_model_id
    for model in catalog.models:
        native = view is ModelCatalogView.MESSAGES and supports_native_messages(
            model.provider_model_ref.partition("/")[0]
        )
        model_id = model.provider_model_ref if native else model.wire_slug
        if model.wire_slug == catalog.default_model_id:
            default_model_id = model_id
        allows_reasoning = model.supports_reasoning is not False
        models.append(
            ModelResponse(
                id=model_id,
                display_name=model.provider_model_ref if native else model.display_name,
                created_at=DISCOVERED_MODEL_CREATED_AT,
                provider_model_ref=model.provider_model_ref,
                api_backend=(
                    "responses" if view is ModelCatalogView.RESPONSES else None
                ),
                max_retries=0 if view is ModelCatalogView.RESPONSES else None,
                supports_reasoning=model.supports_reasoning,
                input_modalities=_serialize_input_modalities(model.input_modalities),
                context_window_tokens=context_window_for_client(model),
                context_window_source="provider"
                if model.context_window_tokens is not None
                and model.context_window_tokens > 0
                else "default",
                max_output_tokens=model.max_output_tokens,
                supports_reasoning_effort=(
                    allows_reasoning if view is ModelCatalogView.RESPONSES else None
                ),
                reasoning_efforts=(
                    _REASONING_EFFORTS
                    if view is ModelCatalogView.RESPONSES and allows_reasoning
                    else None
                ),
                inference_idle_timeout_seconds=timeout_seconds,
            )
        )

    return ModelsListResponse(
        data=models,
        default_model_id=default_model_id,
        first_id=models[0].id if models else None,
        has_more=False,
        last_id=models[-1].id if models else None,
    )


def _serialize_input_modalities(
    modalities: frozenset[ModelInputModality] | None,
) -> tuple[ModelInputModality, ...] | None:
    if modalities is None:
        return None
    return tuple(modality for modality in ModelInputModality if modality in modalities)


def _discovered_model_response(model_id: str, *, display_name: str) -> ModelResponse:
    return ModelResponse(
        id=model_id,
        display_name=display_name,
        created_at=DISCOVERED_MODEL_CREATED_AT,
    )
