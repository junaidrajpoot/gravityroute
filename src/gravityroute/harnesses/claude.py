"""Shared Claude Code environment policy for GravityRoute client surfaces."""

from collections.abc import Mapping

from gravityroute.harnesses.environment import client_environment

# Claude Code cannot see a gateway model's real window: it assumes one from the
# model id and, on 1M models, compacts at a 400K "auto" window by default. Older
# releases of this project pinned 190K, which made 1M models compact after a
# few requests. Both values now follow CLAUDE_CONTEXT_WINDOW (default 1M).
DEFAULT_CLAUDE_CONTEXT_WINDOW = 1_000_000
CLAUDE_BINARY_NAME = "claude"
# Claude drops host-managed credentials from background agents; GravityRoute wrote it before.
HOST_MANAGED = "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST"


def auto_compact_window(context_window: int) -> int:
    """Compact at 90% of the window, leaving room before the model's limit."""
    return context_window * 9 // 10


def claude_context_values(context_window: int) -> dict[str, str]:
    """Show the configured window and compact shortly before reaching it."""
    return {
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(auto_compact_window(context_window)),
        # Gateway model ids are unknown to Claude Code; this sets their window.
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(context_window),
    }


def claude_proxy_values(
    proxy_root_url: str,
    auth_token: str,
    context_window: int = DEFAULT_CLAUDE_CONTEXT_WINDOW,
) -> dict[str, str]:
    """Settings shared by launched Claude sessions and IDE integrations."""
    return {
        "ANTHROPIC_BASE_URL": proxy_root_url,
        "ANTHROPIC_AUTH_TOKEN": auth_token,
        "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "1",
        "CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1",
        **claude_context_values(context_window),
        # Keep Claude waiting while GravityRoute handles provider recovery.
        "CLAUDE_ENABLE_STREAM_WATCHDOG": "0",
        "CLAUDE_ENABLE_BYTE_WATCHDOG": "0",
        "API_FORCE_IDLE_TIMEOUT": "0",
        # Zero retains Claude's 5-minute non-streaming timeout. Use its timer cap.
        "API_TIMEOUT_MS": "2147483647",
        "DISABLE_FEEDBACK_COMMAND": "1",
        "DISABLE_ERROR_REPORTING": "1",
    }


def claude_ide_values(
    proxy_root_url: str,
    auth_token: str,
    context_window: int = DEFAULT_CLAUDE_CONTEXT_WINDOW,
) -> dict[str, str]:
    """Replace the server review opt-out older GravityRoute versions saved in IDE settings."""
    return {
        **claude_proxy_values(proxy_root_url, auth_token, context_window),
        "CLAUDE_CODE_AUTO_MODE_SERVER": "1",
    }


def build_claude_proxy_env(
    *,
    proxy_root_url: str,
    auth_token: str,
    base_env: Mapping[str, str],
    context_window: int = DEFAULT_CLAUDE_CONTEXT_WINDOW,
) -> dict[str, str]:
    """Return the canonical environment for Claude Code proxy sessions."""

    # Claude's aggregate traffic flag also suppresses gateway model discovery.
    return client_environment(
        base_env,
        proxy_root_url=proxy_root_url,
        remove_prefixes=("ANTHROPIC_",),
        remove_keys=("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", HOST_MANAGED),
        updates=claude_proxy_values(proxy_root_url, auth_token, context_window),
    )
