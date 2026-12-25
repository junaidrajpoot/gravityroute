"""GPT 6 Astra, GPT 6.3 Astra and GPT 6 Luna work like the Claude tier slots."""

import json

import pytest

from gravityroute.application.routing import ModelRouter
from gravityroute.config.model_slots import match_model_slot
from gravityroute.config.reasoning import ReasoningPreference
from gravityroute.config.settings import Settings
from gravityroute.core.anthropic import MessagesRequest
from gravityroute.core.gateway_model_ids import desktop_slot_model_id


def _settings(**values: str) -> Settings:
    return Settings.model_validate({"MODEL": "nvidia_nim/default/model", **values})


@pytest.mark.parametrize(
    ("requested", "slot"),
    [
        ("gpt-6-astra", "gpt_6_astra"),
        ("GPT-6-Astra", "gpt_6_astra"),
        ("claude-gpt-6-astra", "gpt_6_astra"),
        ("gpt-6.3-astra", "gpt_6_3_astra"),
        ("gpt-6.2-astra", "gpt_6_2_astra"),
        ("claude-gpt-6-2-astra", "gpt_6_2_astra"),
        ("claude-gpt-6-3-astra", "gpt_6_3_astra"),
        ("gpt-6-luna", "gpt_6_luna"),
        ("claude-opus-5-6", "opus"),
        ("claude-sonnet-5-6", "sonnet"),
        ("claude-opus-5-5", "opus"),
        ("claude-sonnet-5-5", "sonnet"),
    ],
)
def test_requested_names_match_their_slot(requested: str, slot: str) -> None:
    matched = match_model_slot(requested)
    assert matched is not None and matched.key == slot


def test_unrelated_names_match_no_slot() -> None:
    assert match_model_slot("gpt-6") is None
    assert match_model_slot("gpt-6.3-luna") is None


def test_gpt_slots_route_to_their_mapped_models() -> None:
    router = ModelRouter(
        _settings(
            MODEL_GPT_6_ASTRA="open_router/free/astra",
            MODEL_GPT_6_3_ASTRA="gemini/astra-63",
            MODEL_GPT_6_LUNA="nvidia_nim/luna/model",
        )
    )
    assert router.resolve("gpt-6-astra").primary.provider_model_ref == (
        "open_router/free/astra"
    )
    assert router.resolve("gpt-6.3-astra").primary.provider_model_ref == (
        "gemini/astra-63"
    )
    assert router.resolve("claude-gpt-6-luna").primary.provider_model_ref == (
        "nvidia_nim/luna/model"
    )


def test_unmapped_gpt_slot_uses_the_default_model() -> None:
    route = ModelRouter(_settings()).resolve("gpt-6-luna")
    assert route.primary.provider_model_ref == "nvidia_nim/default/model"


def test_slot_reasoning_overrides_the_default() -> None:
    route = ModelRouter(_settings(REASONING_GPT_6_ASTRA="high")).resolve("gpt-6-astra")
    assert route.reasoning_preference is ReasoningPreference.HIGH


def test_slot_fallback_chain_replaces_the_global_chain() -> None:
    router = ModelRouter(
        _settings(
            MODEL_FALLBACKS="open_router/global/fallback",
            MODEL_FALLBACKS_GPT_6_ASTRA=json.dumps(
                [{"model": "gemini/astra-fallback"}, {"model": "open_router/two"}]
            ),
        )
    )
    astra = router.resolve("gpt-6-astra")
    assert [c.target.provider_model_ref for c in astra.fallbacks] == [
        "gemini/astra-fallback",
        "open_router/two",
    ]
    opus = router.resolve("claude-opus-5-5")
    assert [c.target.provider_model_ref for c in opus.fallbacks] == [
        "open_router/global/fallback"
    ]


def test_claude_slots_can_have_their_own_chain_too() -> None:
    router = ModelRouter(
        _settings(
            MODEL_FALLBACKS="open_router/global/fallback",
            MODEL_FALLBACKS_SONNET="gemini/sonnet-fallback",
        )
    )
    sonnet = router.resolve("claude-sonnet-5-5")
    assert [c.target.provider_model_ref for c in sonnet.fallbacks] == [
        "gemini/sonnet-fallback"
    ]


