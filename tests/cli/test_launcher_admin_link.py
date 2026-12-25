"""gr-claude shows the Admin page on every launch."""

import webbrowser

import pytest

from gravityroute.cli.launchers.runner import show_admin
from gravityroute.config.settings import Settings


def _settings(**values: str) -> Settings:
    return Settings.model_validate({"PORT": "8082", **values})


def test_reused_server_opens_admin_and_prints_link(
    capsys: pytest.CaptureFixture[str], _no_real_browser: list[str]
) -> None:
    show_admin(_settings(), open_browser=True)
    assert _no_real_browser == ["http://127.0.0.1:8082/admin"]
    assert "GravityRoute Admin: http://127.0.0.1:8082/admin" in capsys.readouterr().err


def test_server_started_by_the_launcher_opens_admin_itself(
    _no_real_browser: list[str],
) -> None:
    show_admin(_settings(), open_browser=False)
    assert _no_real_browser == []


def test_admin_opening_can_be_turned_off(
    capsys: pytest.CaptureFixture[str], _no_real_browser: list[str]
) -> None:
    show_admin(_settings(GR_OPEN_BROWSER="false"), open_browser=True)
    assert _no_real_browser == []
    assert "http://127.0.0.1:8082/admin" in capsys.readouterr().err


def test_a_broken_browser_never_stops_claude_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(_url: str, *_args: object, **_kwargs: object) -> bool:
        raise webbrowser.Error("no runnable browser")

    monkeypatch.setattr(webbrowser, "open", broken)
    show_admin(_settings(), open_browser=True)
    assert "Could not open" in capsys.readouterr().err
