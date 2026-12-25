"""Home shows what is mapped and leads to the page that changes it."""

import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from gravityroute.harnesses import antigravity_app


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


def test_free_gemini_models_are_shown_before_a_key_exists(
    page: Page, admin_base_url: str
):
    page.goto(f"{admin_base_url}/admin")
    rows = page.locator(".free-model")
    expect(rows.first).to_contain_text("Gemini 4 Hydrogen")
    expect(rows.first.locator("select")).to_be_disabled()
    page.get_by_role("button", name="Add Gemini key", exact=True).click()
    expect(page.get_by_role("dialog")).to_contain_text("Gemini")


@pytest.mark.parametrize("admin_base_url", [{"GEMINI_API_KEY": "k"}], indirect=True)
def test_free_models_fill_the_form_without_saving(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin")
    pick = page.get_by_label("Use Gemini Helium in a slot")
    pick.select_option("MODEL_SONNET")
    expect(page.locator("#pageTitle")).to_have_text("Models")
    expect(page.locator("#field-MODEL_SONNET")).to_have_value(
        "gemini/models/gemini-helium"
    )
    expect(page.locator("#dirtyState")).to_have_text("2 unsaved changes")
    backups = page.locator('.field[data-key="MODEL_FALLBACKS_SONNET"]')
    first = backups.get_by_role("combobox", name="Fallback model 1", exact=True)
    expect(first).to_have_value("open_router/e2e-default")
    page.get_by_role("button", name="Home", exact=True).click()
    page.get_by_role("button", name="Fill my slots", exact=True).click()
    expect(page.locator("#dirtyState")).to_have_text("16 unsaved changes")
    expect(page.locator("#field-MODEL_OPUS")).to_have_value(
        "gemini/models/gemini-4-hydrogen"
    )


def test_switch_between_gravityroute_and_built_in_models(
    page: Page, admin_base_url: str, monkeypatch: pytest.MonkeyPatch
):
    restarts: list[bool] = []

    def restart() -> list[str]:
        restarts.append(True)
        return ["Antigravity"]

    app = antigravity_app.RunningApp(1, Path("/Applications/Antigravity.app"), "A")
    monkeypatch.setattr(antigravity_app, "running_apps", lambda: (app,))
    monkeypatch.setattr(antigravity_app, "can_restart", lambda: True)
    monkeypatch.setattr(antigravity_app, "restart", restart)
    page.goto(f"{admin_base_url}/admin")
    ours = page.locator("#useGravityRoute")
    built_in = page.locator("#useBuiltIn")
    expect(built_in).to_have_attribute("aria-pressed", "true")

    ours.click()
    page.locator("#sourceRestart").uncheck()
    page.locator("#confirmSource").click()
    expect(ours).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#sourceMessage")).to_contain_text("Quit and reopen")
    assert restarts == []

    built_in.click()
    expect(page.locator("#sourceRestart")).to_be_checked()
    page.locator("#confirmSource").click()
    expect(built_in).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#sourceMessage")).to_contain_text("restarted")
    assert restarts == [True]


def test_switch_reports_an_app_that_did_not_close(
    page: Page, admin_base_url: str, monkeypatch: pytest.MonkeyPatch
):
    def restart() -> list[str]:
        raise antigravity_app.RestartError

    app = antigravity_app.RunningApp(1, Path("/Applications/Antigravity.app"), "A")
    monkeypatch.setattr(antigravity_app, "running_apps", lambda: (app,))
    monkeypatch.setattr(antigravity_app, "can_restart", lambda: True)
    monkeypatch.setattr(antigravity_app, "restart", restart)
    page.goto(f"{admin_base_url}/admin")
    page.locator("#useGravityRoute").click()
    page.locator("#confirmSource").click()
    expect(page.locator("#sourceMessage")).to_contain_text("did not close")
    expect(page.locator("#useGravityRoute")).to_have_attribute("aria-pressed", "true")
