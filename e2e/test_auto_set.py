"""The one-click setup explains what to do when no provider is set up."""

from playwright.sync_api import Page, expect


def test_auto_set_without_providers_asks_for_a_key(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin/model_config")
    page.get_by_role("button", name="Pick models for me").click()
    dialog = page.get_by_role("dialog", name="Pick models for me")
    expect(dialog).to_be_visible()
    expect(dialog.locator("#autoSetStatus")).to_contain_text(
        "Add a key under Providers"
    )
    expect(dialog.get_by_role("button", name="Use this setup")).to_be_disabled()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
