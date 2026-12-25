import json
from itertools import groupby, pairwise
from pathlib import Path

import pytest
from playwright.sync_api import Page, Route, expect

from gravityroute.config.settings import DEFAULT_PORT
from gravityroute.harnesses import claude_integration, claude_onboarding
from e2e.layout import visible_bounds
from tests.wire_payload import (
    array_payload,
    decode_object,
    object_payload,
    response_object,
)


@pytest.mark.parametrize(
    "integration,button_id",
    [
        ("claude-vscode", "openClaudeIntegration"),
        ("claude-desktop", "openClaudeDesktopIntegration"),
        ("jetbrains-acp", "openJetBrainsIntegration"),
    ],
)
@pytest.mark.parametrize("connected", [False, True])
def test_connection_check_uses_disabled_loading_button(
    page: Page, admin_base_url: str, integration: str, button_id: str, connected: bool
):
    pending = []

    def hold_check(route: Route):
        pending.append(route)
        page.evaluate("window.integrationChecks = (window.integrationChecks || 0) + 1")

    page.route(f"**/admin/api/integrations/{integration}", hold_check)
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator(f"#{button_id}")
    for visit in range(2):
        if visit:
            page.get_by_role("button", name="Providers", exact=True).click()
            page.get_by_role("button", name="Integrations", exact=True).click()
        expect(button).to_be_disabled()
        expect(button).to_have_text("Loading…")
        expect(button).to_have_attribute("aria-busy", "true")
        expect(button).to_have_css("background-color", "rgb(239, 236, 229)")
        assert (
            button.evaluate(
                "element => getComputedStyle(element, '::before').animationName"
            )
            == "integration-spinner"
        )
        expect(page.locator("#view-integrations .status-pill")).to_have_count(0)
        page.wait_for_function(
            "count => window.integrationChecks >= count", arg=visit + 1
        )
        assert len(pending) == 1
        pending.pop().fulfill(
            json={
                "connected": connected,
                "paths": None,
                "update": {"state": "ready", "changed": False, "message": None},
            }
        )
        expect(button).to_be_enabled()
        expect(button).to_have_text("Disconnect" if connected else "Connect")
        expect(button).to_have_attribute("aria-busy", "false")


@pytest.mark.parametrize("width", [1280, 1200, 390])
def test_integration_cards_layout(page: Page, admin_base_url: str, width: int):
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{admin_base_url}/admin/integrations")
    expect(page.locator("#openClaudeIntegration")).to_be_enabled()
    expect(page.locator("#messageArea")).to_have_text("")
    cards = page.locator("#view-integrations > article")
    expect(cards.first).to_be_visible()
    expect(page.locator("#claudeIntegrationStatus")).to_have_count(0)
    for button in ("#openJetBrainsIntegration", "#openClaudeDesktopIntegration"):
        expect(page.locator(button)).to_be_enabled()
    bounds = [visible_bounds(card) for card in cards.all()]
    if width >= 1200:
        descriptions = [
            visible_bounds(card.locator(".section-heading p")) for card in cards.all()
        ]
        buttons = [
            visible_bounds(card.get_by_role("button").first) for card in cards.all()
        ]
        for _, row in groupby(range(len(bounds)), key=lambda index: bounds[index]["y"]):
            indices = list(row)
            assert all(
                bounds[right]["x"] > bounds[left]["x"]
                for left, right in pairwise(indices)
            )
            assert len({descriptions[index]["y"] for index in indices}) == 1
            assert len({buttons[index]["y"] for index in indices}) == 1
        assert bounds[1]["y"] == bounds[0]["y"]
        assert len({button["height"] for button in buttons}) == 1
    else:
        assert all(right["y"] > left["y"] for left, right in pairwise(bounds))
    assert page.locator("body").evaluate(
        "element => element.scrollWidth <= window.innerWidth"
    )


@pytest.mark.parametrize("width", [1280, 390])
def test_modal_shows_files_for_the_selected_action(
    page: Page, admin_base_url: str, tmp_path: Path, width: int
):
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{admin_base_url}/admin/integrations")
    page.locator("#openClaudeIntegration").click()
    dialog = page.locator("#claudeIntegrationDialog")
    paths = dialog.locator("#claudeIntegrationFiles li")
    expect(paths).to_have_text(
        [
            str((tmp_path / "vscode" / "settings.json").resolve()),
            str((tmp_path / ".claude.json").resolve()),
        ]
    )
    assert dialog.evaluate("element => element.scrollWidth <= element.clientWidth")
    page.locator("#confirmClaudeIntegration").click()
    expect(dialog).not_to_be_visible()
    page.locator("#openClaudeIntegration").click()
    expect(paths).to_have_text([str((tmp_path / "vscode" / "settings.json").resolve())])
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()


