"""Antigravity's shared config file keeps everything GravityRoute does not own."""

import json
import os
from pathlib import Path

import pytest

from gravityroute.core.json_types import JsonObject
from gravityroute.harnesses import antigravity_integration as antigravity
from tests.wire_payload import decode_object, object_payload

URL = "http://127.0.0.1:8790"
TOKEN = "local-token"
MODELS: JsonObject = {"defaultModelId": "gr-default", "list": [], "tiers": {}}
USER_SETTINGS: JsonObject = {
    "plugins": {"swarm": {"enabled": True}},
    "userSettings": {"permissionPreset": "kept"},
}
OTHER_GATEWAY: JsonObject = {"enabled": True, "url": "https://other", "apiKey": "own"}


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    return tmp_path / "gemini/config.json", tmp_path / "state/record.json"


def write(path: Path, document: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


def read(path: Path) -> JsonObject:
    return decode_object(path.read_text())


@pytest.mark.parametrize(
    "before",
    [
        USER_SETTINGS,
        {**USER_SETTINGS, "gateway": OTHER_GATEWAY, "models": {"defaultModelId": "x"}},
    ],
)
def test_disconnect_restores_what_was_there_before(
    files: tuple[Path, Path], before: JsonObject
) -> None:
    path, record = files
    write(path, before)
    assert antigravity.connect(path, record, URL, TOKEN, MODELS)["connected"] is True
    connected = read(path)
    assert connected["gateway"] == {
        "enabled": True,
        "url": URL,
        "apiKey": TOKEN,
        "wireProtocol": "openai",
    }
    assert connected["models"] == MODELS
    assert connected["userSettings"] == USER_SETTINGS["userSettings"]
    assert antigravity.status(path, record)["connected"] is True
    # Settings Antigravity saves while connected survive disconnecting.
    write(path, {**connected, "sidecars": {"added": 1}})
    assert antigravity.disconnect(path, record)["connected"] is False
    assert read(path) == {**before, "sidecars": {"added": 1}}
    assert not record.exists()


@pytest.mark.parametrize("source", [None, "", "\n"])
def test_missing_or_empty_config_can_connect(
    files: tuple[Path, Path], source: str | None
) -> None:
    path, record = files
    if source is not None:
        path.parent.mkdir(parents=True)
        path.write_text(source)
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    assert set(read(path)) == {"gateway", "models"}
    antigravity.disconnect(path, record)
    assert read(path) == {}


def test_reconnecting_keeps_the_first_saved_values(files: tuple[Path, Path]) -> None:
    path, record = files
    write(path, {"gateway": OTHER_GATEWAY})
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    antigravity.connect(path, record, "http://127.0.0.1:9000", "new", MODELS)
    antigravity.disconnect(path, record)
    assert read(path) == {"gateway": OTHER_GATEWAY}


def test_refresh_updates_only_a_live_connection(files: tuple[Path, Path]) -> None:
    path, record = files
    write(path, USER_SETTINGS)
    assert not antigravity.refresh_connected(path, record, URL, TOKEN, MODELS)
    assert read(path) == USER_SETTINGS

    antigravity.connect(path, record, URL, TOKEN, MODELS)
    before = path.stat().st_mtime_ns
    assert not antigravity.refresh_connected(path, record, URL, TOKEN, MODELS)
    assert path.stat().st_mtime_ns == before

    changed: JsonObject = {**MODELS, "defaultModelId": "gr-opus"}
    new_url = "http://127.0.0.1:9000"
    assert antigravity.refresh_connected(path, record, new_url, "new", changed)
    assert object_payload(read(path)["gateway"])["url"] == new_url
    assert read(path)["models"] == changed
    assert antigravity.status(path, record)["connected"] is True


def test_another_gateway_is_never_overwritten_or_removed(
    files: tuple[Path, Path],
) -> None:
    path, record = files
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    write(path, {"gateway": OTHER_GATEWAY})
    assert antigravity.status(path, record)["connected"] is False
    assert not antigravity.refresh_connected(path, record, URL, TOKEN, MODELS)
    antigravity.disconnect(path, record)
    assert read(path) == {"gateway": OTHER_GATEWAY}


def test_interrupted_address_change_can_still_be_disconnected(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, record = files
    write(path, USER_SETTINGS)
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    real = antigravity.atomic_write_text

    def fail_on_config(target: Path, content: str, *, private: bool = False) -> None:
        if target == path.resolve():
            raise PermissionError
        real(target, content, private=private)

    monkeypatch.setattr(antigravity, "atomic_write_text", fail_on_config)
    with pytest.raises(PermissionError):
        antigravity.refresh_connected(path, record, "http://new", TOKEN, MODELS)
    monkeypatch.setattr(antigravity, "atomic_write_text", real)
    assert antigravity.status(path, record)["connected"] is True
    antigravity.disconnect(path, record)
    assert read(path) == USER_SETTINGS


def test_failed_first_connect_leaves_no_record(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, record = files
    write(path, USER_SETTINGS)
    real = antigravity.atomic_write_text

    def fail_on_config(target: Path, content: str, *, private: bool = False) -> None:
        if target == path.resolve():
            raise PermissionError
        real(target, content, private=private)

    monkeypatch.setattr(antigravity, "atomic_write_text", fail_on_config)
    with pytest.raises(PermissionError):
        antigravity.connect(path, record, URL, TOKEN, MODELS)
    assert not record.exists()
    assert read(path) == USER_SETTINGS


def test_lost_record_does_not_make_the_connection_permanent(
    files: tuple[Path, Path],
) -> None:
    path, record = files
    write(path, USER_SETTINGS)
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    record.unlink()
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    antigravity.disconnect(path, record)
    assert read(path) == USER_SETTINGS


@pytest.mark.parametrize("source", ["{broken", "[]", '{"a": 1, "a": 2}'])
def test_unreadable_config_is_left_alone(files: tuple[Path, Path], source: str) -> None:
    path, record = files
    path.parent.mkdir(parents=True)
    path.write_text(source)
    with pytest.raises(ValueError):
        antigravity.connect(path, record, URL, TOKEN, MODELS)
    assert path.read_text() == source
    assert not record.exists()


def test_empty_token_is_rejected(files: tuple[Path, Path]) -> None:
    path, record = files
    with pytest.raises(ValueError):
        antigravity.connect(path, record, URL, "", MODELS)
    assert not path.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_files_holding_tokens_are_private(files: tuple[Path, Path]) -> None:
    path, record = files
    write(path, {"gateway": OTHER_GATEWAY})
    path.chmod(0o644)
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    assert path.stat().st_mode & 0o777 == 0o600
    assert record.stat().st_mode & 0o777 == 0o600


def test_symlinked_config_stays_a_symlink(
    files: tuple[Path, Path], tmp_path: Path
) -> None:
    path, record = files
    target = tmp_path / "dotfiles/config.json"
    write(target, USER_SETTINGS)
    path.parent.mkdir(parents=True)
    try:
        path.symlink_to(target)
    except OSError:
        pytest.skip("Symlinks are not available")
    antigravity.connect(path, record, URL, TOKEN, MODELS)
    assert path.is_symlink()
    assert "gateway" in read(target)