def test_route_carries_long_job_policy() -> None:
    route = ModelRouter(
        _settings(MODEL_FALLBACK_RETRY_ROUNDS="4", MODEL_FALLBACK_COOLDOWN_SECONDS="30")
    ).resolve("claude-opus-5-5")
    assert (route.retry_rounds, route.cooldown_seconds) == (4, 30.0)


def test_slot_fallbacks_reject_unknown_providers() -> None:
    with pytest.raises(ValueError, match="MODEL_FALLBACKS_GPT_6_LUNA"):
        _settings(MODEL_FALLBACKS_GPT_6_LUNA="not_a_provider/model")


def test_only_mapped_gpt_slots_are_listed_for_claude_code() -> None:
    from gravityroute.api.model_catalog import gpt_slot_models

    settings = _settings(MODEL_GPT_6_3_ASTRA="open_router/free/astra")
    cli = gpt_slot_models(settings, desktop=False)
    desktop = gpt_slot_models(settings, desktop=True)
    assert [(m.id, m.display_name) for m in cli] == [("gpt-6.3-astra", "GPT 6.3 Astra")]
    # Desktop hides unknown claude-... ids, so slots use its encoded id form.
    assert [m.id for m in desktop] == [desktop_slot_model_id("gpt-6.3-astra")]
    assert desktop[0].id.startswith("claude-ar/")
    assert [m.display_name for m in desktop] == ["GPT 6.3 Astra"]
    # Desktop's id routes to the same slot.
    route = ModelRouter(settings).resolve(desktop[0].id)
    assert route.primary.provider_model_ref == "open_router/free/astra"


IMAGE_TOOL_RESULT = [
    {"role": "user", "content": "check the screenshot"},
    {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "read_1",
                "content": [{"type": "image", "source": {"type": "base64"}}],
            }
        ],
    },
]


def test_newest_message_image_is_detected() -> None:
    from gravityroute.application.routing import newest_message_has_image

    assert newest_message_has_image(IMAGE_TOOL_RESULT)
    assert newest_message_has_image(
        [{"role": "user", "content": [{"type": "image", "source": {}}]}]
    )
    # An image from an earlier turn does not pin later requests to vision.
    assert not newest_message_has_image(
        [*IMAGE_TOOL_RESULT, {"role": "user", "content": "now fix the CSS"}]
    )
    assert not newest_message_has_image([])


def test_images_go_to_the_vision_model_then_back_to_the_asked_model() -> None:
    router = ModelRouter(
        _settings(
            MODEL_SONNET="open_router/qwen/qwen3-coder:free",
            MODEL_VISION="open_router/google/gemma-4-31b-it:free",
            MODEL_FALLBACKS_VISION="nvidia_nim/nvidia/omni",
            REASONING_VISION="low",
        )
    )
    route = router.resolve("claude-sonnet-5-5", has_image=True)
    assert route.primary.provider_model_ref == "open_router/google/gemma-4-31b-it:free"
    assert [c.target.provider_model_ref for c in route.fallbacks] == [
        "nvidia_nim/nvidia/omni",
        "open_router/qwen/qwen3-coder:free",
    ]
    assert route.reasoning_preference is ReasoningPreference.LOW
    text = router.resolve("claude-sonnet-5-5")
    assert text.primary.provider_model_ref == "open_router/qwen/qwen3-coder:free"


def test_without_a_vision_model_images_stay_on_the_asked_model() -> None:
    route = ModelRouter(_settings()).resolve("claude-opus-5-5", has_image=True)
    assert route.primary.provider_model_ref == "nvidia_nim/default/model"


def test_messages_request_routes_images_to_vision() -> None:
    from gravityroute.core.anthropic import MessagesRequest

    request = MessagesRequest.model_validate(
        {
            "model": "claude-sonnet-5-5",
            "max_tokens": 100,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": "iVBORw0KGgo=",
                            },
                        }
                    ],
                }
            ],
        }
    )
    routed = ModelRouter(
        _settings(MODEL_VISION="open_router/google/gemma-4-31b-it:free")
    ).resolve_messages_request(request)
    assert routed.resolved.primary.provider_model_ref == (
        "open_router/google/gemma-4-31b-it:free"
    )


