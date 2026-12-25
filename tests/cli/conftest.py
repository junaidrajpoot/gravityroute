"""Launcher tests exercise public entrypoints without native processes or network."""

import io
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.request import Request

import pytest

from gravityroute.cli import local_http
from gravityroute.config.loader import ManagedConfigStore


class JsonResponse(io.BytesIO):
    status = 200


@dataclass
class LaunchCapture:
    requests: list[Request] = field(default_factory=list)
    probes: list[list[str]] = field(default_factory=list)
    commands: list[list[str]] = field(default_factory=list)
    environments: list[dict[str, str]] = field(default_factory=list)
    health_error: Exception | None = None
    on_start: Callable[[list[str], Mapping[str, str]], None] | None = None
    exit_code: int = 23

    def open(self, request: Request, *, timeout: float) -> JsonResponse:
        self.requests.append(request)
        if request.full_url.endswith("/health"):
            if self.health_error:
                raise self.health_error
            return JsonResponse(b"{}")
        raise AssertionError(f"Unexpected launcher request: {request.full_url}")

    def probe(
        self, command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        self.probes.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    def start(self, command: list[str], *, env: Mapping[str, str]) -> object:
        self.commands.append(command)
        self.environments.append(dict(env))
        if self.on_start:
            self.on_start(command, env)
        capture = self

        class Process:
            pid = 0

            def wait(self) -> int:
                return capture.exit_code

        return Process()


@pytest.fixture
def launch_capture(monkeypatch: pytest.MonkeyPatch) -> LaunchCapture:
    from gravityroute.cli.launchers import common

    capture = LaunchCapture()
    store = ManagedConfigStore()
    store.initialize({})
    store.commit(
        dict(store.read({}).managed) | {"ANTHROPIC_AUTH_TOKEN": "launcher-test-token"}
    )
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "8182")
    monkeypatch.setenv("MODEL", "nvidia_nim/catalog-model:variant")

    def replace_which(name: str):
        return name

    monkeypatch.setattr(common.shutil, "which", replace_which)
    monkeypatch.setattr(local_http._DIRECT_OPENER, "open", capture.open)
    monkeypatch.setattr(subprocess, "run", capture.probe)
    monkeypatch.setattr(subprocess, "Popen", capture.start)
    return capture
