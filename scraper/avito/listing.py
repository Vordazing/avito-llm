"""Страница одного объявления."""
from __future__ import annotations

import re

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .access import ensure_access
from .gallery import extract_images


SELLER_TYPE_RE = re.compile(r"^\s*(Компания|Частное\s+лицо)\s*(?=[·•]|$)")


def read_seller_type(page) -> str | None:
    """Вернуть "Компания" или "Частное лицо" из блока продавца."""
    for selector in ('[data-marker="seller-info/label"]',
                     '[data-marker^="seller-info"]', "body"):
        try:
            texts = page.locator(selector).all_inner_texts()
        except Exception:
            continue
        for text in texts:
            for line in text.splitlines():
                # Строка бывает вида "Частное лицо · На Авито с 2024 года".
                match = SELLER_TYPE_RE.match(line)
                if match:
                    return " ".join(match.group(1).split())
    return None


def read_listing_details(page, listing: dict, headless: bool,
                         wanted_type: str | None = None) -> dict:
    response = page.goto(listing["url"], wait_until="domcontentloaded", timeout=45000)
    ensure_access(page, response, headless=headless)
    try:
        page.locator("h1").first.wait_for(state="visible", timeout=10000)
    except PlaywrightTimeoutError:
        pass
    title = listing.get("title") or ""
    if not title:
        try:
            title = page.locator("h1").first.inner_text(timeout=3000).strip()
        except Exception:
            title = page.title() or ""
    seller_type = read_seller_type(page)
    listing.update({"title": title, "seller_type": seller_type})
    # Фото собираем, только если продавец подходит под фильтр.
    if not wanted_type or seller_type == wanted_type:
        listing["images"] = extract_images(page, listing["id"])
    return listing
