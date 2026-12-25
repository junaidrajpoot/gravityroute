"""Pure, validated application settings schema."""

from collections.abc import Iterator, Mapping
from functools import cache
from types import MappingProxyType
from typing import Annotated, override

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    WrapSerializer,
    field_validator,
    model_validator,
)

from .api_keys import ApiKeyList
from .constants import (
    DEFAULT_MODEL,
    HTTP_CONNECT_TIMEOUT_DEFAULT,
    PROVIDER_MAX_ATTEMPTS_DEFAULT,
)
from .custom_providers import CustomProviderDefinition, decode_custom_providers
from .model_refs import ModelFallback, ModelFallbacks
from .model_slots import MODEL_SLOTS
from .provider_catalog import (
    PROVIDER_CATALOG,
    SUPPORTED_PROVIDER_IDS,
    ProviderDescriptor,
)
from .reasoning import ReasoningPreference

DEFAULT_PORT = 8463


def _empty_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
OptionalNonEmptyString = Annotated[
    NonEmptyString | None,
    BeforeValidator(_empty_to_none),
]


def _validate_model_ref(value: str) -> str:
    provider, separator, model = value.partition("/")
    if not separator or not provider:
        raise ValueError(
            "Model must be prefixed with provider type. "
            f"Valid providers: {', '.join(SUPPORTED_PROVIDER_IDS)}. "
            "Format: provider_type/model/name"
        )
    if not model:
        raise ValueError("Model reference must include a non-empty model suffix.")
    return value


class _ReadOnlyMapping[T](Mapping[str, T]):
    """Own a copy of validated entries and expose only the mapping interface."""

    __slots__ = ("_values",)

    def __init__(self, values: Mapping[str, T]) -> None:
        self._values = dict(values)

    @override
    def __getitem__(self, key: str) -> T:
        return self._values[key]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    @override
    def __len__(self) -> int:
        return len(self._values)


def _serialize_mapping(
    values: Mapping[str, object], handler: SerializerFunctionWrapHandler
) -> object:
    return handler(dict(values))


type _FrozenMapping[T] = Annotated[
    Mapping[str, T],
    AfterValidator(_ReadOnlyMapping),
    WrapSerializer(_serialize_mapping),
]


