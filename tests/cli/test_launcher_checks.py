"""One bootstrap contract for the installed Claude Code launcher."""

from unittest.mock import patch

import pytest

from gravityroute.cli.launchers import common, runner
from tests.cli.conftest import LaunchCapture
from tests.cli.test_launcher_workflow import launch


def test_missing_binary_does_not_read_settings(
    launch_capture: LaunchCapture, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch.object(common.shutil, "which", return_value=None),
        patch.object(runner, "get_settings") as settings,
    ):
        launch("claude", [], exit_code=127)
    settings.assert_not_called()
    assert not launch_capture.requests
    assert "Install" in capsys.readouterr().err


def test_settings_are_loaded_once_for_a_launch(launch_capture: LaunchCapture) -> None:
    with patch.object(runner, "get_settings", wraps=runner.get_settings) as settings:
        launch("claude", [])
    settings.assert_called_once_with()


def test_empty_token_stops_before_network(launch_capture: LaunchCapture) -> None:
    settings = runner.get_settings().model_copy(update={"proxy_auth_token": "  "})
    with patch.object(runner, "get_settings", return_value=settings):
        launch("claude", [], exit_code=1)
    assert not launch_capture.requests
