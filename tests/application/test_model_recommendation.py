"""One-click setup picks working models from whichever providers are set up."""

import json

from gravityroute.application.model_recommendation import (
    Health,
    OfferedModel,
    recommend,
)
from gravityroute.config.loader import settings_from_env

NIM = [
    OfferedModel("nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"),
    OfferedModel("nvidia_nim/moonshotai/kimi-k3.1-pro"),
    OfferedModel("nvidia_nim/z-ai/glm-5.3-flash"),
    OfferedModel("nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b"),
    OfferedModel("nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b"),
    OfferedModel("nvidia_nim/nvidia/nemotron-3.5-embed-8b"),
]
OPENROUTER = [
    OfferedModel("open_router/z-ai/glm-5.3:free", 1_048_576, False, True),
    OfferedModel(
        "open_router/prime-intellect/intellect-4:free", 1_048_576, False, True
    ),
    OfferedModel(
        "open_router/nvidia/nemotron-3.5-lightning:free", 1_000_000, False, True
    ),
    OfferedModel("open_router/google/gemma-4-31b-it:free", 262_144, True, True),
]
GEMINI = [
    OfferedModel("gemini/models/gemini-flash-latest", 1_048_576),
    OfferedModel("gemini/models/gemini-3.5-flash", 1_048_576),
    OfferedModel("gemini/models/gemini-flash-lite-latest", 1_048_576),
    OfferedModel("gemini/models/gemini-3.5-flash-preview-tts", 8_192),
]
CLOUDFLARE = [
    OfferedModel("cloudflare/@cf/zai-org/glm-4.7-flash", 131_072),
    OfferedModel("cloudflare/@cf/openai/gpt-oss-120b", 131_072),
]


def _plan(models: list[OfferedModel], health: dict[str, Health] | None = None):
    rec = recommend(models, health)
    return rec, {plan.slot.label: plan for plan in rec.slots}


def _provider(ref: str) -> str:
    return ref.partition("/")[0]


def test_all_four_providers_spread_every_chain() -> None:
    rec, plans = _plan(NIM + OPENROUTER + GEMINI + CLOUDFLARE)
    assert rec.providers == ("cloudflare", "gemini", "nvidia_nim", "open_router")
    opus = plans["Opus"]
    assert opus.model == "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
    providers = [_provider(ref) for ref in opus.fallbacks]
    assert {"open_router", "gemini", "nvidia_nim"} <= set(providers)
    assert providers[-1] == "cloudflare"  # Last resort, always last.
    assert rec.values["REASONING_OPUS"] == "low"
    assert rec.values["REASONING_HAIKU"] == "off"
    assert plans["Haiku"].model is not None and "lightning" in plans["Haiku"].model
    assert plans["Vision"].model is not None and "vl" in plans["Vision"].model


def test_only_openrouter_and_gemini() -> None:
    rec, plans = _plan(OPENROUTER + GEMINI)
    assert rec.providers == ("gemini", "open_router")
    for plan in plans.values():
        refs = [plan.model, *plan.fallbacks]
        assert all(_provider(ref) in {"open_router", "gemini"} for ref in refs if ref)
    assert {_provider(ref) for ref in plans["Sonnet"].fallbacks} == {
        "open_router",
        "gemini",
    }


def test_only_gemini_still_fills_every_text_slot() -> None:
    _rec, plans = _plan(GEMINI)
    for label in ("Default", "Opus", "Sonnet", "Haiku", "GPT 6.3 Astra"):
        model = plans[label].model
        assert model is not None and model.startswith("gemini/")


def test_non_chat_models_are_never_picked() -> None:
    rec, _plans = _plan(NIM + GEMINI)
    assert not any("embed" in ref or "tts" in ref for ref in rec.refs())


def test_newest_version_and_one_per_family() -> None:
    _rec, plans = _plan(GEMINI)
    chain = [plans["Opus"].model, *plans["Opus"].fallbacks]
    assert chain[0] == "gemini/models/gemini-flash-latest"
    assert "gemini/models/gemini-3.5-flash" not in chain[:2]


def test_failed_models_are_dropped_and_slow_ones_move_back() -> None:
    health = {
        "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b": Health.BROKEN,
        "nvidia_nim/moonshotai/kimi-k3.1-pro": Health.BUSY,
    }
    rec, plans = _plan(NIM + OPENROUTER + GEMINI, health)
    assert "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b" not in rec.refs()
    assert plans["Opus"].model != "nvidia_nim/moonshotai/kimi-k3.1-pro"
    assert rec.skipped == {
        "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b": "broken",
        "nvidia_nim/moonshotai/kimi-k3.1-pro": "busy",
    }


def test_long_context_slot_only_uses_known_huge_windows() -> None:
    _rec, plans = _plan(NIM + OPENROUTER + GEMINI + CLOUDFLARE)
    luna = plans["GPT 6 Luna"]
    assert luna.model is not None
    assert not any(_provider(ref) == "cloudflare" for ref in luna.fallbacks)
    assert not any(
        ref.startswith("nvidia_nim/") for ref in [luna.model, *luna.fallbacks]
    )


