"""Connect Antigravity's app, IDE and CLI to GravityRoute's gateway.

All three read ``~/.gemini/config/config.json``. Connecting sets only its
``gateway`` and ``models`` sections. Whatever was in them before is kept in a
private record, and disconnecting puts it back.
"""

import json
import threading
from pathlib import Path
from typing import cast

from gravityroute.core.json_types import JsonObject

from .config_file import atomic_write_text, decode_json

_SECTIONS = ("gateway", "models")
_RECORD_VERSION = 1
# Admin actions and automatic model updates can touch the files at once.
_LOCK = threading.Lock()


def config_path() -> Path:
    return Path.home() / ".gemini/config/config.json"


def _read(path: Path) -> JsonObject:
    try:
        source = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    # Antigravity creates some of its config files empty.
    if not source.strip():
        return {}
    document = decode_json(source)
    if not isinstance(document, dict):
        raise ValueError("Expected a JSON object")
    return cast(JsonObject, document)


def _write(path: Path, document: JsonObject) -> None:
    # The file carries the local gateway token, so keep it private.
    atomic_write_text(
        path,
        json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        private=True,
    )


def _read_record(path: Path) -> JsonObject | None:
    record = _read(path)
    if not record:
        return None
    if (
        record.get("version") != _RECORD_VERSION
        or not isinstance(record.get("urls"), list)
        or not isinstance(record.get("previous"), dict)
    ):
        raise ValueError("Invalid Antigravity connection record")
    return record


def _owned(document: JsonObject, record: JsonObject | None) -> bool:
    """Whether the gateway in the file is still the one GravityRoute wrote."""
    gateway = document.get("gateway")
    return (
        record is not None
        and isinstance(gateway, dict)
        and gateway.get("enabled") is True
        and gateway.get("url") in cast(list[object], record["urls"])
    )


def _status(path: Path, connected: bool) -> JsonObject:
    return {"connected": connected, "paths": {"antigravity_config": str(path)}}


def _apply(
    path: Path,
    record_path: Path,
    document: JsonObject,
    record: JsonObject | None,
    url: str,
    token: str,
    models: JsonObject,
) -> bool:
    if not token:
        raise ValueError("The gateway needs a token")
    owned = _owned(document, record)
    current = document.get("gateway")
    current_url = current.get("url") if isinstance(current, dict) else None
    previous: JsonObject
    if owned and record is not None:
        previous = cast(JsonObject, record["previous"])
    elif current_url == url:
        previous = {}  # Our own settings, left behind without their record.
    else:
        previous = {key: document[key] for key in _SECTIONS if key in document}
    gateway: JsonObject = {
        "enabled": True,
        "url": url,
        "apiKey": token,
        "wireProtocol": "openai",
    }
    if (
        owned
        and document.get("gateway") == gateway
        and document.get("models") == models
    ):
        return False
    # Record first: a crash in between must never lose the user's own values.
    # It names the old address too, so either version of the file is still ours.
    urls = [url, current_url] if owned and current_url != url else [url]
    new_record = cast(
        JsonObject, {"version": _RECORD_VERSION, "urls": urls, "previous": previous}
    )
    if new_record != record:
        _write(record_path, new_record)
    try:
        _write(path, {**document, "gateway": gateway, "models": models})
    except OSError:
        if not owned:
            record_path.unlink(missing_ok=True)
        raise
    return True


def status(path: Path, record_path: Path) -> JsonObject:
    with _LOCK:
        path = path.resolve()
        return _status(path, _owned(_read(path), _read_record(record_path)))


def connect(
    path: Path, record_path: Path, url: str, token: str, models: JsonObject
) -> JsonObject:
    with _LOCK:
        path = path.resolve()
        document = _read(path)
        record = _read_record(record_path)
        _apply(path, record_path, document, record, url, token, models)
        return _status(path, True)


def refresh_connected(
    path: Path, record_path: Path, url: str, token: str, models: JsonObject
) -> bool:
    """Send new models or connection details, only while still connected."""
    with _LOCK:
        record = _read_record(record_path)
        if record is None:
            return False
        path = path.resolve()
        document = _read(path)
        if not _owned(document, record):
            return False
        return _apply(path, record_path, document, record, url, token, models)


def disconnect(path: Path, record_path: Path) -> JsonObject:
    """Restore the earlier sections, unless something else replaced ours."""
    with _LOCK:
        path = path.resolve()
        record = _read_record(record_path)
        document = _read(path)
        if record is not None:
            if _owned(document, record):
                previous = cast(JsonObject, record["previous"])
                restored = {
                    key: value
                    for key, value in document.items()
                    if key not in _SECTIONS
                }
                _write(path, {**restored, **previous})
            record_path.unlink(missing_ok=True)
        return _status(path, False)
