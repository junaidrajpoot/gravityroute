"""The model list GravityRoute gives Antigravity, built from the saved mapping.

Every mapped slot becomes one picker entry named after the model that really
serves it. Entry ids stay the same when a mapping changes, so the choice made
in Antigravity keeps working.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from gravityroute.config.model_refs import split_provider_model_ref
from gravityroute.config.model_slots import MODEL_SLOTS, ModelSlot
from gravityroute.core.json_types import JsonObject
from gravityroute.core.model_capabilities import ModelInputModality

from .model_catalog import CatalogModel, context_window_for_client, read_model_catalog
from .slot_identity import served_by

if TYPE_CHECKING:
    from gravityroute.config.settings import Settings

    from .ports import ModelCatalogPort

# Slot ids contain the slot's match text, so normal model routing resolves them.
# The default id matches no slot and therefore uses the Default Model.
DEFAULT_MODEL_ID = "gr-default"
# Antigravity caps the output of models it does not know unless told otherwise.
_DEFAULT_OUTPUT_TOKENS = 65_536
# Antigravity uses these tiers for background work such as titles and subagents.
_TIER_SLOTS = {"pro": "opus", "flash": "sonnet", "flashLite": "haiku"}


@dataclass(frozen=True, slots=True)
class AntigravityModel:
    model_id: str
    display_name: str
    context_tokens: int
    output_tokens: int
    supports_images: bool
    supports_thinking: bool

    def as_dict(self) -> JsonObject:
        return {
            "modelId": self.model_id,
            "displayName": self.display_name,
            "maxTokens": self.context_tokens,
            "maxOutputTokens": self.output_tokens,
            "supportsImages": self.supports_images,
            "supportsThinking": self.supports_thinking,
        }


def slot_model_id(slot: ModelSlot) -> str:
    return f"gr-{slot.client_id or slot.match}"


def antigravity_models(
    settings: Settings, runtime: ModelCatalogPort
) -> tuple[AntigravityModel, ...]:
    """Return the default model, each mapped slot and, if asked, every model."""
    catalog = read_model_catalog(runtime, settings)
    by_ref = {model.provider_model_ref: model for model in catalog.models}

    def entry(model_id: str, label: str, model: CatalogModel) -> AntigravityModel:
        context = min(
            context_window_for_client(model), settings.antigravity_context_window
        )
        modalities = model.input_modalities or frozenset()
        return AntigravityModel(
            model_id=model_id,
            display_name=label,
            context_tokens=context,
            # Leave at least half of the window for the conversation itself.
            output_tokens=min(
                model.max_output_tokens or _DEFAULT_OUTPUT_TOKENS, context // 2
            ),
            # Images go to the Vision model whenever one is set.
            supports_images=settings.model_vision is not None
            or ModelInputModality.IMAGE in modalities,
            supports_thinking=model.supports_reasoning is not False,
        )

    def label(name: str, ref: str) -> str:
        provider_id, model_id = split_provider_model_ref(ref)
        custom = settings.custom_provider(provider_id)
        served = f"{model_id} on {custom.display_name}" if custom else served_by(ref)
        return f"{name}: {served}"

    models = [
        entry(
            DEFAULT_MODEL_ID, label("Default", settings.model), by_ref[settings.model]
        )
    ]
    for slot in MODEL_SLOTS:
        ref: str | None = getattr(settings, slot.model_field)
        if slot.by_name and ref is not None:
            models.append(
                entry(slot_model_id(slot), label(slot.label, ref), by_ref[ref])
            )
    if settings.antigravity_all_models:
        models.extend(
            entry(model.wire_slug, model.display_name, model)
            for model in catalog.models
        )
    return tuple(models)


def antigravity_model_config(models: tuple[AntigravityModel, ...]) -> JsonObject:
    """Return the ``models`` section of Antigravity's shared config file."""
    ids = {model.model_id for model in models}
    slots = {slot.key: slot_model_id(slot) for slot in MODEL_SLOTS if slot.by_name}

    def tier(key: str) -> str:
        return slots[key] if slots[key] in ids else DEFAULT_MODEL_ID

    return {
        "defaultModelId": DEFAULT_MODEL_ID,
        "list": [model.as_dict() for model in models],
        "tiers": {name: [tier(key)] for name, key in _TIER_SLOTS.items()},
    }
