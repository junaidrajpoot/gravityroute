"""Claude owns permission options and prompt interpretation."""

import json
import os
from pathlib import Path

import pytest

from gravityroute.core.json_types import JsonObject
from tests.cli.conftest import LaunchCapture
from tests.cli.test_launcher_workflow import launch
from tests.wire_payload import decode_object


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--permission-mode", "auto", "fix tests"],
        ["--permission-mode=acceptEdits", "fix tests"],
        ["--dangerously-skip-permissions", "fix tests"],
        ["--permission-mode"],
        ["--", "--permission-mode=auto"],
        ["explain --permission-mode auto"],
    ],
)
def test_claude_owns_permission_selection(
    args: list[str], launch_capture: LaunchCapture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_AUTO_MODE_SERVER", raising=False)
    launch("claude", args)
    assert launch_capture.commands == [["claude", *args]]
    env = launch_capture.environments[0]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8182"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "launcher-test-token"
    assert env["CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY"] == "1"
    assert env["CLAUDE_CODE_DISABLE_ADVISOR_TOOL"] == "1"
    assert "CLAUDE_CODE_AUTO_MODE_SERVER" not in env
    # Claude drops host-managed credentials from background agents.
    assert "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST" not in env


@pytest.mark.parametrize(
    "settings",
    [
        "config/settings.json",
        "project/.claude/settings.json",
        "project/.claude/settings.local.json",
    ],
)
def test_claude_overrides_settings_env_that_routes_elsewhere(
    settings: str,
    launch_capture: LaunchCapture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "project").mkdir()
    monkeypatch.chdir(tmp_path / "project")
    path = tmp_path / settings
    path.parent.mkdir(parents=True, exist_ok=True)
    original = json.dumps(
        {
            "env": {
                "ANTHROPIC_BASE_URL": "http://127.0.0.1:3456",
                "ANTHROPIC_API_BASE_URL": "http://127.0.0.1:3456",
                "ANTHROPIC_MODEL": "NVIDIA/nvidia/nemotron",
                "ANTHROPIC_DEFAULT_OPUS_MODEL": "router/opus",
                "ANTHROPIC_API_KEY": "router-key",
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "API_TIMEOUT_MS": "1000",
            }
        }
    )
    path.write_text(original, encoding="utf-8")
    seen: list[JsonObject] = []

    def read_settings(command: list[str], _env: object) -> None:
        settings_file = Path(command[command.index("--settings") + 1])
        seen.append(decode_object(settings_file.read_text(encoding="utf-8")))

    launch_capture.on_start = read_settings
    launch("claude", ["--resume"], exit_code=launch_capture.exit_code)

    command = launch_capture.commands[0]
    assert command[1] == "--settings" and command[3:] == ["--resume"]
    assert not Path(command[2]).exists()  # Deleted when Claude Code exits.
    proxy = "http://127.0.0.1:8182"
    assert seen == [
        {
            "env": {
                "ANTHROPIC_BASE_URL": proxy,
                "ANTHROPIC_API_BASE_URL": proxy,
                "ANTHROPIC_MODEL": "default",
                "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6",
                "ANTHROPIC_API_KEY": "launcher-test-token",
                "CLAUDE_CODE_USE_BEDROCK": "0",
            }
        }
    ]
    assert path.read_text(encoding="utf-8") == original  # Never edited.
    error = capsys.readouterr().err
    assert "this session uses GravityRoute instead" in error
    assert f"{path}: ANTHROPIC_BASE_URL" in error


def test_claude_refuses_when_settings_flag_is_already_used(
    launch_capture: LaunchCapture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    settings = tmp_path / "config/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        json.dumps({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:3456"}}),
        encoding="utf-8",
    )
    launch("claude", ["--settings", "mine.json"], exit_code=1)
    assert launch_capture.commands == []
    assert "--settings is already in use" in capsys.readouterr().err


@pytest.mark.parametrize(
    "source",
    [
        '{"env": {"API_TIMEOUT_MS": "1000", "CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"}}',
        '["not", "settings"]',
        "{",
    ],
)
def test_claude_starts_when_settings_do_not_route_requests(
    source: str,
    launch_capture: LaunchCapture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config").mkdir()
    (tmp_path / "config/settings.json").write_text(source, encoding="utf-8")
    launch("claude", [])
    assert launch_capture.commands == [["claude"]]


@pytest.mark.parametrize("retry_value", [None, "1"])
def test_claude_launch_extends_waiting_without_changing_retries(
    launch_capture: LaunchCapture,
    monkeypatch: pytest.MonkeyPatch,
    retry_value: str | None,
) -> None:
    expected = {
        "CLAUDE_ENABLE_STREAM_WATCHDOG": "0",
        "CLAUDE_ENABLE_BYTE_WATCHDOG": "0",
        "API_FORCE_IDLE_TIMEOUT": "0",
        "API_TIMEOUT_MS": "2147483647",
    }
    for name in expected:
        monkeypatch.setenv(name, "1")
    retry_keys = (
        "CLAUDE_CODE_MAX_RETRIES",
        "CLAUDE_CODE_RETRY_WATCHDOG",
        "CLAUDE_CODE_NONSTREAMING_TIMEOUT_RETRIES",
    )
    for name in retry_keys:
        if retry_value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, retry_value)
    monkeypatch.setenv("BASH_DEFAULT_TIMEOUT_MS", "120000")

    launch("claude", [])

    env = launch_capture.environments[0]
    assert {name: env[name] for name in expected} == expected
    assert env["BASH_DEFAULT_TIMEOUT_MS"] == "120000"
    for name in retry_keys:
        if retry_value is None:
            assert name not in env
        else:
            assert env[name] == retry_value
    for name in expected:
        assert os.environ[name] == "1"
