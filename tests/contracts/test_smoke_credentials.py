"""Smoke boundaries consume and protect ordered provider credentials."""

import json

import pytest

from gravityroute.config.provider_catalog import PROVIDER_CATALOG
from smoke.lib.config import redacted


@pytest.mark.parametrize(
    "key",
    sorted(
        {
            descriptor.credential_env
            for descriptor in PROVIDER_CATALOG.values()
            if descriptor.credential_env
        }
    ),
)
def test_smoke_redaction_expands_every_catalog_credential_collection(key: str) -> None:
    first, second = "private-primary-key", "private-primary-key-with-suffix"
    encoded = json.dumps([first, second])
    message = f"{first}; {second}; {encoded}"
    assert redacted(message, {key: encoded}) == (
        f"<redacted:{key}>; <redacted:{key}>; <redacted:{key}>"
    )


def test_smoke_redaction_masks_decoded_escaped_and_unicode_keys() -> None:
    encoded = json.dumps(['quoted-"secret"-key', "秘密-secret-key"])
    result = redacted(
        'Credentials quoted-"secret"-key and 秘密-secret-key',
        {"OPENAI_API_KEY": encoded},
    )
    assert result == (
        "Credentials <redacted:OPENAI_API_KEY> and <redacted:OPENAI_API_KEY>"
    )


def test_smoke_redaction_preserves_scalar_secret_handling() -> None:
    assert (
        redacted(
            "Bearer scalar-provider-secret, token scalar-token-secret",
            {
                "OPENAI_API_KEY": "scalar-provider-secret",
                "ANTHROPIC_AUTH_TOKEN": "scalar-token-secret",
            },
        )
        == "Bearer <redacted:OPENAI_API_KEY>, token <redacted:ANTHROPIC_AUTH_TOKEN>"
    )


def test_smoke_redaction_does_not_fail_while_reporting_malformed_array_input() -> None:
    malformed = '["unfinished-private-key"'
    assert (
        redacted(f"Failed to parse {malformed}", {"OPENAI_API_KEY": malformed})
        == "Failed to parse <redacted:OPENAI_API_KEY>"
    )