def test_connect_disconnect_and_modal_dismissal(
    page: Page, admin_base_url: str, tmp_path: Path
):
    path = tmp_path / "vscode" / "settings.json"
    page.goto(f"{admin_base_url}/admin/integrations")
    card_button = page.locator("#openClaudeIntegration")
    dialog = page.locator("#claudeIntegrationDialog")
    action = page.locator("#confirmClaudeIntegration")
    expect(card_button).to_be_enabled()
    expect(card_button).to_have_text("Connect")
    for dismiss in ("close", "escape", "outside"):
        card_button.click()
        expect(dialog).to_be_visible()
        if dismiss == "close":
            dialog.get_by_role("button", name="Close", exact=True).click()
        elif dismiss == "escape":
            page.keyboard.press("Escape")
        else:
            page.mouse.click(1, 1)
        expect(dialog).not_to_be_visible()
        assert not path.exists()
    card_button.click()
    action.click()
    expect(dialog).not_to_be_visible()
    expect(card_button).to_have_text("Disconnect")
    expect(page.locator("#claudeIntegrationStatus")).to_have_count(0)
    expect(card_button).to_have_css("color", "rgb(200, 50, 59)")
    expect(page.locator("#claudeIntegrationMessage")).to_contain_text("Reload VS Code")
    assert json.loads(path.read_text())["claudeCode.disableLoginPrompt"] is True
    state_path = tmp_path / ".claude.json"
    assert json.loads(state_path.read_text())["hasCompletedOnboarding"] is True
    expect(page.locator("#openClaudeOnboarding")).to_have_text("Completed")
    page.reload()
    expect(card_button).to_have_text("Disconnect")
    card_button.click()
    expect(action).to_have_text("Disconnect")
    expect(action).to_have_css("color", "rgb(200, 50, 59)")
    expect(page.locator("#claudeIntegrationDescription")).to_contain_text("Remove")
    page.keyboard.press("Escape")
    assert json.loads(path.read_text())["claudeCode.disableLoginPrompt"] is True
    card_button.click()
    action.click()
    expect(card_button).to_have_text("Connect")
    expect(card_button).to_have_css("color", "rgb(255, 255, 255)")
    expect(page.locator("#claudeIntegrationStatus")).to_have_count(0)
    assert json.loads(path.read_text()) == {}
    assert json.loads(state_path.read_text())["hasCompletedOnboarding"] is True


def test_manual_setup_and_revisit_read_the_file(
    page: Page, admin_base_url: str, tmp_path: Path
):
    path = tmp_path / "vscode" / "settings.json"
    status = response_object(page.request.get(f"{admin_base_url}/admin/api/status"))
    claude_integration.configure(
        path,
        f"http://localhost:{status['port']}/",
        "e2e-proxy-token",
        True,
    )
    claude_onboarding.complete(tmp_path / ".claude.json")
    page.goto(f"{admin_base_url}/admin/integrations")
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    (tmp_path / ".claude.json").unlink()
    page.reload()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    page.locator("#openClaudeOnboarding").click()
    page.locator("#confirmClaudeOnboarding").click()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    page.get_by_role("button", name="Providers", exact=True).click()
    path.write_text("{}")
    page.get_by_role("button", name="Integrations", exact=True).click()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Connect")


def test_invalid_settings_error_can_be_retried_and_does_not_break_admin(
    page: Page, admin_base_url: str, tmp_path: Path
):
    path = tmp_path / "vscode" / "settings.json"
    path.parent.mkdir()
    path.write_text("{invalid}")
    page.goto(f"{admin_base_url}/admin/integrations")
    expect(page.locator("#claudeIntegrationMessage")).to_contain_text("Check the JSON")
    expect(page.locator("#openClaudeIntegration")).to_have_text("Retry")
    expect(page.locator("#openClaudeIntegration")).to_have_attribute(
        "aria-busy", "false"
    )
    expect(page.locator("#view-integrations .status-pill")).to_have_count(0)
    page.get_by_role("button", name="Providers", exact=True).click()
    expect(page.locator('[data-provider="nvidia_nim"]')).to_be_visible()
    page.get_by_role("button", name="Integrations", exact=True).click()
    path.write_text("{}")
    page.locator("#openClaudeIntegration").click()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Connect")


