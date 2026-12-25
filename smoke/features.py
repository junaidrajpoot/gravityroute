"""Public feature inventory for contract, prerequisite, and product smoke tests.

The inventory is intentionally explicit. Public product behavior must have
deterministic pytest contract coverage plus a product E2E scenario when that
behavior is a user-facing product path. Liveness and route probes live in
``smoke/prereq`` and do not count as product coverage.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FeatureCoverage:
    feature_id: str
    title: str
    pytest_contract_tests: tuple[str, ...]
    live_prereq_tests: tuple[str, ...]
    product_e2e_tests: tuple[str, ...]
    smoke_targets: tuple[str, ...]
    required_env: tuple[str, ...]
    skip_policy: str
    product_e2e_reason: str = ""

    @property
    def has_pytest_coverage(self) -> bool:
        return bool(self.pytest_contract_tests)


FEATURE_INVENTORY: tuple[FeatureCoverage, ...] = (
    FeatureCoverage(
        "zero_cost_provider_access",
        "Configured provider accepts real conversation turns",
        ("tests/api/test_dependencies.py", "tests/providers/"),
        ("test_configured_provider_models_stream_successfully",),
        ("test_provider_text_multiturn_e2e",),
        ("providers",),
        ("configured provider credentials or local provider endpoint",),
        "missing providers are missing_env unless GR_ALLOW_NO_PROVIDER_SMOKE=1",
    ),
    FeatureCoverage(
        "drop_in_claude_code_replacement",
        "Claude-compatible API, CLI, and editor protocol flows work",
        (
            "tests/api/test_api.py",
            "tests/api/test_web_server_tools.py",
            "tests/cli/test_claude_launcher.py",
        ),
        ("test_probe_and_models_routes", "test_claude_cli_prompt_when_available"),
        (
            "test_api_basic_conversation_e2e",
            "test_claude_cli_adaptive_thinking_e2e",
            "test_claude_cli_web_search_e2e",
            "test_claude_cli_provider_error_e2e",
            "test_nvidia_nim_cli_matrix_e2e",
            "test_openrouter_free_cli_matrix_e2e",
            "test_vscode_protocol_e2e",
            "test_jetbrains_protocol_e2e",
        ),
        ("api", "cli", "clients", "nvidia_nim_cli", "openrouter_free_cli"),
        (
            "configured provider",
            "GR_SMOKE_CLAUDE_BIN for real Claude CLI",
            "NVIDIA_NIM_API_KEY",
            "OPENROUTER_API_KEY",
        ),
        "skip real CLI when binary is absent; configured providers must pass",
    ),
    FeatureCoverage(
        "claude_auto_mode_classifier",
        "Claude Auto mode classifies and executes Bash through OpenAI connected accounts",
        (
            "tests/api/test_detection.py",
            "tests/api/test_api_handlers.py",
            "tests/api/test_openai_codex_compatibility.py",
            "tests/contracts/test_nvidia_nim_cli_matrix.py",
        ),
        ("test_claude_cli_prompt_when_available",),
        ("test_claude_auto_mode_openai_connected_e2e",),
        ("cli",),
        ("Claude CLI", "GR_SMOKE_MODEL_OPENAI and connected OpenAI account"),
        "skip only before launch when Claude or an explicit OpenAI smoke model is absent",
    ),
    FeatureCoverage(
        "openai_responses_api",
        "OpenAI Responses API requests route through the proxy",
        (
            "tests/api/test_openai_responses.py",
            "tests/cli/test_entrypoints.py",
            "tests/core/openai_responses/test_native.py",
            "tests/providers/test_openai_chat_stream_output.py",
        ),
        ("test_probe_and_models_routes",),
        ("test_provider_responses_text_e2e",),
        ("api", "providers"),
        ("configured provider credentials or local provider endpoint",),
        "missing providers are missing_env unless GR_ALLOW_NO_PROVIDER_SMOKE=1",
    ),
    FeatureCoverage(
        "provider_matrix",
        "Every configured provider prefix can satisfy conversation scenarios",
        ("tests/api/test_dependencies.py", "tests/providers/"),
        ("test_configured_provider_models_stream_successfully",),
        ("test_provider_matrix_presence_e2e", "test_provider_text_multiturn_e2e"),
        ("providers",),
        ("configured provider credentials/endpoints", "optional GR_SMOKE_MODEL_*"),
        "selected providers missing credentials are failing missing_env",
    ),
    FeatureCoverage(
        "vision_protocol_matrix",
        "Direct and tool-result images remain visual across protocol translation",
        (
            "tests/contracts/test_protocol_matrix.py",
            "tests/core/anthropic/test_image_sources.py",
            "tests/core/openai_responses/test_chat_request.py",
        ),
        (),
        (
            "test_nvidia_nim_vision_tool_result_e2e",
            "test_nvidia_nim_vision_function_output_e2e",
        ),
        ("nvidia_nim_vision",),
        ("NVIDIA_NIM_API_KEY", "GR_SMOKE_MODEL_NVIDIA_NIM_VISION"),
        "skip unless the dedicated vision target and explicit model are configured",
    ),
    FeatureCoverage(
        "per_model_mapping",
        "Fable, Opus, Sonnet, Haiku, and fallback mappings route explicitly",
        ("tests/application/test_routing.py", "tests/config/test_config.py"),
        ("test_model_mapping_configuration_is_consistent",),
        ("test_model_mapping_matrix_e2e",),
        ("providers",),
        ("MODEL", "MODEL_FABLE", "MODEL_OPUS", "MODEL_SONNET", "MODEL_HAIKU"),
        "skip only when live smoke is intentionally allowed to run with no provider",
    ),
    FeatureCoverage(
        "mixed_provider_mapping",
        "Model-specific overrides can route to different providers",
        ("tests/application/test_routing.py", "tests/config/test_config.py"),
        ("test_mixed_provider_model_mapping_when_configured",),
        ("test_model_mapping_matrix_e2e",),
        ("providers",),
        ("MODEL", "MODEL_FABLE", "MODEL_OPUS", "MODEL_SONNET", "MODEL_HAIKU"),
        "configured mixed-provider mappings must resolve consistently",
    ),
    FeatureCoverage(
        "model_fallback",
        "Retryable pre-response failures can move through an ordered model list",
        (
            "tests/application/test_execution.py",
            "tests/api/test_model_fallback.py",
            "tests/config/test_config.py",
        ),
        (),
        ("test_model_fallback_e2e",),
        ("api",),
        (),
        "always runnable with isolated controlled providers",
    ),
    FeatureCoverage(
        "thinking_token_support",
        "Thinking history, adaptive thinking, and redacted blocks are accepted",
        (
            "tests/contracts/test_stream_contracts.py",
            "tests/providers/test_open_router.py",
        ),
        (),
        (
            "test_provider_adaptive_thinking_history_e2e",
            "test_provider_reasoning_tool_continuation_e2e",
            "test_gemini_thought_signature_tool_continuation_e2e",
            "test_claude_cli_adaptive_thinking_e2e",
            "test_route_reasoning_config_e2e",
        ),
        ("providers", "cli", "config"),
        ("configured provider",),
        "configured providers must not reject adaptive thinking payloads",
    ),
    FeatureCoverage(
        "native_tool_assembly",
        "Tool use and tool result continuation survive provider/client paths",
        (
            "tests/providers/test_native_tool_arguments.py",
            "tests/contracts/test_stream_contracts.py",
        ),
        ("test_live_tool_use_when_configured_model_supports_tools",),
        (
            "test_provider_interleaved_thinking_tool_e2e",
            "test_provider_tool_result_continuation_e2e",
            "test_provider_tool_history_resume_e2e",
            "test_gemini_thought_signature_tool_continuation_e2e",
            "test_provider_reasoning_tool_continuation_e2e",
        ),
        ("tools", "providers"),
        ("configured tool-capable provider",),
        "tool-capable configured providers must emit or continue tool results",
    ),
    FeatureCoverage(
        "smart_rate_limiting",
        "Transient retries and disconnect cleanup preserve follow-up requests",
        (
            "tests/providers/test_provider_admission.py",
            "tests/providers/test_nvidia_nim_degraded_retry.py",
        ),
        ("test_client_disconnect_mid_stream_does_not_crash_server",),
        ("test_provider_disconnect_e2e",),
        ("rate_limit", "providers"),
        ("configured provider",),
        "upstream disconnects are skips only when classified upstream_unavailable",
    ),
    FeatureCoverage(
        "provider_hot_swap",
        "Provider config changes preserve active streams while new requests switch",
        (
            "tests/runtime/test_provider_manager.py",
            "tests/api/test_response_streams.py",
            "tests/api/test_admin.py",
        ),
        (),
        ("test_provider_hot_swap_preserves_inflight_stream_e2e",),
        ("api",),
        (),
        "credential-free local fake upstreams make the scenario always runnable",
    ),
    FeatureCoverage(
        "subagent_control",
        "Task tool arguments are preserved through provider conversion",
        ("tests/providers/test_subagent_interception.py",),
        (),
        (),
        (),
        (),
        "always runnable as deterministic provider conversion tests",
        "subagent Task arguments are a provider conversion contract, not a separate product path",
    ),
    FeatureCoverage(
        "extensible_provider_abcs",
        "Provider factories expose built-in extension points",
        (
            "tests/contracts/test_feature_manifest.py",
            "tests/providers/test_provider_runtime.py",
        ),
        (),
        ("test_provider_runtime_config_e2e",),
        ("extensibility",),
        (),
        "always runnable with isolated settings",
    ),
    FeatureCoverage(
        "optional_authentication",
        "Canonical bearer proxy authentication is enforced",
        ("tests/api/test_auth.py",),
        ("test_bearer_auth_is_the_only_supported_header_shape",),
        ("test_api_bearer_auth_contract_e2e",),
        ("auth",),
        ("ANTHROPIC_AUTH_TOKEN",),
        "product test starts an isolated token-protected server",
    ),
    FeatureCoverage(
        "vscode_extension",
        "VS Code protocol-shaped requests work against the proxy",
        (
            "tests/core/anthropic/test_models.py::test_messages_request_accepts_adaptive_thinking_type",
        ),
        ("test_vscode_and_jetbrains_shaped_requests",),
        ("test_vscode_protocol_e2e",),
        ("clients",),
        ("configured provider",),
        "extension source is external; protocol payload is covered here",
    ),
    FeatureCoverage(
        "intellij_extension",
        "JetBrains/ACP protocol-shaped requests work against the proxy",
        (
            "tests/core/anthropic/test_models.py::test_messages_request_accepts_adaptive_thinking_type",
        ),
        ("test_vscode_and_jetbrains_shaped_requests",),
        ("test_jetbrains_protocol_e2e",),
        ("clients",),
        ("configured provider",),
        "extension source is external; protocol payload is covered here",
    ),
    FeatureCoverage(
        "anthropic_api_routes",
        "Messages, count_tokens, and errors use Anthropic-compatible shapes",
        ("tests/api/test_api.py",),
        ("test_probe_and_models_routes",),
        (
            "test_api_basic_conversation_e2e",
            "test_api_count_tokens_full_payload_e2e",
            "test_api_error_shape_e2e",
        ),
        ("api",),
        ("configured provider for streaming messages",),
        "route pings are prereqs; product route behavior is covered by E2E cases",
    ),
    FeatureCoverage(
        "probe_routes",
        "HEAD and OPTIONS compatibility probes are accepted",
        ("tests/api/test_api.py::test_probe_endpoints_return_204_with_allow_headers",),
        ("test_probe_and_models_routes",),
        (),
        ("api",),
        (),
        "always runnable once the local smoke server starts",
        "probe routes are compatibility prerequisites, not product behavior",
    ),
    FeatureCoverage(
        "count_tokens_contract",
        "Token counting accepts full Claude content payloads",
        ("tests/api/test_request_utils.py",),
        ("test_count_tokens_accepts_thinking_tools_and_results",),
        ("test_api_count_tokens_full_payload_e2e",),
        ("api",),
        (),
        "always runnable once the local smoke server starts",
    ),
    FeatureCoverage(
        "provider_proxy_timeout_config",
        "Provider proxies and HTTP timeout settings reach provider config",
        ("tests/api/test_dependencies.py", "tests/providers/test_provider_runtime.py"),
        (),
        ("test_proxy_timeout_config_e2e",),
        ("config",),
        (),
        "always runnable with isolated env files",
    ),
    FeatureCoverage(
        "lmstudio_endpoint",
        "LM Studio Messages and local no-key operation work when running",
        ("tests/providers/test_lmstudio.py",),
        ("test_lmstudio_models_endpoint_when_available",),
        ("test_lmstudio_messages_e2e",),
        ("lmstudio",),
        ("LM_STUDIO_BASE_URL with running LM Studio server",),
        "skip when local upstream is unavailable",
    ),
    FeatureCoverage(
        "llamacpp_endpoint",
        "llama.cpp OpenAI Chat and local no-key operation work when running",
        ("tests/providers/test_llamacpp.py",),
        ("test_llamacpp_models_endpoint_when_available",),
        ("test_llamacpp_openai_chat_e2e",),
        ("llamacpp",),
        ("LLAMACPP_BASE_URL with running llama-server",),
        "skip when local upstream is unavailable",
    ),
    FeatureCoverage(
        "ollama_endpoint",
        "Ollama OpenAI Chat and local no-key operation work when running",
        ("tests/providers/test_ollama.py",),
        ("test_ollama_models_endpoint_when_available",),
        ("test_ollama_openai_chat_e2e",),
        ("ollama",),
        ("OLLAMA_BASE_URL with running Ollama server",),
        "skip when local upstream is unavailable",
    ),
    FeatureCoverage(
        "package_cli_entrypoints",
        "Installed package scripts report version and start the server",
        ("tests/cli/test_entrypoints.py", "tests/core/test_version.py"),
        ("test_gr_server_entrypoint_starts_server",),
        (
            "test_entrypoint_server_e2e",
            "test_entrypoint_version_e2e",
        ),
        ("cli",),
        (),
        "always runnable once uv project dependencies are available",
    ),
    FeatureCoverage(
        "claude_cli_drop_in",
        "Claude CLI can send adaptive thinking and tool-shaped history",
        ("tests/api/test_web_server_tools.py", "tests/cli/test_claude_launcher.py"),
        ("test_claude_cli_prompt_when_available",),
        (
            "test_claude_cli_adaptive_thinking_e2e",
            "test_claude_cli_web_search_e2e",
            "test_claude_cli_multiturn_tool_protocol_e2e",
            "test_nvidia_nim_cli_matrix_e2e",
            "test_openrouter_free_cli_matrix_e2e",
        ),
        ("cli", "nvidia_nim_cli", "openrouter_free_cli"),
        (
            "GR_SMOKE_CLAUDE_BIN",
            "configured provider",
            "NVIDIA_NIM_API_KEY",
            "OPENROUTER_API_KEY",
        ),
        "skip only when Claude CLI binary is absent",
    ),
    FeatureCoverage(
        "config_env_precedence",
        "Managed config, process env, and one-time legacy import are deterministic",
        ("tests/config/test_config.py", "tests/config/test_env_migrations.py"),
        (),
        ("test_env_precedence_e2e",),
        ("config",),
        (),
        "always runnable with an isolated managed home",
    ),
    FeatureCoverage(
        "removed_env_migration",
        "Removed thinking env vars are ignored without changing defaults",
        ("tests/config/test_config.py",),
        (),
        ("test_removed_env_migration_e2e",),
        ("config",),
        (),
        "always runnable with isolated env files",
    ),
    FeatureCoverage(
        "streaming_error_mapping",
        "Canonical execution failures map to protocol-correct terminal output",
        (
            "tests/api/test_execution_failure_contract.py",
            "tests/core/test_failure_protocol_mapping.py",
            "tests/providers/test_execution_failure_boundary.py",
            "tests/providers/test_failure_reporting.py",
        ),
        (),
        (
            "test_api_error_shape_e2e",
            "test_provider_error_e2e",
            "test_claude_cli_provider_error_e2e",
        ),
        ("api", "providers", "cli"),
        ("configured provider for provider error scenario",),
        "invalid request path is required; provider error path requires provider",
    ),
)


def feature_ids() -> set[str]:
    """Return feature IDs covered by the inventory."""
    return {feature.feature_id for feature in FEATURE_INVENTORY}
