"""The Providers page can be searched by name or provider ID."""

from playwright.sync_api import Page, expect


def _shown(page: Page) -> list[str]:
    cards = page.locator("#providerGroups [data-provider]:visible")
    return [
        str(cards.nth(index).get_attribute("data-provider"))
        for index in range(cards.count())
    ]


def test_search_filters_cards_groups_and_count(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin/providers")
    search = page.get_by_role("searchbox", name="Search providers")
    expect(page.locator("#providerSearchCount")).to_contain_text("providers")

    search.fill("cloudflare")
    assert _shown(page) == ["cloudflare"]
    expect(page.locator("#providerSearchCount")).to_contain_text("1 of")
    expect(page.locator('[data-provider-group="oauth"]')).to_be_hidden()

    search.fill("open router")
    assert "open_router" in _shown(page)

    search.fill("nvidia_nim")
    assert "nvidia_nim" in _shown(page)

    search.fill("no-such-provider")
    expect(page.locator("#providerSearchEmpty")).to_be_visible()

    search.press("Escape")
    expect(search).to_have_value("")
    expect(page.locator("#providerSearchEmpty")).to_be_hidden()
    expect(page.locator('[data-provider-group="custom"]')).to_be_visible()


def test_slash_focuses_search(page: Page, admin_base_url: str):
    page.goto(f"{admin_base_url}/admin/providers")
    expect(page.locator("#providerSearchCount")).to_contain_text("providers")
    page.locator("body").press("/")
    expect(page.get_by_role("searchbox", name="Search providers")).to_be_focused()
