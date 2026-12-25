"""Model routing for Claude-compatible requests."""

from dataclasses import dataclass, replace

from loguru import logger

from gravityroute.application.errors import (
    InvalidRequestError,
    UnknownProviderError,
)
from gravityroute.config.model_refs import (
    is_retired_model_ref,
    parse_model_name,
    parse_provider_type,
    replace_retired_model_ref,
)
from gravityroute.config.model_slots import (
    GPT_SLOTS,
    VISION_SLOT,
    ModelSlot,
    match_model_slot,
)
from gravityroute.config.provider_catalog import PROVIDER_CATALOG
from gravityroute.config.reasoning import ReasoningPreference
from gravityroute.config.settings import Settings
from gravityroute.core.anthropic import (
    MessagesRequest,
    NativeTokenCountRequest,
    TokenCountRequest,
)
from gravityroute.core.anthropic.passthrough import NativeMessagesRequest
from gravityroute.core.chat_completions.request import ChatRequest
from gravityroute.core.gateway_model_ids import (
    DESKTOP_MODEL_PREFIX,
    DESKTOP_NO_THINKING_PREFIX,
    decode_gateway_model_id,
    decode_slot_alias,
)
from gravityroute.core.gemini import GeminiRequest
from gravityroute.core.openai_responses import OpenAIResponsesRequest
from gravityroute.core.reasoning import ReasoningPolicy
from gravityroute.core.trace import trace_event

from .reasoning import (
    resolve_chat_reasoning_policy,
    resolve_gemini_reasoning_policy,
    resolve_reasoning_policy,
    resolve_responses_reasoning_policy,
)
from .slot_identity import identity_note, set_identity_note

_ONE_M_SUFFIX = "[1m]"


def strip_1m_suffix(model_name: str) -> str:
    """Drop the ``[1m]`` context marker Claude Code may leave on a model id."""
    if model_name.lower().endswith(_ONE_M_SUFFIX):
        return model_name[: -len(_ONE_M_SUFFIX)]
    return model_name


@dataclass(frozen=True, slots=True)
class ProviderModelTarget:
    """One canonical provider/model execution target."""

    provider_id: str
    provider_model: str
    provider_model_ref: str
    api_key_number: int = 1


@dataclass(frozen=True, slots=True)
class ProviderModelCandidate:
    """One execution target with a candidate-local reasoning preference."""

    target: ProviderModelTarget
    reasoning_preference: ReasoningPreference = ReasoningPreference.INHERIT


@dataclass(frozen=True, slots=True)
class ResolvedModelRoute:
    """One public model resolved to a primary and ordered fallbacks."""

    original_model: str
    primary: ProviderModelTarget
    fallbacks: tuple[ProviderModelCandidate, ...]
    reasoning_preference: ReasoningPreference
    # Whole-chain retries and per-candidate cooldown for long-running jobs.
    retry_rounds: int = 0
    cooldown_seconds: float = 0.0
    # Base wait for a candidate's first output before the next one takes over.
    stall_timeout_seconds: float = 0.0
    # How long a candidate may only think before the next one continues.
    thinking_timeout_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class RoutedMessagesRequest:
    request: MessagesRequest
    resolved: ResolvedModelRoute
    reasoning: ReasoningPolicy


@dataclass(frozen=True, slots=True)
class RoutedNativeMessagesRequest:
    request: NativeMessagesRequest
    resolved: ResolvedModelRoute


def supports_native_messages(provider_id: str) -> bool:
    descriptor = PROVIDER_CATALOG.get(provider_id)
    return descriptor is not None and descriptor.native_messages_passthrough


@dataclass(frozen=True, slots=True)
class RoutedResponsesRequest:
    request: OpenAIResponsesRequest
    resolved: ResolvedModelRoute
    reasoning: ReasoningPolicy


@dataclass(frozen=True, slots=True)
class RoutedGeminiRequest:
    request: GeminiRequest
    resolved: ResolvedModelRoute
    reasoning: ReasoningPolicy


@dataclass(frozen=True, slots=True)
class RoutedChatRequest:
    request: ChatRequest
    resolved: ResolvedModelRoute
    reasoning: ReasoningPolicy


