"""The model list Antigravity receives follows the saved mapping."""

from gravityroute.application.antigravity_models import (
    antigravity_model_config,
    antigravity_models,
)
from gravityroute.application.model_metadata import ProviderModelInfo
from gravityroute.application.ports import ModelCatalogSnapshot
from gravityroute.application.routing import ModelRouter
from gravityroute.config.loader import settings_from_env
from gravityroute.config.settings import Settings
from gravityroute.core.model_capabilities import ModelInputModality


def _settings(**values: str) -> Settings:
    return settings_from_env({"MODEL": "nvidia_nim/moonshotai/kimi-k3.1-pro", **values})


def _models(settings: Settings, *infos: ProviderModelInfo):
    return antigravity_models(settings, ModelCatalogSnapshot(settings, infos))


def test_lists_default_and_mapped_slots_named_after_the_serving_model() -> None:
    settings = _settings(
        MODEL_OPUS="open_router/z-ai/glm-5.3:free",
        MODEL_GPT_6_ASTRA="nvidia_nim/qwen/qwen4-35b",
    )
    assert [(m.model_id, m.display_name) for m in _models(settings)] == [
        ("gr-default", "Default: Kimi K3.1 Pro on NVIDIA NIM"),
        ("gr-opus", "Opus: GLM 5.3 on OpenRouter"),
        ("gr-gpt-6-astra", "GPT 6 Astra: Qwen4 35B on NVIDIA NIM"),
    ]


def test_every_listed_id_routes_to_the_model_it_names() -> None:
    refs = {
        "MODEL_FABLE": "open_router/a/fable",
        "MODEL_OPUS": "open_router/a/one",
        "MODEL_SONNET": "open_router/a/two",
        "MODEL_HAIKU": "open_router/a/three",
        "MODEL_GPT_6_3_ASTRA": "open_router/a/four",
        "MODEL_GPT_6_2_ASTRA": "open_router/a/five",
        "MODEL_GPT_6_ASTRA": "open_router/a/six",
        "MODEL_GPT_6_LUNA": "open_router/a/seven",
    }
    settings = _settings(**refs)
    router = ModelRouter(settings)
    routed = [
        router.resolve(model.model_id).primary.provider_model_ref
        for model in _models(settings)
    ]
    assert routed[0] == settings.model
    assert sorted(routed[1:]) == sorted(refs.values())


def test_limits_follow_the_provider_and_the_chosen_maximum() -> None:
    settings = _settings(
        MODEL_OPUS="open_router/a/big",
        MODEL_SONNET="open_router/a/small",
        ANTIGRAVITY_CONTEXT_WINDOW="400000",
    )
    default, opus, sonnet = sorted(
        _models(
            settings,
            ProviderModelInfo("open_router/a/big", context_window_tokens=2_000_000),
            ProviderModelInfo(
                "open_router/a/small",
                context_window_tokens=32_000,
                max_output_tokens=64_000,
                supports_thinking=False,
            ),
        ),
        key=lambda model: ["gr-default", "gr-opus", "gr-sonnet"].index(model.model_id),
    )
    assert (default.context_tokens, default.output_tokens) == (200_000, 65_536)
    assert opus.context_tokens == 400_000
    assert (sonnet.context_tokens, sonnet.output_tokens) == (32_000, 16_000)
    assert opus.supports_thinking and not sonnet.supports_thinking


def test_images_need_a_vision_model_or_an_image_capable_one() -> None:
    plain = _settings()
    assert not _models(plain)[0].supports_images
    info = ProviderModelInfo(
        plain.model, input_modalities=frozenset({ModelInputModality.IMAGE})
    )
    assert _models(plain, info)[0].supports_images
    assert _models(_settings(MODEL_VISION="gemini/vision"))[0].supports_images


def test_every_provider_model_is_listed_only_when_asked() -> None:
    info = ProviderModelInfo("nvidia_nim/other/model")
    assert len(_models(_settings(), info)) == 1
    models = _models(_settings(ANTIGRAVITY_ALL_MODELS="true"), info)
    assert "nvidia_nim/other/model" in [model.model_id for model in models]
    assert len({model.model_id for model in models}) == len(models)


def test_background_tiers_use_mapped_slots_or_the_default() -> None:
    config = antigravity_model_config(
        _models(_settings(MODEL_HAIKU="open_router/a/fast"))
    )
    assert config["defaultModelId"] == "gr-default"
    assert config["tiers"] == {
        "pro": ["gr-default"],
        "flash": ["gr-default"],
        "flashLite": ["gr-haiku"],
    }
