"""Give Claude Code sessions we do not launch the configured context window.

The Claude Desktop app's Code tab starts Claude Code itself, so it never sees the
environment our launcher sets. Every Claude Code surface does read the user's
``settings.json``, so while the Desktop integration is connected we keep two
values there: ``autoCompactWindow`` and ``env.CLAUDE_CODE_MAX_CONTEXT_TOKENS``.

Ownership is recorded next to our other integration state: we only change or
remove a value that is absent or still equal to what we wrote, so a user's own
setting always wins and is never deleted.
"""

import json
import os
from pathlib import Path
from typing import cast

from loguru import logger

from gravityroute.core.json_types import JsonObject
from gravityroute.harnesses.claude import auto_compact_window
from gravityroute.harnesses.config_file import atomic_write_text, decode_json

_WINDOW_KEY = "autoCompactWindow"
_ENV_KEY = "CLAUDE_CODE_MAX_CONTEXT_TOKENS"


def settings_path() -> Path:
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(root) if root else Path.home() / ".claude") / "settings.json"


def _read(path: Path) -> JsonObject | None:
    try:
        source = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    try:
        document = decode_json(source)
    except ValueError:
        return None
    return cast(JsonObject, document) if isinstance(document, dict) else None


def _owned(state_path: Path) -> dict[str, object]:
    try:
        value = decode_json(state_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return dict(value) if isinstance(value, dict) else {}


def _current(document: JsonObject) -> tuple[object, object]:
    env = document.get("env")
    return (
        document.get(_WINDOW_KEY),
        env.get(_ENV_KEY) if isinstance(env, dict) else None,
    )


def apply(context_window: int, state_path: Path, path: Path | None = None) -> bool:
    """Write the window where it is ours to write; return whether it changed."""
    path = path or settings_path()
    document = _read(path)
    if document is None:
        logger.warning("Claude settings at {} are not valid JSON; skipped", path)
        return False
    owned = _owned(state_path)
    window, env_window = _current(document)
    before = json.dumps(document, sort_keys=True)
    record: dict[str, object] = {}
    compact_at = auto_compact_window(context_window)
    if window is None or window == owned.get(_WINDOW_KEY):
        document[_WINDOW_KEY] = compact_at
        record[_WINDOW_KEY] = compact_at
    env = document.get("env")
    if env is None:
        new_env: JsonObject = {}
        env = document["env"] = new_env
    if isinstance(env, dict) and (
        env_window is None or env_window == owned.get(_ENV_KEY)
    ):
        env[_ENV_KEY] = str(context_window)
        record[_ENV_KEY] = str(context_window)
    if isinstance(env, dict) and not env:
        document.pop("env")
    changed = json.dumps(document, sort_keys=True) != before
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps(document, indent=2) + "\n")
    if record != owned:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(state_path, json.dumps(record, indent=2) + "\n")
    return changed


def remove(state_path: Path, path: Path | None = None) -> bool:
    """Remove only the values we wrote that the user has not changed since."""
    path = path or settings_path()
    owned = _owned(state_path)
    if not owned:
        return False
    document = _read(path)
    if document is None:
        return False
    window, env_window = _current(document)
    before = json.dumps(document, sort_keys=True)
    if _WINDOW_KEY in owned and window == owned[_WINDOW_KEY]:
        document.pop(_WINDOW_KEY, None)
    env = document.get("env")
    if isinstance(env, dict) and _ENV_KEY in owned and env_window == owned[_ENV_KEY]:
        env.pop(_ENV_KEY, None)
        if not env:
            document.pop("env")
    changed = json.dumps(document, sort_keys=True) != before
    if changed:
        atomic_write_text(path, json.dumps(document, indent=2) + "\n")
    state_path.unlink(missing_ok=True)
    return changed
