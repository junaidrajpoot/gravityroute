"""Uninstalling gives Antigravity its own settings back first."""

import json

import pytest

from gravityroute.config.paths import antigravity_connection_path
from gravityroute.harnesses import antigravity_integration as antigravity
from gravityroute.harnesses.integration_cleanup import (
    IntegrationCleanupError,
    disconnect_integrations,
)


def test_cleanup_restores_the_config_and_can_repeat() -> None:
    path = antigravity.config_path()
    path.parent.mkdir(parents=True)
    path.write_text('{"plugins": {}}')
    antigravity.connect(path, antigravity_connection_path(), "http://x", "t", {})
    disconnect_integrations()
    disconnect_integrations()
    assert json.loads(path.read_text()) == {"plugins": {}}


def test_cleanup_without_a_connection_touches_nothing() -> None:
    path = antigravity.config_path()
    path.parent.mkdir(parents=True)
    path.write_text("not json")
    disconnect_integrations()
    assert path.read_text() == "not json"


def test_cleanup_failure_keeps_the_record() -> None:
    path, record = antigravity.config_path(), antigravity_connection_path()
    antigravity.connect(path, record, "http://x", "secret-token", {})
    path.write_text("not json")
    with pytest.raises(IntegrationCleanupError) as error:
        disconnect_integrations()
    assert "secret-token" not in str(error.value)
    assert record.exists()