def test_desktop_slot_ids_route_and_answer_under_the_same_id() -> None:
    router = ModelRouter(
        _settings(MODEL_GPT_6_2_ASTRA="gemini/models/gemini-flash-latest")
    )
    desktop_id = desktop_slot_model_id("gpt-6.2-astra")
    route = router.resolve(desktop_id)
    assert route.primary.provider_model_ref == "gemini/models/gemini-flash-latest"
    assert route.original_model == desktop_id


def test_older_desktop_slot_ids_still_route() -> None:
    router = ModelRouter(
        _settings(MODEL_GPT_6_LUNA="gemini/models/gemini-flash-latest")
    )
    assert router.resolve("claude-gpt-6-luna").primary.provider_model_ref == (
        "gemini/models/gemini-flash-latest"
    )


def _messages_request(model: str, system: object = None) -> MessagesRequest:
    body: dict[str, object] = {
        "model": model,
        "max_tokens": 10,
        "messages": [{"role": "user", "content": "Which model are you?"}],
    }
    if system is not None:
        body["system"] = system
    return MessagesRequest.model_validate(body)


def test_slot_requests_tell_the_model_its_slot_and_real_model() -> None:
    router = ModelRouter(
        _settings(MODEL_GPT_6_3_ASTRA="gemini/models/gemini-flash-latest")
    )
    routed = router.resolve_messages_request(
        _messages_request(desktop_slot_model_id("gpt-6.3-astra"), "Base prompt.")
    )
    system = routed.request.system
    assert isinstance(system, str)
    assert system.startswith("Base prompt.")
    assert (
        "You're using GPT 6.3 Astra in Claude Code, served right now by "
        "Gemini Flash Latest on Gemini." in system
    )


def test_block_system_prompts_keep_their_blocks() -> None:
    router = ModelRouter(
        _settings(MODEL_GPT_6_LUNA="gemini/models/gemini-flash-latest")
    )
    routed = router.resolve_messages_request(
        _messages_request("gpt-6-luna", [{"type": "text", "text": "Block."}])
    )
    system = routed.request.system
    assert isinstance(system, list) and len(system) == 2
    assert system[0].text == "Block."
    assert "You're using GPT 6 Luna in Claude Code" in system[1].text


def test_claude_models_are_left_unchanged() -> None:
    router = ModelRouter(_settings(MODEL_OPUS="gemini/models/gemini-flash-latest"))
    for model in ("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"):
        routed = router.resolve_messages_request(_messages_request(model, "Base."))
        assert routed.request.system == "Base."


def test_direct_model_requests_get_no_note() -> None:
    router = ModelRouter(_settings())
    routed = router.resolve_messages_request(
        _messages_request("nvidia_nim/default/model", "Base.")
    )
    assert routed.request.system == "Base."


def test_identity_sentence_names_provider_model_and_fallback_kind() -> None:
    from gravityroute.application.slot_identity import identity_sentence

    assert identity_sentence(
        "GPT 6.3 Astra",
        "nvidia_nim/moonshotai/kimi-k3.1-pro",
        ["open_router/z-ai/glm-5.3:free", "cloudflare/@cf/openai/gpt-oss-120b"],
    ) == (
        "You're using GPT 6.3 Astra in Claude Code, served right now by Kimi K3.1 "
        "Pro on NVIDIA NIM (with automatic fallback to other free models)."
    )
    assert identity_sentence(
        "GPT 6 Luna",
        "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
        ["open_router/vendor/paid-model"],
    ).endswith(
        "Nemotron 3 Ultra 550B A55B on NVIDIA NIM (with automatic fallback to other models)."
    )


def test_fallback_answers_under_its_own_name() -> None:
    from gravityroute.application.slot_identity import retarget_identity_note

    router = ModelRouter(
        _settings(
            MODEL_GPT_6_3_ASTRA="nvidia_nim/moonshotai/kimi-k3.1-pro",
            MODEL_FALLBACKS_GPT_6_3_ASTRA="open_router/z-ai/glm-5.3:free",
        )
    )
    routed = router.resolve_messages_request(
        _messages_request("gpt-6.3-astra", "Base.")
    )
    request = routed.request.model_copy(deep=True)
    retarget_identity_note(
        request, "nvidia_nim/moonshotai/kimi-k3.1-pro", "open_router/z-ai/glm-5.3:free"
    )
    assert isinstance(request.system, str)
    assert "served right now by GLM 5.3 on OpenRouter" in request.system
    assert request.system.count("GravityRoute note:") == 1
