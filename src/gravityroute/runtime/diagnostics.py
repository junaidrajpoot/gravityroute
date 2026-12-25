"""Shareable local diagnostics, without starting or changing GravityRoute."""

import importlib
import platform
import re
import shutil
import subprocess
from typing import Any
from urllib.parse import urlsplit

import httpx

from gravityroute.config.loader import ManagedConfigStore
from gravityroute.config.paths import claude_desktop_disconnect_path
from gravityroute.config.provider_catalog import PROVIDER_CATALOG, ProviderAuthKind
from gravityroute.config.server_urls import local_proxy_root_url
from gravityroute.config.settings import Settings
from gravityroute.core.json_types import JsonObject, JsonValue
from gravityroute.core.version import package_version
from gravityroute.harnesses import (
    claude_desktop_integration,
    claude_integration,
    jetbrains_acp_integration,
)
from gravityroute.providers.github_copilot.auth import CopilotAuthManager
from gravityroute.providers.openai_codex.auth import saved_connection_state
from gravityroute.providers.runtime.config import has_provider_configuration
from gravityroute.providers.runtime.discovery import (
    referenced_provider_ids,
    safe_discovery_failure_message,
)

RUNTIME_FIELDS = (
    "host",
    "port",
    "open_admin_browser",
    "proxy_auth_enabled",
    "provider_rate_limit",
    "provider_rate_window",
    "provider_max_concurrency",
    "provider_max_attempts",
    "http_read_timeout",
    "http_write_timeout",
    "http_connect_timeout",
    "log_level",
    "log_raw_api_payloads",
    "log_raw_sse_events",
    "log_api_error_tracebacks",
)
ROUTING_FIELDS = (
    "model",
    "model_fable",
    "model_opus",
    "model_sonnet",
    "model_haiku",
    "model_gpt_6_astra",
    "model_gpt_6_3_astra",
    "model_gpt_6_luna",
    "model_gpt_6_2_astra",
    "model_vision",
    "model_fallbacks",
    "model_fallbacks_fable",
    "model_fallbacks_opus",
    "model_fallbacks_sonnet",
    "model_fallbacks_haiku",
    "model_fallbacks_gpt_6_astra",
    "model_fallbacks_gpt_6_3_astra",
    "model_fallbacks_gpt_6_luna",
    "model_fallbacks_gpt_6_2_astra",
    "model_fallbacks_vision",
    "model_fallback_retry_rounds",
    "model_fallback_cooldown_seconds",
    "model_stall_timeout_seconds",
    "model_thinking_timeout_seconds",
    "claude_context_window",
    "claude_settings_context",
)
REASONING_FIELDS = (
    "reasoning_policy",
    "reasoning_fable",
    "reasoning_opus",
    "reasoning_sonnet",
    "reasoning_haiku",
    "reasoning_gpt_6_astra",
    "reasoning_gpt_6_3_astra",
    "reasoning_gpt_6_luna",
    "reasoning_gpt_6_2_astra",
    "reasoning_vision",
)
WEB_FIELDS = (
    "enable_web_server_tools",
    "web_fetch_allowed_schemes",
    "web_fetch_allow_private_networks",
)
EXCLUDED_FIELDS = {"proxy_auth_token"}
HARNESS_NAMES = ("claude",)
_VERSION = re.compile(
    r"(?<![\w./\\])v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)(?![\w./\\+-])"
)


def classified_settings() -> set[str]:
    return (
        set(RUNTIME_FIELDS + ROUTING_FIELDS + REASONING_FIELDS + WEB_FIELDS)
        | EXCLUDED_FIELDS
        | {"providers", "custom_providers"}
    )


def _url_summary(value: str | None) -> dict[str, Any]:
    origin = None
    if value:
        try:
            parsed = urlsplit(value)
            if (
                parsed.scheme in {"http", "https", "socks5", "socks5h", "socks4"}
                and parsed.hostname
            ):
                host = parsed.hostname
                if ":" in host:
                    host = f"[{host}]"
                origin = f"{parsed.scheme}://{host}"
                if parsed.port is not None:
                    origin += f":{parsed.port}"
        except ValueError:
            pass
    return {"configured": bool(value), "origin": origin}


