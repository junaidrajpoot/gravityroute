"""Pick a model and fallback chain for every slot from the models on offer.

Works from whatever providers the user configured: each slot has a role
(planning, coding, quick tasks, huge context, images); each role ranks model
families by how well they suit it. Chains alternate providers so one outage or
rate limit cannot stop a job, keep big-context models before small ones, and
end with last-resort providers. Pure: callers supply the models and, if they
probed them, which ones failed.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from gravityroute.core.json_types import JsonObject
from gravityroute.core.model_capabilities import ModelInputModality


class Role(StrEnum):
    PLANNER = "planner"
    CODER = "coder"
    FAST = "fast"
    LONG = "long"
    VISION = "vision"


class Health(StrEnum):
    OK = "ok"
    BUSY = "busy"  # Answered, but slowly; kept, but tried later.
    REFUSED = "refused"  # No answer (rate limited, overloaded): backup only.
    BROKEN = "broken"  # Not found, rejected or unauthorized; never picked.


@dataclass(frozen=True, slots=True)
class OfferedModel:
    ref: str  # provider/model
    context_window: int | None = None
    accepts_images: bool | None = None
    free: bool | None = None

    @property
    def provider(self) -> str:
        return self.ref.partition("/")[0]

    @property
    def name(self) -> str:
        return self.ref.partition("/")[2].casefold()


@dataclass(frozen=True, slots=True)
class SlotSpec:
    label: str
    model_env: str
    reasoning_env: str
    fallbacks_env: str
    role: Role
    effort: str
    # Slots sharing a role start at different models to spread rate limits.
    spread: int = 0


SLOTS = (
    SlotSpec("Default", "MODEL", "", "MODEL_FALLBACKS", Role.PLANNER, "", 0),
    SlotSpec(
        "Pro",
        "MODEL_OPUS",
        "REASONING_OPUS",
        "MODEL_FALLBACKS_OPUS",
        Role.PLANNER,
        "low",
        0,
    ),
    SlotSpec(
        "Architect",
        "MODEL_FABLE",
        "REASONING_FABLE",
        "MODEL_FALLBACKS_FABLE",
        Role.PLANNER,
        "low",
        1,
    ),
    SlotSpec(
        "Flash",
        "MODEL_SONNET",
        "REASONING_SONNET",
        "MODEL_FALLBACKS_SONNET",
        Role.CODER,
        "low",
        0,
    ),
    SlotSpec(
        "Flash Lite",
        "MODEL_HAIKU",
        "REASONING_HAIKU",
        "MODEL_FALLBACKS_HAIKU",
        Role.FAST,
        "off",
        0,
    ),
    SlotSpec(
        "Planner",
        "MODEL_GPT_6_3_ASTRA",
        "REASONING_GPT_6_3_ASTRA",
        "MODEL_FALLBACKS_GPT_6_3_ASTRA",
        Role.PLANNER,
        "low",
        1,
    ),
    SlotSpec(
        "Builder",
        "MODEL_GPT_6_2_ASTRA",
        "REASONING_GPT_6_2_ASTRA",
        "MODEL_FALLBACKS_GPT_6_2_ASTRA",
        Role.CODER,
        "low",
        1,
    ),
    SlotSpec(
        "Coder",
        "MODEL_GPT_6_ASTRA",
        "REASONING_GPT_6_ASTRA",
        "MODEL_FALLBACKS_GPT_6_ASTRA",
        Role.CODER,
        "low",
        2,
    ),
    SlotSpec(
        "Long Context",
        "MODEL_GPT_6_LUNA",
        "REASONING_GPT_6_LUNA",
        "MODEL_FALLBACKS_GPT_6_LUNA",
        Role.LONG,
        "low",
        0,
    ),
    SlotSpec(
        "Vision",
        "MODEL_VISION",
        "REASONING_VISION",
        "MODEL_FALLBACKS_VISION",
        Role.VISION,
        "off",
        0,
    ),
)

# Best first. Patterns match the model part of provider/model, case-insensitive.
_ROLE_FAMILIES: Mapping[Role, tuple[str, ...]] = {
    Role.PLANNER: (
        r"nemotron-3-ultra",
        r"gemini-4-hydrogen",
        r"kimi-k3",
        r"glm-5(\.\d+)?(?!-flash)",
        r"intellect-4",
        r"deepseek-v4(?!.*flash)",
        r"qwen4(?!.*a3b)",
        r"gemini-(flash|pro)-latest|gemini-helium|gemini-3\.\d-flash(?!-lite)",
        r"step-5",
        r"gpt-oss-120b",
        r"glm-5.*flash|deepseek-v4.*flash",
        r"qwen4",
        r"llama-3\.3-70b|llama-4",
    ),
    Role.CODER: (
        r"glm-5",
        r"gemini-4-hydrogen",
        r"gemini-helium",
        r"qwen.*coder|devstral|codestral",
        r"kimi-k3",
        r"qwen4",
        r"deepseek-v4",
        r"nemotron-3-ultra",
        r"intellect-4",
        r"gemini-(flash)-latest|gemini-3\.\d-flash(?!-lite)",
        r"minimax-m3",
        r"gpt-oss-120b",
        r"glm-4\.\d",
        r"nemotron-3\.5-lightning",
        r"llama-3\.3-70b|llama-4",
    ),
    Role.FAST: (
        r"nemotron-3\.5-lightning|lightning",
        r"minimax-m3.*flash",
        r"flash-lite",
        r"glm-.*flash",
        r"qwen4.*a3b|qwen3\.\d+-flash",
        r"gpt-oss-20b",
        r"gemma-4",
        r"gemini-flash-latest",
        r"llama-3\.3-70b",
        r"gpt-oss-120b",
    ),
    Role.LONG: (
        r"gemini-4-hydrogen",
        r"nemotron-3-ultra",
        r"gemini-helium",
        r"intellect-4",
        r"glm-5",
        r"gemini-(flash|pro)-latest|gemini-3\.\d-flash(?!-lite)",
        r"nemotron-3\.5",
        r"kimi-k3",
        r"deepseek-v4",
    ),
    Role.VISION: (
        r"nemotron-3\.5-super-vl|super-vl",
        r"gemma-4-31b",
        r"nemotron-3-nano-omni|omni",
        r"gemini-4-hydrogen|gemini-helium|gemini-flash-latest|gemini-3\.\d-flash(?!-lite)",
        r"llama-4-scout|vision|-vl\b",
        r"gemma-4",
        r"inkling",
    ),
}

# Listed by providers but not chat models Claude Code can drive.
_NOT_CHAT = re.compile(
    r"embed|guard|safety|moderation|rerank|tts|transcrib|whisper|speech|audio-|"
    r"image(?!.*vl)|nano-banana|imagen|veo|lyria|robotics|deep-research|"
    r"computer-use|\blive\b|translate|pii|decider|decision|calibration|"
    r"starcoder|bge-|clip|ocr|-tts|aqa|antigravity-preview|customtools"
)

# They answer a tiny test but reject every real Claude Code request: CLOD caps
# its free models at 8,000 input tokens, less than Claude Code's own prompt.
_TOO_SMALL_FOR_CLAUDE_CODE = frozenset({"clod/clod/qwen3p5-9b"})

# Rarely all down together with the others, and small context: always last.
_LAST_RESORT_PROVIDERS = frozenset({"cloudflare"})
# Generous free tiers first when families rank the same.
_PROVIDER_ORDER = {"nvidia_nim": 0, "open_router": 1, "gemini": 2}
_BIG_CONTEXT = 256_000
_LONG_CONTEXT = 900_000
_CHAIN_LENGTH = 4


@dataclass(frozen=True, slots=True)
class SlotPlan:
    slot: SlotSpec
    model: str | None
    fallbacks: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Recommendation:
    slots: tuple[SlotPlan, ...]
    values: JsonObject
    providers: tuple[str, ...]
    skipped: dict[str, str] = field(default_factory=dict)

    def refs(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for plan in self.slots:
            for ref in (plan.model, *plan.fallbacks):
                if ref:
                    seen.setdefault(ref)
        return tuple(seen)


def _newest_first(name: str) -> tuple[int, ...]:
    """Prefer "-latest" aliases, then higher version numbers."""
    if "latest" in name:
        return (-10_000,)
    numbers: list[str] = re.findall(r"\d+", name)
    return tuple(-int(number) for number in numbers[:3])


def _family_rank(model: OfferedModel, role: Role) -> int | None:
    for index, pattern in enumerate(_ROLE_FAMILIES[role]):
        if re.search(pattern, model.name):
            return index
    return None


def _usable(model: OfferedModel, role: Role) -> bool:
    if _NOT_CHAT.search(model.name) or model.ref in _TOO_SMALL_FOR_CLAUDE_CODE:
        return False
    if role is Role.VISION and model.accepts_images is False:
        return False
    return not (role is Role.LONG and (model.context_window or 0) < _LONG_CONTEXT)


def ranked_for(
    role: Role, models: Iterable[OfferedModel], health: Mapping[str, Health]
) -> list[OfferedModel]:
    """Usable models for a role, best first; unknown families after known ones."""
    scored: list[tuple[tuple[object, ...], OfferedModel]] = []
    for model in models:
        state = health.get(model.ref, Health.OK)
        if state is Health.BROKEN or not _usable(model, role):
            continue
        family = _family_rank(model, role)
        if role is Role.VISION and family is None and not model.accepts_images:
            continue
        context = model.context_window or 0
        scored.append(
            (
                (
                    model.provider in _LAST_RESORT_PROVIDERS,
                    context and context < _BIG_CONTEXT,
                    # A model that did not answer its test, then one that
                    # answered slowly, moves behind ones that answered
                    # quickly; both can still be fallbacks.
                    state is Health.REFUSED,
                    state is Health.BUSY,
                    family is None,
                    family if family is not None else 0,
                    model.free is False,
                    _PROVIDER_ORDER.get(model.provider, 3),
                    _newest_first(model.name),
                    -context,
                    model.ref,
                ),
                model,
            )
        )
    return [model for _key, model in sorted(scored, key=lambda item: item[0])]


def _known_anywhere(model: OfferedModel) -> bool:
    return any(_family_rank(model, role) is not None for role in Role)


def _pick_varied(
    candidates: list[OfferedModel], chosen: list[OfferedModel], limit: int
) -> None:
    """Append from candidates, preferring providers the chain has not used."""
    window = _CHAIN_LENGTH * 2  # Do not reach far down the ranking for variety.
    while candidates and len(chosen) < limit:
        used = {m.provider for m in chosen}
        top = candidates[:window]
        pick = next(
            (m for m in top if m.provider not in used),
            next((m for m in top if m.provider != chosen[-1].provider), candidates[0]),
        )
        chosen.append(pick)
        candidates.remove(pick)


# Small models answer a quick test fast but can reason for minutes on real
# work, so they never lead a planning, coding or long-context slot.
_SMALL = re.compile(r"nano|mini(?!max)|tiny|lite|lightning|-[1-9]b\b|-[1-3]\db\b|-a3b")
_CAPABLE_ROLES = frozenset({Role.PLANNER, Role.CODER, Role.LONG})


def _lead(
    role: Role,
    quick: list[OfferedModel],
    slow: list[OfferedModel],
    refused: list[OfferedModel],
    spread: int,
) -> OfferedModel:
    """Pick a slot's first model: quick before slow, but capable before small.

    A model that did not answer its test leads only when no model answered.

    Slots sharing a role spread over the best group only, so a slow model
    never leads while a quick capable one is available.
    """
    if role in _CAPABLE_ROLES:
        groups = [
            [m for m in quick if _fits_role(m, role)],
            [m for m in slow if _fits_role(m, role)],
            [m for m in quick if not _SMALL.search(m.name)],
            [m for m in slow if not _SMALL.search(m.name)],
        ]
    else:
        groups: list[list[OfferedModel]] = []
    groups += [quick, slow, refused]
    best = next(group for group in groups if group)
    return best[spread % len(best)]


def _fits_role(model: OfferedModel, role: Role) -> bool:
    return _family_rank(model, role) is not None and not _SMALL.search(model.name)


def _chain(
    ranked: Sequence[OfferedModel],
    spread: int,
    last_resorts: Sequence[OfferedModel],
    role: Role,
    health: Mapping[str, Health],
) -> tuple[str | None, tuple[str, ...]]:
    if not ranked:
        return None, ()
    known = [m for m in ranked if m.provider not in _LAST_RESORT_PROVIDERS]
    pool = known or list(ranked)
    # One model per family per provider: two Gemini Flash versions in a row
    # share the same quota and fail together.
    seen: set[tuple[str, int | None, str]] = set()
    distinct: list[OfferedModel] = []
    for model in pool:
        family = _family_rank(model, role)
        key = (model.provider, family, "" if family is not None else model.ref)
        if key not in seen:
            seen.add(key)
            distinct.append(model)
    # Models no role knows only fill in when known ones run out.
    recognised = [m for m in distinct if _known_anywhere(m)]
    pool = recognised if len(recognised) > _CHAIN_LENGTH else distinct
    quick = [m for m in pool if health.get(m.ref, Health.OK) is Health.OK]
    refused = [m for m in pool if health.get(m.ref) is Health.REFUSED]
    slow = [m for m in pool if m not in quick and m not in refused]
    primary = _lead(role, quick, slow, refused, spread)
    chosen = [primary]
    # Quick, working models first (from any role), slow ones after them.
    _pick_varied([m for m in quick if m is not primary], chosen, _CHAIN_LENGTH + 1)
    _pick_varied([m for m in slow if m is not primary], chosen, _CHAIN_LENGTH + 1)
    _pick_varied([m for m in refused if m is not primary], chosen, _CHAIN_LENGTH + 1)
    fallbacks = [m.ref for m in chosen[1:]]
    for model in last_resorts:
        if model.ref not in fallbacks and model.ref != primary.ref:
            fallbacks.append(model.ref)
            break
    return primary.ref, tuple(fallbacks)


def recommend(
    models: Iterable[OfferedModel], health: Mapping[str, Health] | None = None
) -> Recommendation:
    offered = [m for m in models if "/" in m.ref]
    health = health or {}
    plans: list[SlotPlan] = []
    values: JsonObject = {}
    for slot in SLOTS:
        ranked = ranked_for(slot.role, offered, health)
        last = (
            []
            if slot.role in {Role.LONG, Role.VISION}
            else [m for m in ranked if m.provider in _LAST_RESORT_PROVIDERS]
        )
        model, fallbacks = _chain(ranked, slot.spread, last, slot.role, health)
        plans.append(SlotPlan(slot, model, fallbacks))
        if model is None:
            continue
        values[slot.model_env] = model
        if slot.reasoning_env:
            values[slot.reasoning_env] = slot.effort
        values[slot.fallbacks_env] = [
            {"model": ref, "reasoning": "inherit", "api_key_number": 1}
            for ref in fallbacks
        ]
    if values:
        values.update(
            {
                "MODEL_STALL_TIMEOUT_SECONDS": 20,
                "MODEL_THINKING_TIMEOUT_SECONDS": 90,
                "MODEL_FALLBACK_COOLDOWN_SECONDS": 60,
                "MODEL_FALLBACK_RETRY_ROUNDS": 3,
            }
        )
    providers = tuple(sorted({m.provider for m in offered}))
    skipped = {
        ref: str(state) for ref, state in health.items() if state is not Health.OK
    }
    return Recommendation(tuple(plans), values, providers, skipped)


def offered_from_infos(infos: Iterable[object]) -> list[OfferedModel]:
    """Adapt discovered model records (provider-prefixed) to OfferedModel."""
    offered: list[OfferedModel] = []
    for info in infos:
        ref = getattr(info, "model_id", None)
        if not isinstance(ref, str) or "/" not in ref:
            continue
        modalities = getattr(info, "input_modalities", None)
        offered.append(
            OfferedModel(
                ref=ref,
                context_window=getattr(info, "context_window_tokens", None),
                accepts_images=(
                    None
                    if modalities is None
                    else ModelInputModality.IMAGE in modalities
                ),
                free=getattr(info, "free", None),
            )
        )
    return offered
