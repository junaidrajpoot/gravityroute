"""Each routing row has its own fallback chain under it."""

from playwright.sync_api import Page, expect


def test_each_model_row_has_its_own_fallback_section(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin/model_config")
    for route, key in (
        ("Pro", "MODEL_FALLBACKS_OPUS"),
        ("Planner", "MODEL_FALLBACKS_GPT_6_3_ASTRA"),
        ("Vision", "MODEL_FALLBACKS_VISION"),
    ):
        row = page.get_by_role("group", name=f"{route} model and effort", exact=True)
        section = row.locator("details.route-fallbacks")
        expect(section).to_have_count(1)
        expect(section.locator(".route-fallbacks-count")).to_have_text(
            "uses the shared backups"
        )
        expect(section.locator(f'.field[data-key="{key}"]')).to_be_hidden()
        section.locator("summary").click()
        expect(section.locator(f'.field[data-key="{key}"]')).to_be_visible()

    # The shared chain stays visible below the routing rows.
    expect(page.locator('.field[data-key="MODEL_FALLBACKS"]')).to_be_visible()
    default_row = page.get_by_role("group", name="Default model and effort", exact=True)
    expect(default_row.locator("details.route-fallbacks")).to_have_count(0)
