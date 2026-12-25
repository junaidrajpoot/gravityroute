"""Providers can show only free, only paid or all of their models."""

import pytest

from gravityroute.application.model_catalog import shown_by_filter
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.config.admin.manifest import FIELD_BY_KEY
from gravityroute.config.free_models import GEMINI_FREE_MODELS
from gravityroute.config.loader import settings_from_env
from gravityroute.config.model_slots import DISPLAY_SLOTS
from gravityroute.config.settings import Settings
from gravityroute.providers.model_listing import (
    extract_tool_capable_model_infos,
    model_is_free,
)

TOOLS = ["tools", "tool_choice"]


def _openrouter_payload() -> dict[str, object]:
    return {
        "data": [
            {
                "id": "z-ai/glm-5.3:free",
                "supported_parameters": TOOLS,
                "pricing": {"prompt": "0", "completion": "0"},
            },
            {
                "id": "openrouter/free",
                "supported_parameters": TOOLS,
                "pricing": {"prompt": "0", "completion": "0"},
            },
            {
                "id": "vendor/paid-model",
                "supported_parameters": TOOLS,
                "pricing": {"prompt": "0.000002", "completion": "0.000008"},
            },
        ]
    }


@pytest.mark.parametrize(
    ("model_id", "item", "expected"),
    [
        ("z-ai/glm-5.3:free", {}, True),
        ("deepseek/deepseek-v4-flash-free", {}, True),
        ("kilo-auto/free", {}, True),
        ("x/y", {"pricing": {"prompt": "0", "completion": "0"}}, True),
        ("x/y", {"pricing": {"prompt": "0.1", "completion": "0"}}, False),
        ("x/y", {"pricing": {"prompt": 0, "completion": 0.5}}, False),
        ("x/y", {}, None),
        ("x/y", {"pricing": {"prompt": "n/a"}}, None),
    ],
)
def test_free_detection(model_id: str, item: object, expected: bool | None) -> None:
    assert model_is_free(model_id, item) is expected


def test_openrouter_listing_marks_free_and_paid() -> None:
    infos = {
        info.model_id: info.free
        for info in extract_tool_capable_model_infos(
            _openrouter_payload(), provider_name="OpenRouter"
        )
    }
    assert infos == {
        "z-ai/glm-5.3:free": True,
        "openrouter/free": True,
        "vendor/paid-model": False,
    }


def _info(ref: str, free: bool | None) -> ProviderModelInfo:
    return ProviderModelInfo(ref, free=free)


def test_openrouter_shows_only_free_models_by_default() -> None:
    settings = Settings.model_validate({})
    assert shown_by_filter(settings, _info("open_router/a:free", True))
    assert not shown_by_filter(settings, _info("open_router/paid", False))


@pytest.mark.parametrize(
    ("choice", "free_shown", "paid_shown"),
    [("free", True, False), ("paid", False, True), ("all", True, True)],
)
def test_each_choice(choice: str, free_shown: bool, paid_shown: bool) -> None:
    settings = settings_from_env({"OPENROUTER_MODEL_FILTER": choice})
    assert shown_by_filter(settings, _info("open_router/a:free", True)) is free_shown
    assert shown_by_filter(settings, _info("open_router/b", False)) is paid_shown


def test_unknown_prices_and_other_providers_are_never_hidden() -> None:
    settings = settings_from_env({"OPENROUTER_MODEL_FILTER": "paid"})
    assert shown_by_filter(settings, _info("open_router/unknown", None))
    assert shown_by_filter(settings, _info("nvidia_nim/nvidia/x", None))
    assert shown_by_filter(settings, _info("mistral/y", True))


def test_routers_with_free_suffixes_default_to_all() -> None:
    settings = Settings.model_validate({})
    assert shown_by_filter(settings, _info("zenmux/vendor/paid", False))


def test_invalid_choice_is_rejected() -> None:
    with pytest.raises(ValueError, match="OPENROUTER_MODEL_FILTER must be one of"):
        settings_from_env({"OPENROUTER_MODEL_FILTER": "cheap"})


def test_provider_dialog_offers_a_choice_list() -> None:
    field = FIELD_BY_KEY["OPENROUTER_MODEL_FILTER"]
    assert field.field_type == "select"
    assert field.provider_ids == ("open_router",)
    assert [getattr(option, "value", option) for option in field.options] == [
        "free",
        "paid",
        "all",
    ]


def test_clod_shows_only_models_known_to_work_without_credit() -> None:
    """CLOD lists no prices, so an unknown price there must not pass as free."""
    settings = Settings.model_validate({})
    assert shown_by_filter(settings, _info("clod/clod/qwen3p5-9b", None))
    assert not shown_by_filter(settings, _info("clod/clod/deepseek-v4-pro", None))
    everything = settings_from_env({"CLOD_MODEL_FILTER": "all"})
    assert shown_by_filter(everything, _info("clod/clod/deepseek-v4-pro", None))


def test_gemini_shows_only_models_google_offers_free() -> None:
    settings = Settings.model_validate({})
    for free in GEMINI_FREE_MODELS:
        assert shown_by_filter(settings, _info(free.ref, None))
    assert shown_by_filter(settings, _info("gemini/models/gemma-4-26b-a4b-it", None))
    for paid in ("gemini-4-carbon", "gemini-4-neon", "gemini-3.8-flash-tts"):
        assert not shown_by_filter(settings, _info(f"gemini/models/{paid}", None))
    everything = settings_from_env({"GEMINI_MODEL_FILTER": "all"})
    assert shown_by_filter(everything, _info("gemini/models/gemini-4-carbon", None))


def test_free_gemini_models_fill_each_slot_once() -> None:
    slots = [slot for model in GEMINI_FREE_MODELS for slot in model.slots]
    named = {slot.model_env for slot in DISPLAY_SLOTS if slot.by_name}
    assert len(slots) == len(named) and set(slots) == named
