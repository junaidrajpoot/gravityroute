"""Named model slots that Antigravity can select and GravityRoute maps to real models.

Antigravity asks for a slot by id (``gr-pro``); older names (``claude-opus-5-6``,
``gpt-6-astra``) still reach the same slots.
Each slot owns three settings: the provider/model it maps to, its reasoning
preference and, optionally, its own fallback chain (otherwise the global one).
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ModelSlot:
    key: str
    label: str
    # Substring of the requested model name (lowercase, dots as dashes).
    match: str
    # Model id advertised to Anthropic-style clients.
    client_id: str | None = None
    # Slots chosen by request content (images) rather than by model name.
    by_name: bool = True
    # What the slot is meant for, shown beside it in the browser.
    purpose: str = ""

    @property
    def public_id(self) -> str:
        """The id Antigravity sees, such as ``gr-flash-lite``."""
        return f"gr-{self.label.lower().replace(' ', '-')}"

    @property
    def model_field(self) -> str:
        return f"model_{self.key}"

    @property
    def reasoning_field(self) -> str:
        return f"reasoning_{self.key}"

    @property
    def fallbacks_field(self) -> str:
        return f"model_fallbacks_{self.key}"

    @property
    def model_env(self) -> str:
        return self.model_field.upper()

    @property
    def reasoning_env(self) -> str:
        return self.reasoning_field.upper()

    @property
    def fallbacks_env(self) -> str:
        return self.fallbacks_field.upper()


# Order is matching order: the first slot whose ``match`` occurs wins. The keys
# are saved setting names (MODEL_OPUS, ...), so they stay as they are.
CLAUDE_SLOTS = (
    ModelSlot(
        "fable", "Architect", "fable", purpose="System design and hard problems."
    ),
    ModelSlot(
        "opus", "Pro", "opus", purpose="Your strongest model for demanding work."
    ),
    ModelSlot(
        "haiku",
        "Flash Lite",
        "haiku",
        purpose="Titles, summaries and other quick jobs.",
    ),
    ModelSlot(
        "sonnet",
        "Flash",
        "sonnet",
        purpose="Everyday coding, and Antigravity's helpers.",
    ),
)
GPT_SLOTS = (
    ModelSlot(
        "gpt_6_3_astra",
        "Planner",
        "gpt-6-3-astra",
        "gpt-6.3-astra",
        purpose="Breaks a big task into steps.",
    ),
    ModelSlot(
        "gpt_6_2_astra",
        "Builder",
        "gpt-6-2-astra",
        "gpt-6.2-astra",
        purpose="Long build sessions with many edits.",
    ),
    ModelSlot(
        "gpt_6_astra",
        "Coder",
        "gpt-6-astra",
        "gpt-6-astra",
        purpose="A second coding model to compare with.",
    ),
    ModelSlot(
        "gpt_6_luna",
        "Long Context",
        "gpt-6-luna",
        "gpt-6-luna",
        purpose="Large codebases and long documents.",
    ),
)
# Requests whose newest message carries an image go here when it is set.
VISION_SLOT = ModelSlot(
    "vision",
    "Vision",
    "",
    by_name=False,
    purpose="Takes over when your newest message has an image.",
)
MODEL_SLOTS = (*CLAUDE_SLOTS, *GPT_SLOTS, VISION_SLOT)
# The order people see: Antigravity's own tiers first, then the specialists.
DISPLAY_SLOTS = tuple(
    next(slot for slot in MODEL_SLOTS if slot.key == key)
    for key in (
        "opus",
        "sonnet",
        "haiku",
        "fable",
        "gpt_6_3_astra",
        "gpt_6_2_astra",
        "gpt_6_astra",
        "gpt_6_luna",
        "vision",
    )
)

SLOT_MODEL_ENVS = tuple(slot.model_env for slot in MODEL_SLOTS)
SLOT_FALLBACK_ENVS = tuple(slot.fallbacks_env for slot in MODEL_SLOTS)


def normalize_requested_model(model_name: str) -> str:
    return model_name.lower().replace(".", "-").replace("_", "-")


def match_model_slot(model_name: str) -> ModelSlot | None:
    normalized = normalize_requested_model(model_name)
    for slot in MODEL_SLOTS:
        if slot.by_name and slot.public_id == normalized:
            return slot
    return next(
        (slot for slot in MODEL_SLOTS if slot.by_name and slot.match in normalized),
        None,
    )
