"""Сбор объявлений со страницы выдачи."""
from __future__ import annotations

from .urls import in_region, item_id_from_href, normalize_listing_url


def reveal_search_cards(page) -> None:
    """Scroll the open search page so more cards are rendered."""
    for _ in range(3):
        page.mouse.wheel(0, 1800)
        page.wait_for_timeout(600)


CARD_LINKS = '[data-marker="catalog-serp"] [data-marker="item"] a[href]'
LINKS_JS = """els => els.map(a => ({
  href: a.getAttribute('href'),
  title: (a.getAttribute('title') || a.getAttribute('aria-label') || a.textContent || '').trim()
}))"""


def collect_listings(page, region: str | None = None) -> list[dict]:
    """Объявления текущей страницы без повторов."""
    links = page.eval_on_selector_all(CARD_LINKS, LINKS_JS)
    if not links:  # разметка изменилась: берём все ссылки
        links = page.eval_on_selector_all("a[href]", LINKS_JS)
    found: dict[str, dict] = {}
    for link in links:
        href = link["href"] or ""
        item_id = item_id_from_href(href)
        if item_id and in_region(href, region):
            found.setdefault(item_id, {
                "id": item_id, "title": link["title"],
                "url": normalize_listing_url(href), "region": region,
            })
    return list(found.values())
