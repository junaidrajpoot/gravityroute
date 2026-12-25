"""One setup, execution, and cleanup path for installed native harnesses."""

import os
import re
import secrets
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field

from gravityroute.config.loader import get_settings
from gravityroute.config.server_urls import local_admin_url, local_proxy_root_url
from gravityroute.config.settings import Settings
from gravityroute.harnesses.launch import NativeCheck, PreparedLaunch
from gravityroute.harnesses.resources import LaunchResources

from .common import ensure_proxy_available, resolve_client_binary, run_client_process


@dataclass(frozen=True, slots=True)
class LaunchContext:
    binary_path: str
    settings: Settings = field(repr=False)
    proxy_root_url: str
    auth_token: str = field(repr=False)
    base_env: Mapping[str, str] = field(repr=False)
    launch_id: str = field(default_factory=lambda: secrets.token_hex(16))


@dataclass(frozen=True, slots=True)
class HarnessSpec:
    binary_name: str
    display_name: str
    install_hint: str
    configure: Callable[[LaunchContext, list[str], LaunchResources], PreparedLaunch]
    compatibility_check: NativeCheck | None = None


class LaunchError(Exception):
    def __init__(self, message: str, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def version_at_least(
    output: str, pattern: re.Pattern[str], minimum: tuple[int, int, int]
) -> bool:
    match = pattern.search(output)
    return match is not None and tuple(map(int, match.groups())) >= minimum


def _check_native(
    binary_path: str,
    check: NativeCheck,
    env: Mapping[str, str],
    *,
    exit_code: int,
    install_hint: str = "",
) -> None:
    try:
        result = subprocess.run(
            [binary_path, *check.args],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=check.timeout_seconds,
            env=dict(env),
        )
        if result.returncode == 0 and check.accepts(result.stdout):
            return
    except OSError, subprocess.TimeoutExpired:
        pass
    message = check.failure_message
    if install_hint:
        message += f"\n{install_hint}"
    raise LaunchError(message, exit_code)


def launch_harness(spec: HarnessSpec, argv: Sequence[str] | None = None) -> None:
    """Prepare the GravityRoute connection and leave command semantics to the harness."""

    args = list(sys.argv[1:] if argv is None else argv)
    base_env = dict(os.environ)
    auth_token = base_env.get("ANTHROPIC_AUTH_TOKEN", "")
    stage = "load settings"
    try:
        binary_path = resolve_client_binary(
            binary_name=spec.binary_name,
            display_name=spec.display_name,
            install_hint=spec.install_hint,
        )
        if spec.compatibility_check:
            _check_native(
                binary_path,
                spec.compatibility_check,
                base_env,
                exit_code=126,
                install_hint=spec.install_hint,
            )
        settings = get_settings()
        auth_token = settings.proxy_auth_token.strip()
        if not auth_token:
            raise LaunchError("GravityRoute proxy authentication token is empty.")
        proxy_root_url = local_proxy_root_url(settings)
        started_server: list[bool] = []
        if error := ensure_proxy_available(
            proxy_root_url,
            env=base_env,
            on_started=lambda: started_server.append(True),
        ):
            raise LaunchError(error)
        # A server this launcher started opens Admin itself once it is ready.
        show_admin(settings, open_browser=not started_server)
        context = LaunchContext(
            binary_path, settings, proxy_root_url, auth_token, base_env
        )
        with ExitStack() as stack:
            stage = "prepare configuration"
            prepared = spec.configure(context, args, LaunchResources(stack))
            if prepared.activation_check:
                _check_native(
                    binary_path, prepared.activation_check, prepared.env, exit_code=1
                )
            stage = "start process"
            run_client_process(
                command=prepared.command,
                env=prepared.env,
                binary_name=spec.binary_name,
                display_name=spec.display_name,
                install_hint=spec.install_hint,
            )
    except (LaunchError, OSError, ValueError) as exc:
        message = (
            str(exc)
            if isinstance(exc, LaunchError)
            else f"Could not {stage} for {spec.display_name}: {exc}"
        )
        if auth_token:
            message = message.replace(auth_token, "[redacted]")
        print(message, file=sys.stderr)
        raise SystemExit(exc.exit_code if isinstance(exc, LaunchError) else 1) from None


def show_admin(settings: Settings, *, open_browser: bool) -> None:
    """Print the Admin link and open it, unless Admin opening is turned off."""
    url = local_admin_url(settings)
    print(f"GravityRoute Admin: {url}", file=sys.stderr)
    if not open_browser or not settings.open_admin_browser:
        return
    try:
        if not webbrowser.open(url):
            print(f"Could not open a browser. Open {url} manually.", file=sys.stderr)
    except Exception as exc:  # A missing or broken browser must not stop Claude Code.
        print(f"Could not open {url}: {exc}", file=sys.stderr)
