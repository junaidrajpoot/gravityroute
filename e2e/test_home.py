"""Home shows what is mapped and leads to the page that changes it."""

import re

from playwright.sync_api import Page, expect


def test_home_reflects_saved_slots_and_opens_them(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin")
    expect(page.locator("#pageTitle")).to_have_text("Home")
    default = page.locator("#homeRoutes tr").first
    expect(default).to_contain_text("e2e-default")
    expect(default).to_contain_text("OpenRouter")
    flash = page.locator('[data-orbit-slot="MODEL_SONNET"]')
    expect(flash).not_to_have_class(re.compile("mapped"))
    flash.click()
    expect(page.locator("#pageTitle")).to_have_text("Models")
    model = page.locator("#field-MODEL_SONNET")
    expect(model).to_be_focused()

    model.fill("open_router/vendor/model-a")
    page.locator("#applyButton").click()
    expect(page.locator("#messageArea")).to_have_text("Applied")
    page.get_by_role("button", name="Home", exact=True).click()
    expect(flash).to_have_class(re.compile("mapped"))
    expect(page.locator("#homeRoutes")).to_contain_text("vendor/model-a")


def test_home_shows_the_antigravity_connection(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin")
    expect(page.locator(".orbit-core")).to_contain_text("Not connected")
    page.get_by_role("button", name="Connect: Antigravity").click()
    page.locator("#openAntigravity").click()
    page.locator("#confirmAntigravity").click()
    expect(page.locator("#antigravityStatus")).to_have_text("Connected")
    page.get_by_role("button", name="Home", exact=True).click()
    expect(page.locator(".orbit-core.linked")).to_have_count(1)


def test_appearance_choice_survives_a_reload(page: Page, admin_base_url: str):
    page.emulate_media(color_scheme="light")
    page.goto(f"{admin_base_url}/admin")
    body = page.locator("body")
    expect(body).to_have_css("background-color", "rgb(232, 237, 240)")
    page.get_by_role("button", name="Dark", exact=True).click()
    expect(body).to_have_css("background-color", "rgb(10, 19, 26)")
    page.reload()
    expect(body).to_have_css("background-color", "rgb(10, 19, 26)")
    page.get_by_role("button", name="Auto", exact=True).click()
    expect(body).to_have_css("background-color", "rgb(232, 237, 240)")
