import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, Route, expect

from e2e.layout import visible_bounds
from gravityroute.harnesses import antigravity_integration
from tests.wire_payload import decode_object

API = "**/admin/api/integrations/antigravity"


def config() -> Path:
    return antigravity_integration.config_path()


def open_page(page: Page, admin_base_url: str) -> None:
    page.goto(f"{admin_base_url}/admin/integrations")
    expect(page.locator("#openAntigravity")).to_be_enabled()


def test_connect_and_disconnect_restore_the_file(page: Page, admin_base_url: str):
    config().parent.mkdir(parents=True)
    config().write_text('{"userSettings": {"kept": true}}')
    open_page(page, admin_base_url)
    button, dialog = (
        page.locator("#openAntigravity"),
        page.locator("#antigravityDialog"),
    )
    expect(page.locator("#antigravityStatus")).to_have_text("Not connected")
    expect(page.locator("#antigravityModels li").first).to_have_text(
        re.compile("^Default: ")
    )

    button.click()
    expect(dialog.locator("#antigravityFiles")).to_contain_text("config.json")
    page.locator("#closeAntigravity").click()
    expect(dialog).to_be_hidden()
    assert "gateway" not in decode_object(config().read_text())

    button.click()
    page.locator("#confirmAntigravity").click()
    expect(dialog).to_be_hidden()
    expect(button).to_have_text("Disconnect")
    expect(page.locator("#antigravityStatus")).to_have_text("Connected")
    expect(page.locator("#antigravityMessage")).to_contain_text("reopen Antigravity")
    saved = decode_object(config().read_text())
    assert {"gateway", "models", "userSettings"} == set(saved)

    page.reload()
    expect(button).to_have_text("Disconnect")
    button.click()
    page.locator("#confirmAntigravity").click()
    expect(button).to_have_text("Connect")
    assert decode_object(config().read_text()) == {"userSettings": {"kept": True}}


def test_unreadable_config_can_be_retried(page: Page, admin_base_url: str):
    config().parent.mkdir(parents=True)
    config().write_text("{broken")
    open_page(page, admin_base_url)
    button = page.locator("#openAntigravity")
    expect(button).to_have_text("Retry")
    expect(page.locator("#antigravityMessage")).to_contain_text("config.json")
    config().write_text("{}")
    button.click()
    expect(button).to_have_text("Connect")
    expect(page.locator("#antigravityMessage")).to_be_hidden()


def test_failed_save_stays_in_the_dialog(page: Page, admin_base_url: str):
    pending: list[Route] = []

    def hold(route: Route) -> None:
        pending.append(route)
        page.evaluate("window.connectHeld = true")

    page.route(f"{API}/connect", hold)
    open_page(page, admin_base_url)
    page.locator("#openAntigravity").click()
    confirm = page.locator("#confirmAntigravity")
    confirm.click()
    page.wait_for_function("window.connectHeld === true")
    expect(confirm).to_be_disabled()
    expect(confirm).to_have_text("Saving…")
    pending.pop().fulfill(status=503, json={"detail": "Could not save"})
    expect(page.locator("#antigravityDialogMessage")).to_have_text("Could not save")
    expect(page.locator("#antigravityDialog")).to_be_visible()
    expect(confirm).to_be_enabled()


@pytest.mark.parametrize("width", [1280, 390])
def test_layout_fits_the_page(page: Page, admin_base_url: str, width: int):
    page.set_viewport_size({"width": width, "height": 900})
    open_page(page, admin_base_url)
    card = visible_bounds(page.locator(".antigravity-card"))
    assert card["x"] >= 0 and card["x"] + card["width"] <= width
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
