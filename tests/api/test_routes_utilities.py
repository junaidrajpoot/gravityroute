from unittest.mock import patch

import pytest
from fastapi.applications import FastAPI
from fastapi.testclient import TestClient

from gravityroute.config.settings import Settings
from gravityroute.core.json_types import JsonObject
from tests.api.support import create_test_app
from tests.wire_payload import object_payload, response_object, string_payload


@pytest.fixture
def app():
    return create_test_app(Settings())


@pytest.fixture
def client(app: FastAPI):
    return TestClient(app)


def test_create_message_empty_messages_returns_400(client: TestClient) -> None:
    """POST /v1/messages with messages: [] returns 400 invalid_request_error."""
    payload: JsonObject = {
        "model": "claude-3-sonnet",
        "max_tokens": 100,
        "messages": [],
    }
    response = client.post("/v1/messages", json=payload)
    assert response.status_code == 400
    data = response_object(response)
    assert data.get("type") == "error"
    assert object_payload(data.get("error", {})).get("type") == "invalid_request_error"
    assert "cannot be empty" in string_payload(
        object_payload(data.get("error", {})).get("message", "")
    )


def test_count_tokens_empty_messages_returns_400(client: TestClient) -> None:
    """POST /v1/messages/count_tokens with messages: [] matches messages validation."""
    payload: JsonObject = {"model": "claude-3-sonnet", "messages": []}
    response = client.post("/v1/messages/count_tokens", json=payload)
    assert response.status_code == 400
    data = response_object(response)
    assert data.get("type") == "error"
    assert object_payload(data.get("error", {})).get("type") == "invalid_request_error"
    assert "cannot be empty" in string_payload(
        object_payload(data.get("error", {})).get("message", "")
    )


def test_count_tokens_endpoint(client: TestClient) -> None:
    payload = {
        "model": "claude-3-sonnet",
        "messages": [{"role": "user", "content": "hello"}],
    }

    with patch("gravityroute.api.routes.get_token_count", return_value=5):
        response = client.post("/v1/messages/count_tokens", json=payload)

    assert response.status_code == 200
    assert response.json()["input_tokens"] == 5


@pytest.mark.parametrize("prefix", ["", "anthropic/", "claude-3-gr-no-thinking/"])
@pytest.mark.parametrize(
    "ref,target",
    [
        ("github_models/vendor/opus", "groq/default"),
        (
            "nvidia_nim/nvidia/nemotron-3-super-120b-a12b",
            "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
        ),
    ],
)
def test_count_tokens_retired_model_uses_replacement(
    prefix: str, ref: str, target: str
) -> None:
    test_app = create_test_app(
        Settings(MODEL="groq/default", MODEL_OPUS="deepseek/opus")
    )
    with (
        patch("gravityroute.api.routes.get_token_count", return_value=5),
        patch("gravityroute.api.handlers.token_count.trace_event") as trace,
    ):
        response = TestClient(test_app).post(
            "/v1/messages/count_tokens",
            json={
                "model": f"{prefix}{ref}",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
    assert response.status_code == 200
    assert response.json()["input_tokens"] == 5
    routed = next(
        call.kwargs
        for call in trace.call_args_list
        if call.kwargs["stage"] == "routing"
    )
    assert routed["provider_model_ref"] == target
    assert routed["gateway_model"] == f"{prefix}{ref}"


def test_count_tokens_error_returns_500(client: TestClient) -> None:
    """When get_token_count raises, count_tokens returns 500."""
    payload = {
        "model": "claude-3-sonnet",
        "messages": [{"role": "user", "content": "hello"}],
    }

    with patch(
        "gravityroute.api.routes.get_token_count",
        side_effect=RuntimeError("token error"),
    ):
        response = client.post("/v1/messages/count_tokens", json=payload)

    assert response.status_code == 500
    assert "token error" in response.json()["detail"]
