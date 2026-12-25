"""Regression tests for shared startup and native command ownership."""

import importlib
from collections.abc import Callable
from urllib.error import URLError

import pytest

from tests.cli.conftest import LaunchCapture

HARNESSES = ("agy",)


def launcher(name: str) -> Callable[[list[str]], None]:
    module = importlib.import_module(f"gravityroute.cli.launchers.{name}")
    entrypoint: object = getattr(module, "launch", None)
    assert callable(entrypoint)
    return entrypoint


def launch(name: str, args: list[str], exit_code: int = 23) -> None:
    with pytest.raises(SystemExit) as exc:
        launcher(name)(args)
    assert exc.value.code == exit_code


def test_help_receives_normal_gr_setup(launch_capture: LaunchCapture) -> None:
    launch("agy", ["--help"])
    assert launch_capture.requests[0].full_url == "http://127.0.0.1:8182/health"
    assert launch_capture.commands[0][-1] == "--help"
    assert len(launch_capture.requests) == 1


def test_help_does_not_bypass_failed_setup(launch_capture: LaunchCapture) -> None:
    launch_capture.health_error = URLError("test server is stopped")
    launch("agy", ["--help"], exit_code=1)
    assert not launch_capture.commands


def test_native_inputs_are_forwarded_without_gr_model_or_command_policy(
    launch_capture: LaunchCapture,
) -> None:
    args = [
        "--model",
        "future/model",
        "--model=another/model",
        "--future-option",
        "resume",
        "--",
        "--help",
        "--provider",
        "literal text",
    ]
    launch("agy", args)
    assert launch_capture.commands[0][-len(args) :] == args


def test_session_uses_only_the_gravityroute_gateway(
    launch_capture: LaunchCapture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "https://other.example")
    monkeypatch.setenv("AGY_LLM_GATEWAY_MODELS", "other/model")
    launch("agy", [])
    env = launch_capture.environments[0]
    assert env["AGY_LLM_GATEWAY_URL"] == "http://127.0.0.1:8182"
    assert env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"] == "openai"
    assert env["AGY_LLM_GATEWAY_API_KEY"]
    assert "AGY_LLM_GATEWAY_MODELS" not in env