def test_save_pending_and_failure_stay_in_modal(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin/integrations")
    page.locator("#openClaudeIntegration").click()
    requests = []

    def hold_save(route: Route):
        requests.append(route)
        page.evaluate("window.integrationSaveIntercepted = true")

    page.route(
        "**/admin/api/integrations/claude-vscode/connect",
        hold_save,
    )
    action = page.locator("#confirmClaudeIntegration")
    action.click()
    expect(action).to_be_disabled()
    expect(action).to_have_text("Saving…")
    page.wait_for_function("window.integrationSaveIntercepted === true")
    requests[0].fulfill(status=503, json={"detail": "Could not save settings."})
    expect(action).to_be_enabled()
    expect(page.locator("#claudeIntegrationDialog")).to_be_visible()
    expect(page.locator("#claudeIntegrationDialogMessage")).to_have_text(
        "Could not save settings."
    )


@pytest.mark.parametrize("integration,prefix", [("claude-vscode", "Claude")])
def test_background_update_spinner_failure_retry_and_completion(
    page: Page, admin_base_url: str, integration: str, prefix: str
):
    progress = {"state": "starting", "changed": False, "message": None}
    retries = []

    def startup(route: Route):
        response = route.fetch()
        payload = response_object(response)
        object_payload(object_payload(payload["startup"])["integrations"])[
            integration
        ] = dict(progress)
        route.fulfill(response=response, json=payload)

    def status(route: Route):
        route.fulfill(
            json={
                "connected": True if progress["state"] == "ready" else None,
                "paths": None,
                "update": dict(progress),
            }
        )

    def retry(route: Route):
        retries.append(route.request.method)
        progress.update(state="starting", changed=False, message=None)
        route.fulfill(json={"update": dict(progress)})

    page.route("**/admin/api/status", startup)
    page.route(f"**/admin/api/integrations/{integration}", status)
    page.route(f"**/admin/api/integrations/{integration}/refresh", retry)
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator(f"#open{prefix}Integration")
    confirm = page.locator(f"#confirm{prefix}Integration")
    message = page.locator(f"#{prefix.lower()}IntegrationMessage")
    expect(button).to_be_disabled()
    expect(confirm).to_be_disabled()
    expect(button).to_have_attribute("aria-busy", "true")
    progress.update(
        state="failed", message="Could not update settings. Check permissions."
    )
    expect(button).to_have_text("Retry")
    expect(button).to_be_enabled()
    failure = progress["message"]
    assert isinstance(failure, str)
    expect(message).to_have_text(failure)
    with page.expect_response(
        f"{admin_base_url}/admin/api/integrations/{integration}/refresh"
    ):
        button.click()
        expect(button).to_be_disabled()
    assert retries == ["POST"]
    page.wait_for_function(
        "id => state.startup?.startup?.integrations[id]?.state === 'starting'",
        arg=integration,
    )
    progress.update(state="ready", changed=True)
    expect(button).to_have_text("Disconnect")
    expect(button).to_be_enabled()
    expect(button).to_have_css("color", "rgb(200, 50, 59)")
    expect(message).to_have_text("Settings updated. Reload VS Code.")


@pytest.fixture
def admin_client_files(request: pytest.FixtureRequest, tmp_path: Path):
    if not getattr(request, "param", False):
        return None
    path = tmp_path / "vscode/settings.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "editor.fontSize": 15,
                "claudeCode.disableLoginPrompt": True,
                "claudeCode.environmentVariables": [
                    {
                        "name": "ANTHROPIC_BASE_URL",
                        "value": f"http://localhost:{DEFAULT_PORT}",
                    },
                    {"name": "ANTHROPIC_AUTH_TOKEN", "value": "e2e-proxy-token"},
                    {
                        "name": "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY",
                        "value": "1",
                    },
                ],
            }
        )
    )
    return path