def test_no_providers_means_nothing_to_apply() -> None:
    rec, plans = _plan([])
    assert rec.values == {}
    assert all(plan.model is None for plan in plans.values())


def test_recommended_values_load_as_settings() -> None:
    rec, _plans = _plan(NIM + OPENROUTER + GEMINI + CLOUDFLARE)
    env = {
        key: value if isinstance(value, str | int) else json.dumps(value)
        for key, value in rec.values.items()
    }
    settings = settings_from_env({key: str(value) for key, value in env.items()})
    assert settings.model_opus == "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
    assert settings.model_fallbacks_opus
    assert settings.model_fallback_retry_rounds == 3


def test_screenshot_case_quick_models_lead_every_slot_and_chain() -> None:
    models = [
        OfferedModel("nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"),
        OfferedModel("nvidia_nim/moonshotai/kimi-k3.1-pro"),
        OfferedModel("nvidia_nim/z-ai/glm-5.3-flash"),
        OfferedModel("nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b"),
        OfferedModel(
            "open_router/prime-intellect/intellect-4:free", 1_048_576, False, True
        ),
        OfferedModel("open_router/z-ai/glm-5.3:free", 1_048_576, False, True),
        OfferedModel(
            "open_router/nvidia/nemotron-3.5-lightning:free", 1_000_000, False, True
        ),
        OfferedModel("cloudflare/@cf/openai/gpt-oss-120b", 131_072),
    ]
    slow = {
        "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia_nim/moonshotai/kimi-k3.1-pro",
        "nvidia_nim/z-ai/glm-5.3-flash",
        "open_router/z-ai/glm-5.3:free",
    }
    health = dict.fromkeys(slow, Health.BUSY)
    _rec, plans = _plan(models, health)
    for label in (
        "Default",
        "Opus",
        "Fable",
        "Sonnet",
        "GPT 6.3 Astra",
        "GPT 6.2 Astra",
    ):
        plan = plans[label]
        assert plan.model not in slow, label
        chain = list(plan.fallbacks)
        quick_positions = [i for i, ref in enumerate(chain) if ref not in slow]
        slow_positions = [i for i, ref in enumerate(chain) if ref in slow]
        # Every working model comes before every slow one (Cloudflare is the
        # last-resort exception and always sits at the very end).
        non_last = [
            i for i in quick_positions if not chain[i].startswith("cloudflare/")
        ]
        if slow_positions and non_last:
            assert max(non_last) < min(slow_positions), (label, chain)


def test_small_quick_models_never_lead_planning_or_coding_slots() -> None:
    """A tiny model answered "hi" fast, then reasoned for 8 minutes on real work."""
    nano = "nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    lightning = "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b"
    capable = [
        "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia_nim/moonshotai/kimi-k3.1-pro",
        "gemini/models/gemini-3.6-flash",
    ]
    models = [OfferedModel(ref, 1_048_576) for ref in [nano, lightning, *capable]]
    health = dict.fromkeys(capable, Health.BUSY)
    _rec, plans = _plan(models, health)
    for label in ("Default", "Opus", "Fable", "Sonnet", "GPT 6.3 Astra"):
        assert plans[label].model in capable, (label, plans[label].model)
    # Small models still help: they stay in the chains as fallbacks.
    assert nano in plans["GPT 6.3 Astra"].fallbacks + plans["Vision"].fallbacks + (
        plans["Vision"].model,
    )


def test_model_that_did_not_answer_never_leads_while_another_answered() -> None:
    """Seen live: GLM-5.3 led six slots although it refused every request."""
    refused = ["zai/glm-5.3", "gemini/models/gemini-3.6-flash"]
    small = "nvidia_nim/qwen/qwen4-35b-a3b"
    slow = "open_router/nvidia/nemotron-3-ultra-550b-a55b:free"
    models = [OfferedModel(ref, 1_048_576) for ref in [*refused, small, slow]]
    health = dict.fromkeys(refused, Health.REFUSED) | {slow: Health.BUSY}
    _rec, plans = _plan(models, health)
    for label in ("Default", "Opus", "Fable", "Sonnet", "GPT 6.3 Astra"):
        chain = [plans[label].model, *plans[label].fallbacks]
        assert chain[0] == slow, (label, chain)
        assert chain[1] == small, (label, chain)
    # Only the small model answered: it leads instead of a refusing big one.
    _rec, plans = _plan(models[:3], dict.fromkeys(refused, Health.REFUSED))
    assert plans["GPT 6.3 Astra"].model == small


def test_model_that_rejects_claude_code_sized_prompts_is_never_suggested() -> None:
    models = [*GEMINI, OfferedModel("clod/clod/qwen3p5-9b", 262_144, True, True)]
    rec, _plans = _plan(models)
    assert "clod/clod/qwen3p5-9b" not in rec.refs()
