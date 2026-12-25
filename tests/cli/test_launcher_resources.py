"""Observe launcher resources while children run and after launch scopes unwind."""

import os
from contextlib import ExitStack
from unittest.mock import Mock, patch

import pytest

from gravityroute.cli.launchers import common
from gravityroute.config.paths import launcher_temp_dir_path
from gravityroute.harnesses.resources import LaunchResources
from tests.cli.conftest import LaunchCapture
from tests.cli.test_launcher_workflow import launch, launcher


def test_private_files_live_until_scope_exit() -> None:
    with ExitStack() as stack:
        path = LaunchResources(stack).write_json("settings/config.json", {"a": 1})
        assert path.is_file()
        if os.name != "nt":
            assert path.stat().st_mode & 0o777 == 0o600
            assert path.parent.parent.stat().st_mode & 0o777 == 0o700
    assert not path.exists()
    assert list(launcher_temp_dir_path().iterdir()) == []


def test_interrupt_kills_and_waits_for_registered_child(
    launch_capture: LaunchCapture,
) -> None:
    process = Mock(pid=12345)
    process.wait.side_effect = (KeyboardInterrupt(), 0)
    events: list[str] = []

    def kill(pid: int):
        assert pid == 12345
        events.append("kill")

    def register(pid: object):
        return events.append("register")

    def unregister(pid: object):
        return events.append("unregister")

    with (
        patch.object(common.subprocess, "Popen", return_value=process),
        patch.object(common, "register_pid", side_effect=register),
        patch.object(common, "kill_pid_tree_best_effort", side_effect=kill),
        patch.object(common, "unregister_pid", side_effect=unregister),
        pytest.raises(KeyboardInterrupt),
    ):
        launcher("claude")([])
    assert events == ["register", "kill", "unregister"]
    assert process.wait.call_count == 2


def test_claude_launch_allocates_no_directory(launch_capture: LaunchCapture) -> None:
    launch("claude", [])
    assert not launcher_temp_dir_path().exists()