@pytest.mark.parametrize("admin_client_files", [True], indirect=True)
def test_startup_updates_before_opening_integrations(
    admin_client_files: Path, admin_base_url: str, page: Page, tmp_path: Path
):
    page.goto(f"{admin_base_url}/admin")
    page.wait_for_function(
        "state.startup?.startup?.integrations['claude-vscode']?.state === 'ready'"
    )
    page.get_by_role("button", name="Integrations", exact=True).click()
    button = page.locator("#openClaudeIntegration")
    expect(button).to_have_text("Disconnect")
    expect(page.locator("#claudeIntegrationMessage")).to_be_hidden()
    saved = decode_object(admin_client_files.read_text())
    assert saved["editor.fontSize"] == 15
    assert any(
        entry == {"name": "CLAUDE_CODE_DISABLE_ADVISOR_TOOL", "value": "1"}
        for entry in array_payload(saved["claudeCode.environmentVariables"])
    )
    assert not (tmp_path / ".claude.json").exists()
    expect(page.locator("#openClaudeOnboarding")).to_have_text("Complete onboarding")
    page.screenshot(path=str(tmp_path / "integration-updated.png"), full_page=True)
    button.click()
    page.locator("#confirmClaudeIntegration").click()
    expect(button).to_have_text("Connect")
    page.reload()
    expect(button).to_have_text("Connect")
    expect(page.locator("#claudeIntegrationMessage")).to_be_hidden()


def test_independent_onboarding_modal_and_completion(
    page: Page, admin_base_url: str, tmp_path: Path
):
    state = tmp_path / ".claude.json"
    settings = tmp_path / "vscode" / "settings.json"
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator("#openClaudeOnboarding")
    dialog = page.locator("#claudeOnboardingDialog")
    expect(button).to_have_text("Complete onboarding")
    for dismiss in ("close", "escape", "outside"):
        button.click()
        expect(dialog).to_be_visible()
        expect(page.locator("#claudeOnboardingFiles li")).to_have_text(
            [str(state.resolve())]
        )
        if dismiss == "close":
            dialog.get_by_role("button", name="Close", exact=True).click()
        elif dismiss == "escape":
            page.keyboard.press("Escape")
        else:
            page.mouse.click(1, 1)
        expect(dialog).not_to_be_visible()
        assert not state.exists() and not settings.exists()
    button.click()
    page.locator("#confirmClaudeOnboarding").click()
    expect(dialog).not_to_be_visible()
    expect(button).to_have_text("Completed")
    expect(button).to_be_disabled()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Connect")
    assert json.loads(state.read_text())["hasCompletedOnboarding"] is True
    assert not settings.exists()
    state.write_text('{"hasCompletedOnboarding":false}')
    page.get_by_role("button", name="Providers", exact=True).click()
    page.get_by_role("button", name="Integrations", exact=True).click()
    expect(button).to_have_text("Complete onboarding")
    assert state.read_text() == '{"hasCompletedOnboarding":false}'


@pytest.mark.parametrize("completed", [False, True])
def test_onboarding_status_uses_loading_and_completed_button(
    page: Page, admin_base_url: str, tmp_path: Path, completed: bool
):
    pending = []

    def hold(route: Route):
        pending.append(route)
        page.evaluate("window.onboardingStatusIntercepted = true")

    page.route("**/admin/api/integrations/claude-onboarding", hold)
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator("#openClaudeOnboarding")
    expect(button).to_have_text("Loading…")
    expect(button).to_be_disabled()
    expect(button).to_have_attribute("aria-busy", "true")
    expect(button).to_have_css("background-color", "rgb(239, 236, 229)")
    assert (
        button.evaluate(
            "element => getComputedStyle(element, '::before').animationName"
        )
        == "integration-spinner"
    )
    page.wait_for_function("window.onboardingStatusIntercepted === true")
    pending.pop().fulfill(
        json={
            "completed": completed,
            "paths": {"claude_state": str(tmp_path / ".claude.json")},
        }
    )
    expect(button).to_have_text("Completed" if completed else "Complete onboarding")
    expect(button).to_have_attribute("aria-busy", "false")
    if completed:
        expect(button).to_be_disabled()
        expect(button).to_have_css("background-color", "rgb(239, 236, 229)")
    else:
        expect(button).to_be_enabled()


