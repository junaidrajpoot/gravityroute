"""Installed Claude launcher: native command handling with an GravityRoute connection."""

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from gravityroute.harnesses.claude import CLAUDE_BINARY_NAME, build_claude_proxy_env
from gravityroute.harnesses.config_file import decode_json
from gravityroute.harnesses.launch import PreparedLaunch
from gravityroute.harnesses.resources import LaunchResources

from .runner import HarnessSpec, LaunchContext, LaunchError, launch_harness

# Claude applies settings-file env over the process environment, so these keys
# in a user, project or local settings file would send requests elsewhere.
_PROVIDER_SWITCHES = {
    f"CLAUDE_CODE_USE_{name}"
    for name in (
        "BEDROCK",
        "VERTEX",
        "FOUNDRY",
        "ANTHROPIC_AWS",
        "ANTHROPIC_GOOGLE_CLOUD",
        "MANTLE",
        "GATEWAY",
    )
}
# Tier overrides point back at Claude Code's own ids, so GravityRoute's Fable,
# Opus, Sonnet and Haiku mappings apply.
_TIER_MODELS = {
    "ANTHROPIC_DEFAULT_FABLE_MODEL": "claude-fable-5-2",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-6",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-haiku-5-5",
    "ANTHROPIC_SMALL_FAST_MODEL": "claude-haiku-5-5",
}
# Claude Code reads --settings above user, project and local settings files.
_SETTINGS_FLAG = "--settings"


def _routes_requests(key: str) -> bool:
    key = key.upper()
    return key.startswith("ANTHROPIC_") or key in _PROVIDER_SWITCHES


def _settings_files(base_env: Mapping[str, str]) -> tuple[Path, ...]:
    config = Path(base_env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    project = Path.cwd() / ".claude"
    return tuple(
        dict.fromkeys(
            (
                config / "settings.json",
                project / "settings.json",
                project / "settings.local.json",
            )
        )
    )


def _routing_keys(base_env: Mapping[str, str]) -> dict[Path, list[str]]:
    """Find settings files whose ``env`` would send requests past GravityRoute."""
    found: dict[Path, list[str]] = {}
    for path in _settings_files(base_env):
        try:
            document = decode_json(path.read_text(encoding="utf-8-sig"))
        except OSError, ValueError:
            continue  # Claude ignores a missing or invalid settings file too.
        env = document.get("env") if isinstance(document, dict) else None
        if isinstance(env, dict):
            keys = [key for key in env if _routes_requests(key)]
            if keys:
                found[path] = keys
    return found


def _override_value(key: str, proxy_env: Mapping[str, str]) -> str | None:
    """What a session must use instead of a settings file's routing key."""
    name = key.upper()
    if name in proxy_env:
        return proxy_env[name]
    if name in _PROVIDER_SWITCHES:
        return "0"
    if name in _TIER_MODELS:
        return _TIER_MODELS[name]
    if name == "ANTHROPIC_MODEL":
        return "default"  # GravityRoute's Default Model.
    if name.endswith(("_URL", "_BASE")):
        return proxy_env["ANTHROPIC_BASE_URL"]
    if name.endswith(("_API_KEY", "_TOKEN")):
        return proxy_env["ANTHROPIC_AUTH_TOKEN"]
    return None  # Names, descriptions and headers cannot reroute requests.


def session_overrides(
    found: Mapping[Path, list[str]], proxy_env: Mapping[str, str]
) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for keys in found.values():
        for key in keys:
            value = _override_value(key, proxy_env)
            if value is not None:
                overrides[key] = value
    return overrides


def _configure(
    ctx: LaunchContext, args: list[str], files: LaunchResources
) -> PreparedLaunch:
    env = build_claude_proxy_env(
        proxy_root_url=ctx.proxy_root_url,
        auth_token=ctx.auth_token,
        base_env=ctx.base_env,
        context_window=ctx.settings.claude_context_window,
    )
    found = _routing_keys(ctx.base_env)
    if not found:
        return PreparedLaunch([ctx.binary_path, *args], env)
    listing = "\n  ".join(f"{path}: {', '.join(keys)}" for path, keys in found.items())
    if any(
        arg == _SETTINGS_FLAG or arg.startswith(f"{_SETTINGS_FLAG}=") for arg in args
    ):
        raise LaunchError(
            "Claude Code settings would send requests past GravityRoute, and "
            f"{_SETTINGS_FLAG} is already in use. Remove these keys from the "
            '"env" block, then run gr-claude again:\n  ' + listing
        )
    # A file, not inline JSON: Windows command shims mangle quoted JSON. It is
    # private to the user and deleted when Claude Code exits.
    settings_path = files.write_json(
        "claude-session-settings.json",
        {"env": session_overrides(found, env)},
    )
    print(
        "Your Claude Code settings point at another gateway; this session uses "
        "GravityRoute instead (the files are not changed):\n  " + listing,
        file=sys.stderr,
    )
    return PreparedLaunch(
        [ctx.binary_path, _SETTINGS_FLAG, str(settings_path), *args], env
    )


SPEC = HarnessSpec(
    binary_name=CLAUDE_BINARY_NAME,
    display_name="Claude Code",
    install_hint="Install Claude Code with: npm install -g @anthropic-ai/claude-code",
    configure=_configure,
)


def launch(argv: Sequence[str] | None = None) -> None:
    launch_harness(SPEC, argv)
