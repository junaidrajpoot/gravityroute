"""Admin configuration manifest."""

from gravityroute.config.model_slots import DISPLAY_SLOTS, VISION_SLOT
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
        "Slots",
        "Each slot you map becomes one entry in Antigravity.",
    ),
    ConfigSectionSpec(
        "runtime",
        "Server",
        "Address, access token, limits and timeouts.",
    ),
    ConfigSectionSpec(
        "web_tools",
        "Web tools",
        "Whether models may search and read the web through this computer.",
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
        "Default model",
        "models",
        "model",
        description="Answers whenever nothing else is mapped.",
    ),
    *(
        ConfigFieldSpec(
            slot.model_env,
            f"{slot.label} model",
            "models",
            "optional_model",
            description=f"{slot.purpose} None leaves it out of Antigravity.",
        )
        for slot in DISPLAY_SLOTS
        if slot.by_name
    ),
    ConfigFieldSpec(
        VISION_SLOT.model_env,
        "Vision model",
        "models",
        "optional_model",
        description=(
            f"{VISION_SLOT.purpose} Pick one that accepts images. None sends images "
            "to the model you selected."
        ),
    ),
    ConfigFieldSpec(
        "MODEL_FALLBACKS",
        "Shared backups",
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
            f"{slot.label} backups",
            "models",
            "model_list",
            options=_reasoning_options(FALLBACK_REASONING_PREFERENCES),
            description=(
                f"Tried in order when the {slot.label} model fails. Leave empty to use "
                "the shared backups."
            ),
        )
        for slot in DISPLAY_SLOTS
    ),
    ConfigFieldSpec(
        "MODEL_FALLBACK_RETRY_ROUNDS",
        "Extra rounds",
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
        "Switch when silent for (seconds)",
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
        "Switch when only thinking for (seconds)",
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
        "Rest a failed model for (seconds)",
        "models",
        "number",
        description=(
            "A model that just failed is tried last for this long, so later requests "
            "go straight to a working fallback. 0 disables."
        ),
    ),
    ConfigFieldSpec(
        "ANTIGRAVITY_ALL_MODELS",
        "List every provider model",
        "models",
        "boolean",
        description=(
            "Antigravity lists the Default Model and each slot you mapped. Turn "
            "this on to add every model your providers offer as well."
        ),
    ),
    ConfigFieldSpec(
        "ANTIGRAVITY_CONTEXT_WINDOW",
        "Largest context window",
        "models",
        "select",
        options=(
            ConfigOptionSpec("1000000", "1M tokens"),
            ConfigOptionSpec("400000", "400K tokens"),
            ConfigOptionSpec("200000", "200K tokens"),
        ),
        description=(
            "The most context Antigravity may use. Models that report a smaller "
            "window keep their own limit; models that report none get 200K."
        ),
    ),
    ConfigFieldSpec(
        "REASONING_POLICY",
        "Default effort",
        "models",
        "select",
        options=_reasoning_options(ROOT_REASONING_PREFERENCES),
        description=(
            "Slots set to Inherit use this. From client lets Antigravity decide."
        ),
    ),
    *(
        ConfigFieldSpec(
            slot.reasoning_env,
            f"{slot.label} effort",
            "models",
            "select",
            options=_reasoning_options(ROUTE_REASONING_PREFERENCES),
        )
        for slot in DISPLAY_SLOTS
    ),
    ConfigFieldSpec(
        "PROXY_AUTH_ENABLED",
        "Require the access token",
        "runtime",
        "boolean",
        restart_required=True,
        description="Turn away requests that do not carry the access token.",
    ),
    ConfigFieldSpec(
        "ANTHROPIC_AUTH_TOKEN",
        "Access token",
        "runtime",
        "secret",
        secret=True,
        restart_required=True,
        description=(
            "Antigravity uses this token to reach GravityRoute. It is kept even while "
            "the token is not required."
        ),
    ),
    ConfigFieldSpec(
        "PROVIDER_RATE_LIMIT",
        "Requests per window",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_RATE_WINDOW",
        "Window length (seconds)",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_MAX_CONCURRENCY",
        "Requests at once, per provider",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "PROVIDER_MAX_ATTEMPTS",
        "Tries per model",
        "runtime",
        "number",
        description=(
            "Total tries per model for one request, including the first. Retries, "
            "mid-stream continuations, and model discovery all count against it."
        ),
    ),
    ConfigFieldSpec(
        "HTTP_READ_TIMEOUT",
        "Read timeout (seconds)",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HTTP_WRITE_TIMEOUT",
        "Write timeout (seconds)",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HTTP_CONNECT_TIMEOUT",
        "Connect timeout (seconds)",
        "runtime",
        "number",
    ),
    ConfigFieldSpec(
        "HOST",
        "Host",
        "runtime",
        restart_required=True,
    ),
    ConfigFieldSpec(
        "PORT",
        "Port",
        "runtime",
        "number",
        restart_required=True,
    ),
    ConfigFieldSpec(
        "GR_OPEN_BROWSER",
        "Open this page at startup",
        "runtime",
        "boolean",
        description="Opens your browser once the server is ready.",
    ),
    ConfigFieldSpec(
        "ENABLE_WEB_SERVER_TOOLS",
        "Web Server Tools",
        "web_tools",
        "boolean",
        description=(
            "Let clients use web search through GravityRoute and allow forced local web "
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