def test_onboarding_errors_retry_independently(
    page: Page, admin_base_url: str, tmp_path: Path
):
    assert page.request.post(
        f"{admin_base_url}/admin/api/integrations/claude-vscode/connect"
    ).ok
    state = tmp_path / ".claude.json"
    state.write_text('{"secret-state":invalid}')
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator("#openClaudeOnboarding")
    expect(button).to_have_text("Retry")
    expect(page.locator("#claudeOnboardingMessage")).to_contain_text(".claude.json")
    expect(page.locator("#claudeOnboardingMessage")).not_to_contain_text("secret-state")
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    state.write_text('{"hasCompletedOnboarding":false}')
    button.click()
    expect(button).to_have_text("Complete onboarding")
    assert state.read_text() == '{"hasCompletedOnboarding":false}'

    def reject(route: Route):
        route.fulfill(status=503, json={"detail": "Could not access .claude.json."})

    endpoint = "**/admin/api/integrations/claude-onboarding/complete"
    page.route(endpoint, reject)
    button.click()
    action = page.locator("#confirmClaudeOnboarding")
    action.click()
    expect(page.locator("#claudeOnboardingDialogMessage")).to_contain_text(
        "Could not access"
    )
    expect(action).to_be_enabled()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    page.unroute(endpoint, reject)
    action.click()
    expect(button).to_have_text("Completed")


def test_failed_connect_updates_independent_onboarding_card(
    page: Page, admin_base_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = tmp_path / "vscode" / "settings.json"
    write = claude_integration.atomic_write_text

    def fail_settings(path: Path, content: str):
        if path == settings:
            raise PermissionError("denied")
        write(path, content)

    monkeypatch.setattr(claude_integration, "atomic_write_text", fail_settings)
    page.goto(f"{admin_base_url}/admin/integrations")
    expect(page.locator("#openClaudeOnboarding")).to_have_text("Complete onboarding")
    page.locator("#openClaudeIntegration").click()
    page.locator("#confirmClaudeIntegration").click()
    expect(page.locator("#claudeIntegrationDialogMessage")).to_contain_text(
        "Could not access"
    )
    expect(page.locator("#openClaudeOnboarding")).to_have_text("Completed")
    expect(page.locator("#openClaudeIntegration")).to_have_text("Connect")
    assert not settings.exists()
    assert (
        json.loads((tmp_path / ".claude.json").read_text())["hasCompletedOnboarding"]
        is True
    )


def test_late_onboarding_status_cannot_undo_connect_result(
    page: Page, admin_base_url: str, tmp_path: Path
):
    pending = []
    checks = 0

    def hold_first(route: Route):
        nonlocal checks
        checks += 1
        if checks == 1:
            pending.append(route)
        else:
            route.continue_()

    endpoint = "**/admin/api/integrations/claude-onboarding"
    page.route(endpoint, hold_first)
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator("#openClaudeOnboarding")
    expect(button).to_have_text("Loading…")
    page.locator("#openClaudeIntegration").click()
    page.locator("#confirmClaudeIntegration").click()
    expect(button).to_have_text("Completed")
    assert checks == 2
    with page.expect_response(
        lambda response: response.url.endswith("/claude-onboarding")
    ):
        pending.pop().fulfill(
            json={
                "completed": False,
                "paths": {"claude_state": str(tmp_path / ".claude.json")},
            }
        )
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    expect(button).to_have_text("Completed")
    expect(button).to_be_disabled()


@pytest.mark.parametrize("save_failed", [False, True])
def test_connect_reconciles_after_pending_onboarding_save(
    page: Page, admin_base_url: str, tmp_path: Path, save_failed: bool
):
    pending = []

    def hold(route: Route):
        pending.append(route)

    endpoint = "**/admin/api/integrations/claude-onboarding/complete"
    page.route(endpoint, hold)
    page.goto(f"{admin_base_url}/admin/integrations")
    button = page.locator("#openClaudeOnboarding")
    expect(button).to_have_text("Complete onboarding")
    button.click()
    page.locator("#confirmClaudeOnboarding").click()
    expect(button).to_have_text("Saving…")
    page.keyboard.press("Escape")
    expect(page.locator("#claudeOnboardingDialog")).not_to_be_visible()
    page.locator("#openClaudeIntegration").click()
    page.locator("#confirmClaudeIntegration").click()
    expect(page.locator("#openClaudeIntegration")).to_have_text("Disconnect")
    assert (
        json.loads((tmp_path / ".claude.json").read_text())["hasCompletedOnboarding"]
        is True
    )
    assert len(pending) == 1
    with page.expect_response(
        lambda response: response.url.endswith("/claude-onboarding")
    ):
        pending.pop().fulfill(
            status=503 if save_failed else 200,
            json=(
                {"detail": "Temporary completion error"}
                if save_failed
                else {"completed": True, "changed": False}
            ),
        )
    expect(button).to_have_text("Completed")
    expect(button).to_be_disabled()
    expect(page.locator("#claudeOnboardingMessage")).to_be_hidden()
