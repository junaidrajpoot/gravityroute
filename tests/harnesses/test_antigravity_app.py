"""Restarting uses real processes started here, never the installed app."""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gravityroute.harnesses import antigravity_app

# The shared fixtures hide open apps from every other test.
_REAL_RUNNING_APPS = antigravity_app.running_apps

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")


def fake_app(root: Path, body: str) -> subprocess.Popen[bytes]:
    program = root / "Antigravity.app/Contents/MacOS/Antigravity"
    program.parent.mkdir(parents=True)
    source = root / "main.c"
    source.write_text(body)
    subprocess.run(["/usr/bin/cc", str(source), "-o", str(program)], check=True)
    ready = root / "ready"
    process = subprocess.Popen([str(program), str(ready)])
    deadline = time.monotonic() + 10
    while not ready.exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return process


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Record reopening, and hide every app that is not from this test."""
    calls: list[str] = []
    real_run, real_apps = subprocess.run, _REAL_RUNNING_APPS

    def run(command: list[str], **options: object) -> object:
        if command[0] == "/usr/bin/open":
            calls.append(command[1])
            return subprocess.CompletedProcess(command, 0)
        assert command[0] == "/bin/ps"
        return real_run(command, capture_output=True, text=True, check=True)

    def apps() -> tuple[antigravity_app.RunningApp, ...]:
        return tuple(app for app in real_apps() if tmp_path in app.bundle.parents)

    monkeypatch.setattr(antigravity_app.subprocess, "run", run)
    monkeypatch.setattr(antigravity_app, "running_apps", apps)
    return calls


def test_restart_quits_and_reopens(tmp_path: Path, request: pytest.FixtureRequest):
    process = fake_app(
        tmp_path,
        "#include <stdio.h>\n#include <unistd.h>\n"
        'int main(int c,char**v){fclose(fopen(v[1],"w"));pause();}',
    )
    calls: list[str] = request.getfixturevalue("opened")
    assert [app.pid for app in antigravity_app.running_apps()] == [process.pid]
    # Reap the child as launchd would, so it leaves the process list.
    reaper = threading.Thread(target=process.wait)
    reaper.start()
    assert antigravity_app.restart() == ["Antigravity"]
    reaper.join(5)
    assert calls == [str(tmp_path / "Antigravity.app")]


def test_an_app_that_stays_open_is_never_forced(
    tmp_path: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
):
    process = fake_app(
        tmp_path,
        "#include <signal.h>\n#include <stdio.h>\n#include <unistd.h>\n"
        "int main(int c,char**v){signal(SIGTERM,SIG_IGN);"
        'fclose(fopen(v[1],"w"));for(;;)pause();}',
    )
    calls: list[str] = request.getfixturevalue("opened")
    monkeypatch.setattr(antigravity_app, "QUIT_TIMEOUT_SECONDS", 0.6)
    try:
        with pytest.raises(antigravity_app.RestartError):
            antigravity_app.restart()
        assert process.poll() is None
        assert calls == []
    finally:
        os.kill(process.pid, signal.SIGKILL)
        process.wait()


def test_helpers_are_not_mistaken_for_the_app():
    line = (
        " 12 /Applications/Antigravity.app/Contents/Frameworks/"
        "Antigravity Helper.app/Contents/MacOS/Antigravity Helper"
    )
    assert antigravity_app._MAIN_PROCESS.match(line) is None
    ide = " 7 /Applications/Antigravity IDE.app/Contents/MacOS/Electron"
    match = antigravity_app._MAIN_PROCESS.match(ide)
    assert match is not None and match[3] == "Antigravity IDE"