def settings_report(settings: Settings, accounts: dict[str, str]) -> dict[str, Any]:
    referenced = referenced_provider_ids(settings)
    providers: dict[str, JsonObject] = {}
    for name, descriptor in sorted(PROVIDER_CATALOG.items()):
        account = accounts.get(name, "unavailable")
        configured = has_provider_configuration(descriptor, settings)
        if descriptor.auth_kind is ProviderAuthKind.CONNECTED_ACCOUNT:
            configured = account == "connected" if account != "unavailable" else None
        row: JsonObject = {"configured": configured, "referenced": name in referenced}
        if descriptor.auth_kind is ProviderAuthKind.CONNECTED_ACCOUNT:
            row["saved_connection"] = account or "unavailable"
        provider = settings.providers[name]
        if descriptor.base_url_env:
            row["base_url"] = _url_summary(
                provider.base_url or descriptor.default_base_url
            )
        if descriptor.proxy_env:
            row["proxy"] = _url_summary(provider.proxy)
        if name == "vertex":
            row["location"] = provider.options["location"]
        providers[name] = row
    for definition in settings.custom_providers:
        providers[definition.provider_id] = {
            "display_name": definition.display_name,
            "configured": True,
            "referenced": definition.provider_id in referenced,
            "base_url": _url_summary(definition.base_url),
            "api_key_configured": bool(definition.api_keys),
            "api_format": definition.api_format,
            "reasoning_format": definition.reasoning_format,
            "reasoning_history_format": definition.reasoning_history_format,
            "model_ids": list(definition.model_ids),
        }
    runtime = {name: getattr(settings, name) for name in RUNTIME_FIELDS}
    return {
        "providers": providers,
        "runtime": runtime,
        "model_routing": settings.model_dump(mode="json", include=set(ROUTING_FIELDS)),
        "reasoning": {name: getattr(settings, name) for name in REASONING_FIELDS},
        "web_tools": {name: getattr(settings, name) for name in WEB_FIELDS},
    }


def integration_report(settings: Settings) -> dict[str, JsonObject]:
    url, token = local_proxy_root_url(settings), settings.proxy_auth_token
    readers = {
        "claude-vscode": lambda: claude_integration.configure(
            claude_integration.settings_path(),
            url,
            token,
        ),
        "claude-desktop": lambda: claude_desktop_integration.configure(
            claude_desktop_integration.config_root(),
            url,
            token,
            disconnect_path=claude_desktop_disconnect_path(),
        ),
        "jetbrains-acp": lambda: jetbrains_acp_integration.configure(
            jetbrains_acp_integration.config_path(), url, token
        ),
    }
    result: dict[str, JsonObject] = {}
    for name, read in readers.items():
        try:
            status = read()
            result[name] = {"status": "available", "connected": status["connected"]}
            if "disconnect_pending" in status:
                result[name]["disconnect_pending"] = status["disconnect_pending"]
        except OSError, ValueError:
            result[name] = {"status": "unavailable", "connected": None}
    return result