class ProviderSettings(BaseModel):
    """One built-in provider's configured values."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        revalidate_instances="always",
    )

    api_keys: ApiKeyList = ()
    base_url: OptionalNonEmptyString = None
    proxy: OptionalNonEmptyString = None
    # Declared ProviderOption values by name: set values, else defaults.
    options: _FrozenMapping[NonEmptyString] = Field(
        default_factory=lambda: _ReadOnlyMapping[str]({})
    )


def provider_option_defaults(descriptor: ProviderDescriptor) -> dict[str, str]:
    return {
        option.name: option.default
        for option in descriptor.options
        if option.default is not None
    }


def _unset_providers() -> Mapping[str, ProviderSettings]:
    return _ReadOnlyMapping(
        {
            provider_id: ProviderSettings(options=provider_option_defaults(descriptor))
            for provider_id, descriptor in PROVIDER_CATALOG.items()
        }
    )


class Settings(BaseModel):
    """Validated application settings with no file or process I/O."""

    model_config = ConfigDict(
        frozen=True,
        validate_default=True,
        populate_by_name=True,
        extra="forbid",
        hide_input_in_errors=True,
    )

    custom_providers: Annotated[
        tuple[CustomProviderDefinition, ...], BeforeValidator(decode_custom_providers)
    ] = Field(default=(), validation_alias="GR_CUSTOM_PROVIDERS")

    # Every catalog provider, keyed by provider ID.
    providers: _FrozenMapping[ProviderSettings] = Field(
        default_factory=_unset_providers
    )

    @field_validator("providers")
    @classmethod
    def validate_providers(
        cls, providers: Mapping[str, ProviderSettings]
    ) -> Mapping[str, ProviderSettings]:
        if providers.keys() != PROVIDER_CATALOG.keys():
            raise ValueError("Expected settings for exactly the built-in providers")
        keys_by_env: dict[str, ApiKeyList] = {}
        for provider_id, descriptor in PROVIDER_CATALOG.items():
            provider = providers[provider_id]
            if provider.base_url and not descriptor.base_url_env:
                raise ValueError(f"{provider_id} has a fixed base URL")
            if key := descriptor.credential_env:
                if keys_by_env.setdefault(key, provider.api_keys) != provider.api_keys:
                    raise ValueError(
                        f"Providers sharing {key} must use the same ordered keys"
                    )
            elif provider.api_keys:
                raise ValueError(f"{provider_id} has no API key list")
            if provider.proxy and not descriptor.proxy_env:
                raise ValueError(f"{provider_id} has no configurable proxy")
            if provider.options.keys() - {option.name for option in descriptor.options}:
                raise ValueError(f"Unknown option for {provider_id}")
            for option in descriptor.options:
                if option.default is not None and option.name not in provider.options:
                    raise ValueError(f"Missing {provider_id} option {option.name}")
                value = provider.options.get(option.name)
                if option.choices and value is not None:
                    allowed = {choice for choice, _label in option.choices}
                    if value not in allowed:
                        raise ValueError(
                            f"{option.env} must be one of: {', '.join(sorted(allowed))}"
                        )
        return providers

    @property
    def provider_ids(self) -> tuple[str, ...]:
        return (
            *SUPPORTED_PROVIDER_IDS,
            *(item.provider_id for item in self.custom_providers),
        )

    def custom_provider(self, provider_id: str) -> CustomProviderDefinition | None:
        return next(
            (item for item in self.custom_providers if item.provider_id == provider_id),
            None,
        )

    @model_validator(mode="after")
    def validate_provider_references(self) -> Settings:
        ids = [item.provider_id for item in self.custom_providers]
        names = [item.display_name.casefold() for item in self.custom_providers]
        if len(ids) != len(set(ids)) or len(names) != len(set(names)):
            raise ValueError("Custom provider names and IDs must be unique")
        for field in (
            "model",
            *(slot.model_field for slot in MODEL_SLOTS),
            "model_fallbacks",
            *(slot.fallbacks_field for slot in MODEL_SLOTS),
        ):
            value: str | tuple[ModelFallback, ...] | None = getattr(self, field)
            refs = value if isinstance(value, tuple) else (value,) if value else ()
            for ref in refs:
                model_ref = ref.model if isinstance(ref, ModelFallback) else ref
                provider_id = model_ref.partition("/")[0]
                if provider_id not in self.provider_ids:
                    raise ValueError(
                        f"{field.upper()}: Invalid provider in model reference"
                    )
                if isinstance(ref, ModelFallback) and ref.api_key_number > 1:
                    definition = self.custom_provider(provider_id)
                    descriptor = PROVIDER_CATALOG.get(provider_id)
                    if definition is not None:
                        keys = definition.api_keys
                    elif descriptor is not None and descriptor.credential_env:
                        keys = self.providers[provider_id].api_keys
                    else:
                        raise ValueError(
                            f"{field.upper()}: {provider_id} has no API key list."
                        )
                    if ref.api_key_number > len(keys):
                        raise ValueError(
                            f"{field.upper()}: {ref.model} selects Key "
                            f"{ref.api_key_number}, but only {len(keys)} keys are "
                            "configured. Update the fallback selection first."
                        )
        return self

    # ==================== Model ====================
    # All Claude model requests are mapped to this single model (fallback)
    # Format: provider_type/model/name
    model: NonEmptyString = Field(
        default=DEFAULT_MODEL,
        validation_alias="MODEL",
    )

    # Per-model overrides (optional, use MODEL when unset)
    # Each can use a different provider
    model_fable: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_FABLE"
    )
    model_opus: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_OPUS"
    )
    model_sonnet: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_SONNET"
    )
    model_haiku: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_HAIKU"
    )
    model_fallbacks: ModelFallbacks = Field(
        default=None,
        validation_alias="MODEL_FALLBACKS",
    )

    # GPT model slots: Claude Code can select these names like Opus or Sonnet;
    # each maps to any configured provider/model (MODEL when unset).
    model_gpt_6_astra: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_GPT_6_ASTRA"
    )
    model_gpt_6_3_astra: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_GPT_6_3_ASTRA"
    )
    model_gpt_6_2_astra: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_GPT_6_2_ASTRA"
    )
    # Vision model: used when the newest message carries an image.
    model_vision: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_VISION"
    )
    model_gpt_6_luna: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_GPT_6_LUNA"
    )

    # Per-slot fallback chains; an unset slot uses MODEL_FALLBACKS.
    model_fallbacks_fable: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_FABLE"
    )
    model_fallbacks_opus: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_OPUS"
    )
    model_fallbacks_sonnet: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_SONNET"
    )
    model_fallbacks_haiku: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_HAIKU"
    )
    model_fallbacks_gpt_6_astra: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_GPT_6_ASTRA"
    )
    model_fallbacks_gpt_6_3_astra: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_GPT_6_3_ASTRA"
    )
    model_fallbacks_gpt_6_2_astra: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_GPT_6_2_ASTRA"
    )
    model_fallbacks_vision: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_VISION"
    )
    model_fallbacks_gpt_6_luna: ModelFallbacks = Field(
        default=None, validation_alias="MODEL_FALLBACKS_GPT_6_LUNA"
    )

    # Long-job resilience: rerun the whole chain after a backoff when every
    # model failed with a transient error, and try recently failed models last.
    model_fallback_retry_rounds: int = Field(
        default=2, ge=0, le=10, validation_alias="MODEL_FALLBACK_RETRY_ROUNDS"
    )
    model_fallback_cooldown_seconds: float = Field(
        default=60.0, ge=0, le=3600, validation_alias="MODEL_FALLBACK_COOLDOWN_SECONDS"
    )
    # Fail over when a model sends nothing for this long (plus 15 seconds per
    # 100K prompt tokens). The last model in a chain is never cut off. 0 = off.
    model_stall_timeout_seconds: float = Field(
        default=20.0,
        ge=0,
        le=600,
        validation_alias="MODEL_STALL_TIMEOUT_SECONDS",
    )
    # Hand the reply to the next model when one is still only thinking this
    # long after it started (no answer text or tool call yet). It continues
    # from what was shown. The last model in a chain is never cut off. 0 = off.
    model_thinking_timeout_seconds: float = Field(
        default=90.0,
        ge=0,
        le=3600,
        validation_alias="MODEL_THINKING_TIMEOUT_SECONDS",
    )

    # Context window Claude Code plans for (auto-compact threshold).
    # Keep the window in ~/.claude/settings.json so Claude Desktop's Code tab,
    # which GravityRoute does not launch, uses it too.
    claude_settings_context: bool = Field(
        default=True, validation_alias="CLAUDE_SETTINGS_CONTEXT"
    )
    claude_context_window: int = Field(
        default=1_000_000,
        ge=100_000,
        le=1_000_000,
        validation_alias="CLAUDE_CONTEXT_WINDOW",
    )

    # ==================== Provider Rate Limiting ====================
    provider_rate_limit: int = Field(
        default=1, gt=0, validation_alias="PROVIDER_RATE_LIMIT"
    )
    provider_rate_window: int = Field(
        default=2, gt=0, validation_alias="PROVIDER_RATE_WINDOW"
    )
    provider_max_concurrency: int = Field(
        default=2, gt=0, validation_alias="PROVIDER_MAX_CONCURRENCY"
    )
    provider_max_attempts: int = Field(
        default=PROVIDER_MAX_ATTEMPTS_DEFAULT,
        gt=0,
        validation_alias="PROVIDER_MAX_ATTEMPTS",
    )
    reasoning_policy: ReasoningPreference = Field(
        default=ReasoningPreference.CLIENT,
        validation_alias="REASONING_POLICY",
    )
    reasoning_fable: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_FABLE",
    )
    reasoning_opus: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_OPUS",
    )
    reasoning_sonnet: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_SONNET",
    )
    reasoning_haiku: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_HAIKU",
    )
    reasoning_gpt_6_astra: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_GPT_6_ASTRA",
    )
    reasoning_gpt_6_3_astra: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_GPT_6_3_ASTRA",
    )
    reasoning_gpt_6_2_astra: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_GPT_6_2_ASTRA",
    )
    reasoning_vision: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_VISION",
    )
    reasoning_gpt_6_luna: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_GPT_6_LUNA",
    )

    # ==================== HTTP Client Timeouts ====================
    http_read_timeout: float = Field(
        default=120.0, validation_alias="HTTP_READ_TIMEOUT"
    )
    http_write_timeout: float = Field(
        default=30.0, validation_alias="HTTP_WRITE_TIMEOUT"
    )
    http_connect_timeout: float = Field(
        default=HTTP_CONNECT_TIMEOUT_DEFAULT,
        validation_alias="HTTP_CONNECT_TIMEOUT",
    )

    # ==================== Local web server tools (web_search / web_fetch) ====================
    # On by default to match Claude Code's normal web-tool availability.
    enable_web_server_tools: bool = Field(
        default=True, validation_alias="ENABLE_WEB_SERVER_TOOLS"
    )
    # Comma-separated URL schemes allowed for web_fetch (default: http,https).
    web_fetch_allowed_schemes: NonEmptyString = Field(
        default="http,https", validation_alias="WEB_FETCH_ALLOWED_SCHEMES"
    )
    # When true, skip private/loopback/link-local IP blocking for web_fetch (lab only).
    web_fetch_allow_private_networks: bool = Field(
        default=False, validation_alias="WEB_FETCH_ALLOW_PRIVATE_NETWORKS"
    )

    # ==================== Debug / diagnostic logging (avoid sensitive content) ====================
    # Minimum log level for the JSON file sink (DEBUG, INFO, WARNING, ERROR, CRITICAL).
    log_level: NonEmptyString = Field(default="INFO", validation_alias="LOG_LEVEL")
    # When false (default), API and SSE helpers log only metadata (counts, lengths, ids).
    log_raw_api_payloads: bool = Field(
        default=False, validation_alias="LOG_RAW_API_PAYLOADS"
    )
    log_raw_sse_events: bool = Field(
        default=False, validation_alias="LOG_RAW_SSE_EVENTS"
    )
    # When false (default), unhandled exceptions log only type + route metadata (no message/traceback).
    log_api_error_tracebacks: bool = Field(
        default=False, validation_alias="LOG_API_ERROR_TRACEBACKS"
    )

    # ==================== Server ====================
    host: NonEmptyString = Field(default="0.0.0.0", validation_alias="HOST")
    # 8082 was upstream free-claude-code's port; a different default lets both
    # run side by side. Configs from before 1.2 keep 8082 (schema 3 migration).
    port: int = Field(default=DEFAULT_PORT, validation_alias="PORT")
    open_admin_browser: bool = Field(default=True, validation_alias="GR_OPEN_BROWSER")
    proxy_auth_enabled: bool = Field(
        default=False,
        validation_alias="PROXY_AUTH_ENABLED",
    )
    proxy_auth_token: NonEmptyString = Field(
        default="gravityroute",
        validation_alias="ANTHROPIC_AUTH_TOKEN",
    )

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in valid:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(valid)}, got {v!r}")
        return upper

    @field_validator("reasoning_policy")
    @classmethod
    def validate_root_reasoning_policy(
        cls, value: ReasoningPreference
    ) -> ReasoningPreference:
        if value is ReasoningPreference.INHERIT:
            raise ValueError("REASONING_POLICY cannot inherit")
        return value

    @field_validator("web_fetch_allowed_schemes")
    @classmethod
    def validate_web_fetch_allowed_schemes(cls, v: str) -> str:
        schemes = [part.strip().lower() for part in v.split(",") if part.strip()]
        if not schemes:
            raise ValueError("web_fetch_allowed_schemes must list at least one scheme")
        for scheme in schemes:
            if not scheme.isascii() or not scheme.isalpha():
                raise ValueError(
                    f"Invalid URL scheme in web_fetch_allowed_schemes: {scheme!r}"
                )
        return ",".join(schemes)

    @field_validator(
        "model",
        "model_fable",
        "model_opus",
        "model_sonnet",
        "model_haiku",
        "model_gpt_6_astra",
        "model_gpt_6_3_astra",
        "model_gpt_6_2_astra",
        "model_gpt_6_luna",
        "model_vision",
    )
    @classmethod
    def validate_model_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_model_ref(v)

    @field_validator(
        "model_fallbacks",
        "model_fallbacks_fable",
        "model_fallbacks_opus",
        "model_fallbacks_sonnet",
        "model_fallbacks_haiku",
        "model_fallbacks_gpt_6_astra",
        "model_fallbacks_gpt_6_3_astra",
        "model_fallbacks_gpt_6_2_astra",
        "model_fallbacks_gpt_6_luna",
        "model_fallbacks_vision",
    )
    @classmethod
    def validate_model_fallbacks(
        cls, value: tuple[ModelFallback, ...] | None
    ) -> tuple[ModelFallback, ...] | None:
        if value is None:
            return None
        refs = tuple((entry.model, entry.api_key_number) for entry in value)
        if len(refs) != len(set(refs)):
            raise ValueError(
                "MODEL_FALLBACKS must not contain duplicate model/key pairs."
            )
        return value


def _env_key_by_setting() -> Mapping[str, str]:
    keys: dict[str, str] = {}
    for name, field in Settings.model_fields.items():
        if name == "providers":
            continue
        alias = field.validation_alias
        if not isinstance(alias, str):
            raise AssertionError(f"Settings field {name!r} needs one string alias")
        keys[name] = alias
    return MappingProxyType(keys)


ENV_KEY_BY_SETTING = _env_key_by_setting()
"""The environment key that sets each Settings field."""
_SETTING_BY_ENV_KEY = {key: name for name, key in ENV_KEY_BY_SETTING.items()}
_PROVIDER_ENV_KEYS = frozenset(
    key
    for descriptor in PROVIDER_CATALOG.values()
    for key in (
        descriptor.credential_env,
        descriptor.base_url_env,
        descriptor.proxy_env,
        *(option.env for option in descriptor.options),
    )
    if key is not None
)


@cache
def settings_env_keys() -> frozenset[str]:
    """Return every environment key that sets a Settings value."""
    return frozenset(ENV_KEY_BY_SETTING.values()) | _PROVIDER_ENV_KEYS


def env_setting(settings: Settings, key: str) -> object:
    """Return the effective typed value an env key sets, or None if none owns it."""
    if (name := _SETTING_BY_ENV_KEY.get(key)) is not None:
        value: object = getattr(settings, name)
        return value
    for descriptor in PROVIDER_CATALOG.values():
        provider = settings.providers[descriptor.provider_id]
        if key == descriptor.credential_env:
            return provider.api_keys
        if key == descriptor.base_url_env:
            return provider.base_url or descriptor.default_base_url
        if key == descriptor.proxy_env:
            return provider.proxy
        for option in descriptor.options:
            if key == option.env:
                return provider.options.get(option.name)
    return None


def env_setting_default(key: str) -> object:
    """Return the value an env key resolves to when it is unset."""
    if (name := _SETTING_BY_ENV_KEY.get(key)) is not None:
        default: object = Settings.model_fields[name].get_default(
            call_default_factory=True
        )
        return default
    for descriptor in PROVIDER_CATALOG.values():
        if key == descriptor.base_url_env:
            return descriptor.default_base_url
        for option in descriptor.options:
            if key == option.env:
                return option.default
    return None


def env_api_keys(settings: Settings, key: str) -> ApiKeyList:
    """Return the key list a catalog credential env key sets."""
    for descriptor in PROVIDER_CATALOG.values():
        if descriptor.credential_env == key:
            return settings.providers[descriptor.provider_id].api_keys
    raise KeyError(key)
