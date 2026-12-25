"""Admin configuration manifest."""

from gravityroute.config.model_slots import GPT_SLOTS, MODEL_SLOTS, VISION_SLOT
from gravityroute.config.provider_catalog import PROVIDER_CATALOG
from gravityroute.config.reasoning import (
    FALLBACK_REASONING_PREFERENCES,
    ROOT_REASONING_PREFERENCES,
    ROUTE_REASONING_PREFERENCES,
    ReasoningPreference,
)

from .provider_manifest import provider_field_specs
from .specs import ConfigFieldSpec, ConfigOptionSpec, ConfigSectionSpec


def _reasoning_options(
    preferences: tuple[ReasoningPreference, ...],
) -> tuple[ConfigOptionSpec, ...]:
    labels = {
        ReasoningPreference.INHERIT: "Inherit",
        ReasoningPreference.OFF: "Off",
        ReasoningPreference.CLIENT: "From client",
        ReasoningPreference.LOW: "Low",
        ReasoningPreference.MEDIUM: "Medium",
        ReasoningPreference.HIGH: "High",
        ReasoningPreference.XHIGH: "X-High",
        ReasoningPreference.MAX: "Max",
    }
    return tuple(
        ConfigOptionSpec(preference.value, labels[preference])
        for preference in preferences
    )


SECTIONS: tuple[ConfigSectionSpec, ...] = (
    ConfigSectionSpec(
        "providers",
        "Providers",
        "Provider keys, local endpoints, and proxy settings.",
    ),
    ConfigSectionSpec(
        "models",
        "Model Routing",
        "Choose a model and effort together. Tier overrides can inherit the defaults.",
    ),
    ConfigSectionSpec(
        "runtime",
        "Runtime",
        "Server API token, rate limits, timeouts, and process settings.",
    ),
    ConfigSectionSpec(
        "web_tools",
        "Web Tools",
        "Local Anthropic web_search and web_fetch behavior.",
    ),
    ConfigSectionSpec(
        "diagnostics",
        "Diagnostics",
        "Logging and debugging flags.",
        advanced=True,
    ),
    ConfigSectionSpec(
        "smoke",
        "Smoke Tests",
        "Optional live smoke-test model overrides.",
        advanced=True,
    ),
)