@dataclass(frozen=True, slots=True)
class RoutedTokenCountRequest:
    request: TokenCountRequest | NativeTokenCountRequest
    resolved: ResolvedModelRoute


class ModelRouter:
    """Resolve incoming Claude model names to configured provider/model pairs."""

    def __init__(self, settings: Settings):
        self._settings = settings

    def resolve(
        self, claude_model_name: str, *, has_image: bool = False
    ) -> ResolvedModelRoute:
        """Resolve a requested model; ``has_image`` sends images to MODEL_VISION."""
        # Claude Code marks a 1M-context session as ``<model>[1m]``.
        claude_model_name = strip_1m_suffix(claude_model_name)
        alias = decode_slot_alias(claude_model_name)
        route = (
            # Answer under the id Claude Desktop sent, routed as its slot.
            replace(self._resolve_by_name(alias), original_model=claude_model_name)
            if alias is not None
            else self._resolve_by_name(claude_model_name)
        )
        if has_image and self._settings.model_vision is not None:
            return self._vision_route(route)
        return route

    def _vision_route(self, route: ResolvedModelRoute) -> ResolvedModelRoute:
        """Vision model first, then its chain, then the model that was asked for."""
        primary = self._target_from_ref(self._settings.model_vision or "")
        fallbacks = [
            *self._fallback_targets(primary, VISION_SLOT),
            ProviderModelCandidate(route.primary, route.reasoning_preference),
        ]
        unique: list[ProviderModelCandidate] = []
        for candidate in fallbacks:
            if candidate.target != primary and all(
                candidate.target != kept.target for kept in unique
            ):
                unique.append(candidate)
        preference = self._settings.reasoning_vision
        logger.debug(
            "MODEL VISION: '{}' -> '{}' (image in the newest message)",
            route.original_model,
            primary.provider_model_ref,
        )
        return replace(
            route,
            primary=primary,
            fallbacks=tuple(unique),
            reasoning_preference=(
                route.reasoning_preference
                if preference is ReasoningPreference.INHERIT
                else preference
            ),
        )

    def _resolve_by_name(self, claude_model_name: str) -> ResolvedModelRoute:
        (
            direct_provider_id,
            direct_provider_model,
            force_reasoning_off,
        ) = self._direct_provider_model(claude_model_name)
        if direct_provider_id is not None and direct_provider_model is not None:
            reasoning_preference = (
                ReasoningPreference.OFF
                if force_reasoning_off
                else self._settings.reasoning_policy
            )
            logger.debug(
                "MODEL DIRECT: '{}' -> provider='{}' model='{}' reasoning={}",
                claude_model_name,
                direct_provider_id,
                direct_provider_model,
                reasoning_preference.value,
            )
            primary = self._target(direct_provider_id, direct_provider_model)
            return self._route(claude_model_name, primary, reasoning_preference, None)

        provider_model_ref = self._resolve_model_ref(claude_model_name)
        reasoning_preference = self._resolve_reasoning_preference(claude_model_name)
        primary = self._target_from_ref(provider_model_ref)
        if primary.provider_model != claude_model_name:
            logger.debug(
                "MODEL MAPPING: '{}' -> '{}'",
                claude_model_name,
                primary.provider_model,
            )
        return self._route(
            claude_model_name,
            primary,
            reasoning_preference,
            match_model_slot(claude_model_name),
        )

    def _route(
        self,
        original_model: str,
        primary: ProviderModelTarget,
        reasoning_preference: ReasoningPreference,
        slot: ModelSlot | None,
    ) -> ResolvedModelRoute:
        return ResolvedModelRoute(
            original_model=original_model,
            primary=primary,
            fallbacks=self._fallback_targets(primary, slot),
            reasoning_preference=reasoning_preference,
            retry_rounds=self._settings.model_fallback_retry_rounds,
            cooldown_seconds=self._settings.model_fallback_cooldown_seconds,
            stall_timeout_seconds=self._settings.model_stall_timeout_seconds,
            thinking_timeout_seconds=self._settings.model_thinking_timeout_seconds,
        )

    def _target_from_ref(
        self, provider_model_ref: str, api_key_number: int = 1
    ) -> ProviderModelTarget:
        return self._target(
            parse_provider_type(provider_model_ref),
            parse_model_name(provider_model_ref),
            api_key_number,
        )

    def _target(
        self, provider_id: str, provider_model: str, api_key_number: int = 1
    ) -> ProviderModelTarget:
        self._validate_provider_id(provider_id)
        return ProviderModelTarget(
            provider_id=provider_id,
            provider_model=provider_model,
            provider_model_ref=f"{provider_id}/{provider_model}",
            api_key_number=api_key_number,
        )

    def _fallback_targets(
        self, primary: ProviderModelTarget, slot: ModelSlot | None = None
    ) -> tuple[ProviderModelCandidate, ...]:
        """Use the slot's own chain when it has one, else the global chain."""
        entries = (
            getattr(self._settings, slot.fallbacks_field) if slot is not None else None
        ) or self._settings.model_fallbacks
        configured = tuple(
            ProviderModelCandidate(
                self._target_from_ref(entry.model, entry.api_key_number),
                entry.reasoning,
            )
            for entry in entries or ()
        )
        return tuple(
            candidate for candidate in configured if candidate.target != primary
        )

    def _validate_provider_id(self, provider_id: str) -> None:
        if provider_id not in self._settings.provider_ids:
            raise UnknownProviderError.for_provider(
                provider_id, self._settings.provider_ids
            )

    def _direct_provider_model(
        self, model_name: str
    ) -> tuple[str | None, str | None, bool]:
        try:
            decoded = decode_gateway_model_id(model_name)
        except ValueError:
            raise InvalidRequestError("Invalid Claude Desktop model ID") from None
        candidate = (
            f"{decoded.provider_id}/{decoded.provider_model}"
            if decoded is not None
            else model_name
        )
        if is_retired_model_ref(candidate):
            return (
                parse_provider_type(self._settings.model),
                parse_model_name(self._settings.model),
                decoded.force_reasoning_off if decoded is not None else False,
            )
        replacement = replace_retired_model_ref(candidate)
        if replacement != candidate:
            return (
                parse_provider_type(replacement),
                parse_model_name(replacement),
                decoded.force_reasoning_off if decoded is not None else False,
            )
        if decoded is not None:
            if decoded.provider_id not in self._settings.provider_ids:
                if decoded.provider_id.startswith("custom_") or model_name.partition(
                    "/"
                )[0] in {
                    DESKTOP_MODEL_PREFIX,
                    DESKTOP_NO_THINKING_PREFIX,
                }:
                    raise UnknownProviderError.for_provider(
                        decoded.provider_id, self._settings.provider_ids
                    )
                return None, None, False
            return (
                decoded.provider_id,
                decoded.provider_model,
                decoded.force_reasoning_off,
            )

        provider_id, separator, provider_model = model_name.partition("/")
        if not separator:
            return None, None, False
        if provider_id not in self._settings.provider_ids:
            if provider_id.startswith("custom_"):
                raise UnknownProviderError.for_provider(
                    provider_id, self._settings.provider_ids
                )
            return None, None, False
        if not provider_model:
            return None, None, False
        return provider_id, provider_model, False

    def _resolve_model_ref(self, claude_model_name: str) -> str:
        """Resolve a Claude model name to the configured provider/model ref."""

        slot = match_model_slot(claude_model_name)
        if slot is not None:
            model: object = getattr(self._settings, slot.model_field)
            if isinstance(model, str):
                return model
        return self._settings.model

    def _resolve_reasoning_preference(
        self, claude_model_name: str
    ) -> ReasoningPreference:
        """Resolve a route override without inspecting the provider model."""

        slot = match_model_slot(claude_model_name)
        if slot is not None:
            preference: ReasoningPreference = getattr(
                self._settings, slot.reasoning_field
            )
            if preference is not ReasoningPreference.INHERIT:
                return preference
        return self._settings.reasoning_policy

    def route_native_messages(
        self,
        request: NativeMessagesRequest,
        resolved: ResolvedModelRoute,
    ) -> RoutedNativeMessagesRequest:
        eligible = tuple(
            candidate
            for candidate in resolved.fallbacks
            if supports_native_messages(candidate.target.provider_id)
        )
        trace_event(
            stage="routing",
            event="gravityroute.api.route.messages_contract",
            source="application",
            contract="native",
            excluded_fallbacks=tuple(
                candidate.target.provider_model_ref
                for candidate in resolved.fallbacks
                if candidate not in eligible
            ),
        )
        return RoutedNativeMessagesRequest(
            request, replace(resolved, fallbacks=eligible)
        )

    def resolve_messages_request(
        self, request: MessagesRequest
    ) -> RoutedMessagesRequest:
        """Return an internal routed request context."""
        resolved = self.resolve(
            request.model, has_image=newest_message_has_image(request.messages)
        )
        routed = request.model_copy(deep=True)
        routed.model = resolved.primary.provider_model
        _add_slot_identity(routed, resolved)
        return RoutedMessagesRequest(
            request=routed,
            resolved=resolved,
            reasoning=resolve_reasoning_policy(
                routed,
                resolved.reasoning_preference,
            ),
        )

    def resolve_token_count_request(
        self,
        request: TokenCountRequest | NativeTokenCountRequest,
        *,
        resolved: ResolvedModelRoute | None = None,
    ) -> RoutedTokenCountRequest:
        """Return an internal token-count request context."""
        resolved = resolved or self.resolve(request.model)
        routed = request.model_copy(
            update={"model": resolved.primary.provider_model}, deep=True
        )
        return RoutedTokenCountRequest(request=routed, resolved=resolved)

    def resolve_responses_request(
        self,
        request: OpenAIResponsesRequest,
    ) -> RoutedResponsesRequest:
        """Route a Responses request without converting its protocol shape."""

        resolved = self.resolve(request.model)
        routed = request.model_copy(deep=True)
        routed.model = resolved.primary.provider_model
        return RoutedResponsesRequest(
            request=routed,
            resolved=resolved,
            reasoning=resolve_responses_reasoning_policy(
                routed,
                resolved.reasoning_preference,
            ),
        )

    def resolve_gemini_request(self, request: GeminiRequest) -> RoutedGeminiRequest:
        resolved = self.resolve(request.model)
        return RoutedGeminiRequest(
            request=request.model_copy(
                update={"model": resolved.primary.provider_model}, deep=True
            ),
            resolved=resolved,
            reasoning=resolve_gemini_reasoning_policy(
                request, resolved.reasoning_preference
            ),
        )

    def resolve_chat_request(self, request: ChatRequest) -> RoutedChatRequest:
        resolved = self.resolve(request.model)
        return RoutedChatRequest(
            request=request.model_copy(
                update={"model": resolved.primary.provider_model}, deep=True
            ),
            resolved=resolved,
            reasoning=resolve_chat_reasoning_policy(
                request, resolved.reasoning_preference
            ),
        )


