"""Restart open Antigravity windows so they read their changed settings.

Only macOS is supported: elsewhere the person reopens Antigravity themselves.
The app is asked to quit normally and is never forced, so it can save its work.
"""

import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

QUIT_TIMEOUT_SECONDS = 15.0
_POLL_SECONDS = 0.25
# The main process sits directly in the bundle; helpers live deeper inside it.
_MAIN_PROCESS = re.compile(
    r"^\s*(\d+)\s+(/.*?/(Antigravity(?: IDE)?)\.app)/Contents/MacOS/[^/]+$"
)


class RestartError(RuntimeError):
    """Antigravity did not close, so it was left as it is."""


@dataclass(frozen=True, slots=True)
class RunningApp:
    pid: int
    bundle: Path
    name: str


def can_restart() -> bool:
    return sys.platform == "darwin"


def running_apps() -> tuple[RunningApp, ...]:
    if not can_restart():
        return ()
    listing = subprocess.run(
        ["/bin/ps", "-axo", "pid=,comm="],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    ).stdout
    return tuple(
        RunningApp(int(match[1]), Path(match[2]), match[3])
        for line in listing.splitlines()
        if (match := _MAIN_PROCESS.match(line))
    )


def restart() -> list[str]:
    """Quit and reopen every open Antigravity app; return their names."""
    apps = running_apps()
    for app in apps:
        try:
            os.kill(app.pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
    waiting = {app.pid for app in apps}
    deadline = time.monotonic() + QUIT_TIMEOUT_SECONDS
    while waiting and time.monotonic() < deadline:
        time.sleep(_POLL_SECONDS)
        waiting &= {app.pid for app in running_apps()}
    for app in apps:
        if app.pid not in waiting:
            subprocess.run(["/usr/bin/open", str(app.bundle)], timeout=15, check=True)
    if waiting:
        raise RestartError
    return [app.name for app in apps]
