"""Anthropic settings share the standard masked configuration boundary."""

from gravityroute.config.admin.manifest import FIELD_BY_KEY
from gravityroute.config.loader import ManagedConfigStore, settings_from_env
from gravityroute.config.provider_catalog import PROVIDER_CATALOG
from gravityroute.providers.runtime.config import (
    build_provider_config,
    has_provider_configuration,
)


def test_save_remove_workspace_optional_and_local_token_independent() -> None:
    store = ManagedConfigStore()
    store.initialize({})
    values = dict(store.read({}).managed) | {
        "ANTHROPIC_API_KEY": "upstream-key",
        "ANTHROPIC_WORKSPACE_ID": "wrkspc_test",
        "ANTHROPIC_PROXY": "http://localhost:8888",
        "ANTHROPIC_AUTH_TOKEN": "proxy-token",
    }
    store.commit(values)
    settings = store.read({}).settings
    descriptor = PROVIDER_CATALOG["anthropic"]
    config = build_provider_config(descriptor, settings)
    assert config.api_key == "upstream-key"
    assert config.proxy == "http://localhost:8888"
    assert settings.proxy_auth_token == "proxy-token"
    assert has_provider_configuration(
        descriptor, settings_from_env({"ANTHROPIC_API_KEY": "upstream-key"})
    )
    assert FIELD_BY_KEY["ANTHROPIC_API_KEY"].secret
    assert FIELD_BY_KEY["ANTHROPIC_WORKSPACE_ID"].provider_ids == ("anthropic",)
    values.pop("ANTHROPIC_API_KEY")
    store.commit(values)
    assert not has_provider_configuration(descriptor, store.read({}).settings)