def probe_harness(binary: str, args: tuple[str, ...]) -> dict[str, Any]:
    path = shutil.which(binary)
    result: JsonObject = {
        "installed": path is not None,
        "version": None,
        "status": "not_installed",
    }
    if path is None:
        return result
    try:
        probe = subprocess.run(
            [path, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        if probe.returncode != 0:
            result["status"] = "failed"
            return result
        output = f"{probe.stdout.strip()}\n{probe.stderr}"
        match = _VERSION.search(output)
        result["version"] = match[1] if match else None
        result["status"] = "available" if match else "unrecognized_version"
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
    except OSError:
        result["status"] = "unavailable"
    except ValueError:
        result["status"] = "unrecognized_version"
    return result


def harness_report() -> dict[str, Any]:
    result = {}
    from gravityroute.cli.launchers.runner import HarnessSpec

    for name in HARNESS_NAMES:
        module = importlib.import_module(f"gravityroute.cli.launchers.{name}")
        spec: object = getattr(module, "SPEC", None)
        if not isinstance(spec, HarnessSpec):
            raise TypeError(f"Invalid harness specification for {name}")
        args = (
            tuple(spec.compatibility_check.args)
            if spec.compatibility_check
            else ("--version",)
        )
        result[name] = probe_harness(spec.binary_name, args)
    return result


def model_discovery_report(settings: Settings) -> dict[str, Any]:
    """Read a safe snapshot from an existing local server without refreshing it."""
    unavailable = {"status": "unavailable", "source": "running_server"}
    try:
        url = local_proxy_root_url(settings)
        if urlsplit(url).hostname not in {"127.0.0.1", "localhost", "::1"}:
            return unavailable
        response = httpx.get(
            f"{url}/admin/api/status",
            timeout=2.0,
            trust_env=False,
            follow_redirects=False,
        )
        response.raise_for_status()
        payload: JsonValue = response.json()
    except httpx.HTTPError, httpx.InvalidURL, ValueError:
        return unavailable
    if not isinstance(payload, dict) or payload.get("status") != "running":
        return unavailable
    startup = payload.get("startup")
    if not isinstance(startup, dict):
        return unavailable
    states, errors = startup.get("providers"), startup.get("provider_errors")
    if not isinstance(states, dict) or not isinstance(errors, dict):
        return unavailable
    providers = {}
    for provider_id, state in states.items():
        if provider_id not in PROVIDER_CATALOG and not re.fullmatch(
            r"custom_[a-f0-9]{32}", provider_id
        ):
            continue
        if state not in ("starting", "ready", "failed", "unavailable"):
            continue
        row = {"state": state}
        if state == "failed":
            row["message"] = safe_discovery_failure_message(errors.get(provider_id))
        providers[provider_id] = row
    return {"status": "available", "source": "running_server", "providers": providers}


def collect_report() -> dict[str, Any]:
    configuration = {
        "source": "saved_config_with_process_overrides",
        "status": "available",
    }
    errors: list[dict[str, str]] = []
    report: JsonObject = {
        "version": package_version(),
        "system": {
            "os": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "python_version": platform.python_version(),
            "python_implementation": platform.python_implementation(),
        },
        "configuration": configuration,
        "providers": None,
        "runtime": None,
        "model_routing": None,
        "reasoning": None,
        "web_tools": None,
        "integrations": None,
        "harnesses": {},
        "model_discovery": {"status": "unavailable", "source": "running_server"},
        "errors": errors,
    }
    store = ManagedConfigStore()
    try:
        if not store.path.is_file():
            raise FileNotFoundError
        settings = store.read().settings
    except FileNotFoundError:
        configuration["status"] = "missing"
    except ValueError:
        configuration["status"] = "invalid"
    except OSError:
        configuration["status"] = "unavailable"
    else:
        accounts = {"openai": saved_connection_state()}
        copilot = CopilotAuthManager().status().state.value
        accounts["github_copilot"] = (
            copilot if copilot in {"connected", "disconnected"} else "unavailable"
        )
        report.update(settings_report(settings, accounts))
        report["model_discovery"] = model_discovery_report(settings)
        integrations = integration_report(settings)
        report["integrations"] = integrations
        for name, state in accounts.items():
            if state not in {"connected", "disconnected"}:
                errors.append({"section": f"providers.{name}", "code": "unavailable"})
        for name, status in integrations.items():
            if status["status"] != "available":
                errors.append(
                    {"section": f"integrations.{name}", "code": "unavailable"}
                )
    if configuration["status"] != "available":
        errors.append({"section": "configuration", "code": configuration["status"]})
    report["harnesses"] = harness_report()
    return report
