"""Claude Code plans for the configured context window (default 1M)."""

import json
from pathlib import Path

import pytest

from gravityroute.config.settings import Settings
from gravityroute.harnesses import claude_user_settings
from gravityroute.harnesses.claude import (
    build_claude_proxy_env,
    claude_ide_values,
)
from tests.wire_payload import decode_object


def test_default_window_is_one_million() -> None:
    assert Settings.model_validate({}).claude_context_window == 1_000_000
    env = build_claude_proxy_env(
        proxy_root_url="http://127.0.0.1:8082", auth_token="t", base_env={}
    )
    # The window Claude Code shows, and compaction at 90% of it.
    assert env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "1000000"
    assert env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "900000"


def test_configured_window_reaches_ide_values() -> None:
    values = claude_ide_values("http://127.0.0.1:8082", "t", 400_000)
    assert values["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "400000"
    assert values["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "360000"


@pytest.mark.parametrize("value", ["99999", "1000001"])
def test_window_bounds(value: str) -> None:
    with pytest.raises(ValueError):
        Settings.model_validate({"CLAUDE_CONTEXT_WINDOW": value})


def test_settings_file_round_trip_keeps_user_values(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    state = tmp_path / "state.json"
    path.write_text(json.dumps({"theme": "dark", "env": {"FOO": "1"}}))

    assert claude_user_settings.apply(1_000_000, state, path)
    document = decode_object(path.read_text())
    assert document["autoCompactWindow"] == 900_000
    assert document["env"] == {"FOO": "1", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "1000000"}

    # A new configured value replaces ours.
    claude_user_settings.apply(400_000, state, path)
    assert json.loads(path.read_text())["autoCompactWindow"] == 360_000

    assert claude_user_settings.remove(state, path)
    assert json.loads(path.read_text()) == {"theme": "dark", "env": {"FOO": "1"}}
    assert not state.exists()


def test_settings_file_never_overrides_a_user_choice(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    state = tmp_path / "state.json"
    path.write_text(json.dumps({"autoCompactWindow": 300_000}))

    claude_user_settings.apply(1_000_000, state, path)
    document = decode_object(path.read_text())
    assert document["autoCompactWindow"] == 300_000

    claude_user_settings.remove(state, path)
    assert json.loads(path.read_text()) == {"autoCompactWindow": 300_000}


def test_invalid_settings_file_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    assert not claude_user_settings.apply(1_000_000, tmp_path / "s.json", path)
    assert path.read_text() == "{not json"


def test_startup_sync_writes_and_removes_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gravityroute.runtime.integration_service import sync_claude_context

    claude_dir = tmp_path / "claude"
    claude_dir.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    state = tmp_path / "claude-context-window.json"

    def settings(enabled: bool) -> Settings:
        return Settings.model_validate(
            {"CLAUDE_SETTINGS_CONTEXT": enabled, "CLAUDE_CONTEXT_WINDOW": 1_000_000}
        )

    sync_claude_context(settings(True), state)
    document = decode_object((claude_dir / "settings.json").read_text())
    assert document["autoCompactWindow"] == 900_000
    assert document["env"] == {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "1000000"}

    sync_claude_context(settings(False), state)
    assert decode_object((claude_dir / "settings.json").read_text()) == {}
