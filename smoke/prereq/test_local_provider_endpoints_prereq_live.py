import pytest

from gravityroute.config.provider_catalog import PROVIDER_CATALOG
from gravityroute.providers.runtime.config import build_provider_config
from smoke.lib.config import SmokeConfig
from smoke.lib.local_providers import first_local_provider_model_id


@pytest.mark.live
@pytest.mark.smoke_target("lmstudio")
def test_lmstudio_models_endpoint_when_available(smoke_config: SmokeConfig) -> None:
    first_local_provider_model_id(
        "lmstudio",
        build_provider_config(
            PROVIDER_CATALOG["lmstudio"], smoke_config.settings
        ).base_url,
        timeout_s=smoke_config.timeout_s,
    )


@pytest.mark.live
@pytest.mark.smoke_target("llamacpp")
def test_llamacpp_models_endpoint_when_available(smoke_config: SmokeConfig) -> None:
    first_local_provider_model_id(
        "llamacpp",
        build_provider_config(
            PROVIDER_CATALOG["llamacpp"], smoke_config.settings
        ).base_url,
        timeout_s=smoke_config.timeout_s,
    )


@pytest.mark.live
@pytest.mark.smoke_target("ollama")
def test_ollama_models_endpoint_when_available(smoke_config: SmokeConfig) -> None:
    first_local_provider_model_id(
        "ollama",
        build_provider_config(
            PROVIDER_CATALOG["ollama"], smoke_config.settings
        ).base_url,
        timeout_s=smoke_config.timeout_s,
    )
