import pytest
from playwright.sync_api import Page, Route, expect

from e2e.provider_support import api_key_input, close_provider, open_provider
from tests.wire_payload import object_payload, response_object


@pytest.mark.parametrize(
    "admin_base_url", [{"NVIDIA_NIM_API_KEY": "e2e-nim-key"}], indirect=True
)
def test_discovery_error_is_visible_in_provider_card_and_refresh_result(
    page: Page, admin_base_url: str
):
    proxy_message = "The network proxy rejected or failed the connection. Check your proxy settings."
    http_message = "The model-list request returned HTTP 403."

    def status(route: Route):
        data = response_object(route.fetch())
        object_payload(object_payload(data["startup"])["providers"])["nvidia_nim"] = (
            "failed"
        )
        object_payload(data["startup"])["provider_errors"] = {
            "nvidia_nim": proxy_message
        }
        route.fulfill(json=data)

    page.route("**/admin/api/status", status)
    page.route(
        "**/admin/api/providers/nvidia_nim/test",
        lambda route: route.fulfill(
            json={"provider_id": "nvidia_nim", "ok": False, "message": http_message}
        ),
    )
    page.goto(f"{admin_base_url}/admin/providers")
    card = page.locator('[data-provider-check-result="nvidia_nim"]')
    expect(card).to_have_text(proxy_message)
    dialog = open_provider(page, "nvidia_nim")
    expect(dialog.locator("#providerDialogCheck")).to_have_text(proxy_message)
    expect(
        dialog.get_by_text(
            "Optional network proxy. Leave blank unless you use one", exact=True
        )
    ).to_be_visible()
    dialog.get_by_role("button", name="Refresh models", exact=True).click()
    expect(dialog.locator("#providerDialogCheck")).to_contain_text(http_message)
    expect(card).to_contain_text(http_message)


def test_provider_progress_preserves_settings(page: Page, admin_base_url: str):
    starting = True
    provider_tests = []
    page.on(
        "request",
        lambda request: (
            provider_tests.append(request.url)
            if request.url.endswith("/test")
            else None
        ),
    )

    def status(route: Route):
        data = response_object(route.fetch())
        object_payload(object_payload(data["startup"])["providers"])["open_router"] = (
            "starting" if starting else "ready"
        )
        route.fulfill(json=data)

    page.route("**/admin/api/status", status)
    page.goto(f"{admin_base_url}/admin/providers")
    dialog = open_provider(page, "open_router")
    test = dialog.get_by_role("button", name="Refresh models", exact=True)
    expect(test).to_be_disabled()
    expect(test).to_have_attribute("aria-busy", "true")
    expect(page.locator('[data-provider-check-result="open_router"]')).to_have_text(
        "Checking models…"
    )
    expect(dialog.locator("#providerDialogCheck")).to_have_text("Checking models…")
    close_provider(page)
    open_provider(page, "nvidia_nim")
    key = api_key_input(page, "NVIDIA_NIM_API_KEY")
    key.fill("unsaved-key")
    starting = False
    page.wait_for_function("state.startup?.startup?.providers?.open_router === 'ready'")
    expect(key).to_have_value("unsaved-key")
    close_provider(page)
    dialog = open_provider(page, "open_router")
    expect(
        dialog.get_by_role("button", name="Refresh models", exact=True)
    ).to_be_enabled()
    expect(page.locator('[data-provider-check-result="open_router"]')).to_have_text(
        "3 models available"
    )
    expect(dialog.locator("#providerDialogCheck")).to_have_text("3 models available")
    close_provider(page)
    assert provider_tests == []