_NON_PROVIDER_FIELDS: tuple[ConfigFieldSpec, ...] = (
    ConfigFieldSpec(
        "MODEL",
        "Default Model",
        "models",
        "model",
        description="Provider/model used when no tier-specific override applies.",
    ),
    ConfigFieldSpec(
        "MODEL_FABLE",
        "Fable Override",
        "models",
        "optional_model",
        description="Select None to use the Default Model for Fable requests.",
    ),
    ConfigFieldSpec(
        "MODEL_OPUS",
        "Opus Override",
        "models",
        "optional_model",
        description="Select None to use the Default Model for Opus requests.",
    ),
    ConfigFieldSpec(
        "MODEL_SONNET",
        "Sonnet Override",
        "models",
        "optional_model",
        description="Select None to use the Default Model for Sonnet requests.",
    ),
    ConfigFieldSpec(
        "MODEL_HAIKU",
        "Haiku Override",
        "models",
        "optional_model",
        description="Select None to use the Default Model for Haiku requests.",
    ),
    *(
        ConfigFieldSpec(
            slot.model_env,
            f"{slot.label} Override",
            "models",
            "optional_model",
            description=(
                f"Claude Code can pick {slot.client_id} in /model. Map it to any "
                "provider model; select None to use the Default Model."
            ),
        )
        for slot in GPT_SLOTS
    ),
    ConfigFieldSpec(
        VISION_SLOT.model_env,
        "Vision Model (images)",
        "models",
        "optional_model",
        description=(
            "When the newest message includes an image (a screenshot or a rendered "
            "frame), that request goes to this model instead, then to its own "
            "fallbacks and the original model. Pick a model that accepts images. "
            "None sends images to the selected model as usual."
        ),
    ),
    ConfigFieldSpec(
        "MODEL_FALLBACKS",
        "Fallback Models",
        "models",
        "model_list",
        options=_reasoning_options(FALLBACK_REASONING_PREFERENCES),
        description=(
            "Tried in order when the selected provider/model fails before output "
            "starts. Applies to every client. One request may reach multiple "
            "providers and consume usage at each. Native Anthropic Messages requests "
            "use only other Anthropic models as fallbacks."
        ),
    ),
    *(
        ConfigFieldSpec(
            slot.fallbacks_env,
            f"{slot.label} Fallback Models",
            "models",
            "model_list",
            options=_reasoning_options(FALLBACK_REASONING_PREFERENCES),
            description=(
                f"Own fallback chain for {slot.label} requests. Leave empty to use "
                "Fallback Models."
            ),
        )
        for slot in MODEL_SLOTS
    ),
    ConfigFieldSpec(
        "MODEL_FALLBACK_RETRY_ROUNDS",
        "Fallback Retry Rounds",
        "models",
        "number",
        description=(
            "When every model in the chain fails with a temporary error (rate "
            "limit, overload, timeout) before any output, wait 5s, 15s, 30s... and "
            "run the whole chain again this many times. Keeps long jobs alive."
        ),
    ),
    ConfigFieldSpec(
        "MODEL_STALL_TIMEOUT_SECONDS",
        "Stalled Model Timeout (seconds)",
        "models",
        "number",
        description=(
            "If a model sends nothing for this long, the next model in the chain "
            "takes over and the stalled one cools down. Long prompts get 15 extra "
            "seconds per 100K tokens. The last model in a chain is never cut off. "
            "0 disables."
        ),
    ),
    ConfigFieldSpec(
        "MODEL_THINKING_TIMEOUT_SECONDS",
        "Thinking Time Limit (seconds)",
        "models",
        "number",
        description=(
            "If a model is still only thinking this long after it started (no "
            "answer or tool call yet), the next model in the chain continues the "
            "reply from where it got to, and the slow one cools down. The last "
            "model in a chain is never cut off. 0 disables."
        ),
    ),
    ConfigFieldSpec(
        "MODEL_FALLBACK_COOLDOWN_SECONDS",
        "Failed Model Cooldown (seconds)",
        "models",
        "number",
        description=(
            "A model that just failed is tried last for this long, so later requests "
            "go straight to a working fallback. 0 disables."
        ),
    ),
    ConfigFieldSpec(
        "CLAUDE_SETTINGS_CONTEXT",
        "Apply Context Window to Claude Desktop",
        "models",
        "boolean",
        restart_required=True,
        description=(
            "Write the context window into ~/.claude/settings.json so Claude "
            "Desktop shows 1M for the GPT slots and gateway models. Values you "
            "set yourself are never overwritten; turning this off removes only "
            "what GravityRoute wrote. It also applies to plain claude sessions."
        ),
    ),
    ConfigFieldSpec(
        "CLAUDE_CONTEXT_WINDOW",
        "Claude Code Context Window",
        "models",
        "select",
        restart_required=True,
        options=(
            ConfigOptionSpec("1000000", "1M tokens"),
            ConfigOptionSpec("400000", "400K tokens"),
            ConfigOptionSpec("200000", "200K tokens"),
        ),
        description=(
            "The context window Claude Code shows, for the CLI, IDE extensions and "
            "the Desktop app. It auto-compacts at 90% of it (900K on 1M), leaving "
            "room before the model's limit. Pick less than 1M only if your models "
            "reject long prompts."
        ),
    ),
    ConfigFieldSpec(
        "REASONING_POLICY",
        "Default Effort",
        "models",
        "select",
        options=_reasoning_options(ROOT_REASONING_PREFERENCES),
        description=(
            "Used by inherited routes and direct provider/model requests. From client "
            "preserves CLI effort. Native Anthropic primary requests use client "
            "thinking controls."
        ),
    ),
    ConfigFieldSpec(
        "REASONING_FABLE",
        "Fable Effort",
        "models",
        "select",
        options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
    ),
    ConfigFieldSpec(
        "REASONING_OPUS",
        "Opus Effort",
        "models",
        "select",
        options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
    ),
    ConfigFieldSpec(
        "REASONING_SONNET",
        "Sonnet Effort",
        "models",
        "select",
        options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
    ),
    ConfigFieldSpec(
        "REASONING_HAIKU",
        "Haiku Effort",
        "models",
        "select",
        options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
    ),
    *(
        ConfigFieldSpec(
            slot.reasoning_env,
            f"{slot.label} Effort",
            "models",
            "select",
            options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
        )
        for slot in GPT_SLOTS
    ),
    ConfigFieldSpec(
        VISION_SLOT.reasoning_env,
        "Vision Effort",
        "models",
        "select",
        options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
    ),
    ConfigFieldSpec(
        "PROXY_AUTH_ENABLED",
        "Require API Authentication",
        "runtime",
        "boolean",
        restart_required=True,
        description="Require the retained API/CLI token on GravityRoute API routes.",
    ),
    ConfigFieldSpec(
        "ANTHROPIC_AUTH_TOKEN",
        "API/CLI Auth Token",
        "runtime",
        "secret",
        secret=True,
        restart_required=True,
        description=(
            "Retained non-empty token passed to every harness. Authentication can be "
            "disabled without clearing it."
        ),
    ),
    ConfigFieldSpec(
        "PROVIDER_RATE_LIMIT",
        "Provider Rate Limit",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_RATE_WINDOW",
        "Provider Rate Window",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_MAX_CONCURRENCY",
        "Provider Max Concurrency",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_MAX_ATTEMPTS",
        "Provider Max Attempts",
        "runtime",
        "number",
        description=(
            "Total tries per model for one request, including the first. Retries, "
            "mid-stream continuations, and model discovery all count against it."
        ),
    ),
    ConfigFieldSpec(
        "HTTP_READ_TIMEOUT",
        "HTTP Read Timeout",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HTTP_WRITE_TIMEOUT",
        "HTTP Write Timeout",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HTTP_CONNECT_TIMEOUT",
        "HTTP Connect Timeout",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HOST",
        "Server Host",
        "runtime",
        restart_required=True,
    ),
    ConfigFieldSpec(
        "PORT",
        "Server Port",
        "runtime",
        "number",
        restart_required=True,
    ),
    ConfigFieldSpec(
        "GR_OPEN_BROWSER",
        "Open Admin on Startup",
        "runtime",
        "boolean",
        description="Open the Admin UI after the next gr-server launch becomes healthy.",
    ),
    ConfigFieldSpec(
        "ENABLE_WEB_SERVER_TOOLS",
        "Web Server Tools",
        "web_tools",
        "boolean",
        description=(
            "Let Claude Code use WebSearch through GravityRoute and allow forced local web "
            "tools. Disable to prevent local web access."
        ),
    ),
    ConfigFieldSpec(
        "WEB_FETCH_ALLOWED_SCHEMES",
        "Allowed Web Fetch Schemes",
        "web_tools",
    ),
    ConfigFieldSpec(
        "WEB_FETCH_ALLOW_PRIVATE_NETWORKS",
        "Allow Private Networks",
        "web_tools",
        "boolean",
    ),
    ConfigFieldSpec(
        "LOG_LEVEL",
        "Log Level",
        "diagnostics",
        "select",
        options=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        advanced=True,
        restart_required=True,
    ),
    ConfigFieldSpec(
        "LOG_RAW_API_PAYLOADS",
        "Log Raw API Payloads",
        "diagnostics",
        "boolean",
        advanced=True,
        restart_required=True,
    ),
    ConfigFieldSpec(
        "LOG_RAW_SSE_EVENTS",
        "Log Raw SSE Events",
        "diagnostics",
        "boolean",
        advanced=True,
    ),
    ConfigFieldSpec(
        "LOG_API_ERROR_TRACEBACKS",
        "Log API Error Tracebacks",
        "diagnostics",
        "boolean",
        advanced=True,
        restart_required=True,
    ),
    ConfigFieldSpec(
        "GR_SMOKE_MODEL_MISTRAL_REASONING",
        "Smoke Mistral Reasoning Model",
        "smoke",
        advanced=True,
    ),
    ConfigFieldSpec(
        "GR_SMOKE_NIM_MODELS",
        "Smoke NIM Models",
        "smoke",
        advanced=True,
    ),
    ConfigFieldSpec(
        "GR_SMOKE_NIM_EXTRA_MODELS",
        "Smoke NIM Extra Models",
        "smoke",
        advanced=True,
    ),
    ConfigFieldSpec(
        "GR_SMOKE_OPENROUTER_FREE_MODELS",
        "Smoke OpenRouter Free Models",
        "smoke",
        advanced=True,
    ),
    ConfigFieldSpec(
        "GR_SMOKE_OPENROUTER_FREE_EXTRA_MODELS",
        "Smoke OpenRouter Free Extra Models",
        "smoke",
        advanced=True,
    ),
)


def _catalog_smoke_fields() -> tuple[ConfigFieldSpec, ...]:
    return tuple(
        ConfigFieldSpec(
            key=f"GR_SMOKE_MODEL_{provider_id.upper()}",
            label=f"Smoke {descriptor.display_name} Model",
            section_id="smoke",
            advanced=True,
        )
        for provider_id, descriptor in PROVIDER_CATALOG.items()
    )


FIELDS: tuple[ConfigFieldSpec, ...] = (
    *provider_field_specs(),
    *_NON_PROVIDER_FIELDS,
    *_catalog_smoke_fields(),
)
FIELD_BY_KEY = {field.key: field for field in FIELDS}
