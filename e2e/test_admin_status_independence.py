from playwright.sync_api import Page, Route, expect

from e2e.provider_support import api_key_input, open_provider


def test_saved_settings_finish_before_unrelated_account_check(
    page: Page, admin_base_url: str
):
    page.goto(f"{admin_base_url}/admin/providers")
    expect(page.locator("#messageArea")).to_have_text("")
    open_provider(page, "nvidia_nim")
    api_key_input(page, "NVIDIA_NIM_API_KEY").fill("test-new-key")
    pending = []

    def hold(route: Route):
        pending.append(route)
        page.evaluate("window.heldAccountCheck = true")

    page.route("**/admin/api/providers/github_copilot/auth", hold)
    page.locator("#saveProvider").click()
    page.wait_for_function("window.heldAccountCheck === true")
    expect(page.locator("#messageArea")).to_have_text("Applied")
    assert not page.evaluate("state.applying")
    for request in pending:
        request.fulfill(
            json={
                "provider_id": "github_copilot",
                "connected": False,
                "state": "disconnected",
            }
        )
    page.unroute("**/admin/api/providers/github_copilot/auth", hold)
    expect(page.locator("#messageArea")).to_have_text("Applied")


def test_provider_refresh_finishes_before_optional_model_suggestions(
    page: Page, admin_base_url: str
):
    page.goto(f"{admin_base_url}/admin/providers")
    dialog = open_provider(page, "open_router")
    button = dialog.get_by_role("button", name="Refresh models", exact=True)
    expect(button).to_be_enabled()
    pending = []

    def hold(route: Route):
        pending.append(route)
        page.evaluate("window.heldModelSuggestions = true")

    page.route("**/admin/api/models", hold)
    button.click()
    page.wait_for_function("window.heldModelSuggestions === true")
    expect(button).to_be_enabled()
    expect(dialog.locator("#providerDialogCheck")).to_contain_text("models available")
    for request in tuple(pending):
        request.fulfill(response=request.fetch())
    page.unroute("**/admin/api/models", hold)


def test_local_cards_render_before_slowest_check(page: Page, admin_base_url: str):
    pending = []

    def hold(route: Route):
        pending.append(route)
        page.evaluate("window.heldLocalCheck = true")

    page.route(
        "**/admin/api/providers/ollama/local-status",
        hold,
    )
    page.route(
        "**/admin/api/providers/lmstudio/local-status",
        lambda route: route.fulfill(
            json={
                "provider_id": "lmstudio",
                "status": "reachable",
                "base_url": "http://localhost:1234/v1",
            }
        ),
    )
    page.route(
        "**/admin/api/providers/llamacpp/local-status",
        lambda route: route.fulfill(status=503, json={"detail": "Check failed"}),
    )
    with (
        page.expect_response(
            "**/admin/api/providers/lmstudio/local-status"
        ) as lmstudio_response,
        page.expect_response(
            "**/admin/api/providers/llamacpp/local-status"
        ) as llamacpp_response,
    ):
        page.goto(f"{admin_base_url}/admin/providers")
        page.wait_for_function("window.heldLocalCheck === true")
    lmstudio_response.value.finished()
    llamacpp_response.value.finished()
    expect(page.locator('[data-provider-availability-result="lmstudio"]')).to_have_text(
        "Reachable: http://localhost:1234/v1"
    )
    expect(page.locator('[data-provider-availability-result="llamacpp"]')).to_have_text(
        "Availability check failed. Use Test to retry."
    )
    assert len(pending) == 1
    expect(page.locator('[data-provider-availability-result="ollama"]')).to_be_hidden()
    pending.pop().fulfill(
        json={
            "provider_id": "ollama",
            "status": "reachable",
            "base_url": "http://localhost:11434",
        }
    )
    expect(page.locator('[data-provider-availability-result="ollama"]')).to_have_text(
        "Reachable: http://localhost:11434"
    )


def test_integration_check_from_previous_config_cannot_overwrite_new_result(
    page: Page, admin_base_url: str
):
    pending = []

    def hold(route: Route):
        pending.append(route)
        page.evaluate("window.statusChecks = (window.statusChecks || 0) + 1")

    page.route("**/admin/api/integrations/antigravity", hold)
    page.goto(f"{admin_base_url}/admin/integrations")
    page.wait_for_function("window.statusChecks === 1")
    page.evaluate("void load()")
    page.wait_for_function("window.statusChecks === 2", timeout=2000)
    old, current = pending
    current.fulfill(
        json={
            "connected": True,
            "paths": None,
            "models": [],
            "update": {"state": "ready", "changed": False, "message": None},
        }
    )
    expect(page.locator("#openAntigravity")).to_have_text("Disconnect")
    with page.expect_response("**/admin/api/integrations/antigravity") as response:
        old.fulfill(
            json={
                "connected": False,
                "paths": None,
                "models": [],
                "update": {"state": "ready", "changed": False, "message": None},
            }
        )
    response.value.finished()
    page.evaluate("() => new Promise(requestAnimationFrame)")
    expect(page.locator("#openAntigravity")).to_have_text("Disconnect")
    expect(page.locator("#openAntigravity")).to_be_enabled()