def _field(value: object, name: str) -> object:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _has_image(content: object) -> bool:
    if not isinstance(content, list):
        return False
    for block in content:
        kind = _field(block, "type")
        if kind == "image":
            return True
        # Claude Code returns screenshots it reads inside tool results.
        if kind == "tool_result" and _has_image(_field(block, "content")):
            return True
    return False


def newest_message_has_image(messages: object) -> bool:
    """Whether the newest Anthropic message carries an image block.

    Only the newest message counts: Claude Code resends the whole history, so
    an image from an earlier turn must not keep every later request on the
    vision model.
    """
    if not isinstance(messages, list) or not messages:
        return False
    return _has_image(_field(messages[-1], "content"))


def _add_slot_identity(request: MessagesRequest, resolved: ResolvedModelRoute) -> None:
    """Tell the model which slot it answers for and what really serves it."""
    slot = match_model_slot(
        decode_slot_alias(resolved.original_model) or resolved.original_model
    )
    # Only the GPT slots; Fable, Opus, Sonnet and Haiku stay untouched.
    if slot is None or slot not in GPT_SLOTS:
        return
    set_identity_note(
        request,
        identity_note(
            slot.label,
            resolved.primary.provider_model_ref,
            [candidate.target.provider_model_ref for candidate in resolved.fallbacks],
        ),
    )
