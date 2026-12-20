"""Галерея объявления: клики по миниатюрам и крупные фото."""
from __future__ import annotations

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .image_urls import _dedupe, _images_for_item, _json_blobs, _normalize_image_url


# Крупные слайды галереи, которые уже загружены в DOM.
SLIDES_JS = """() => [...document.querySelectorAll('button span img')]
  .filter(img => img.getBoundingClientRect().height >= 250 && img.complete &&
                 Math.max(img.naturalWidth, img.naturalHeight) >= 600)
  .map(img => img.currentSrc || img.src)"""


# Помечает миниатюры под главным фото и возвращает их количество.
MARK_THUMBS_JS = """() => {
  const all = [...document.querySelectorAll('img')];
  const hero = all.find(i => i.closest('button') && i.getBoundingClientRect().height >= 250);
  if (!hero) return 0;
  const bottom = hero.getBoundingClientRect().bottom;
  const thumbs = all.filter(img => {
    const r = img.getBoundingClientRect();
    return r.width >= 40 && r.width <= 150 && r.height >= 40 && r.height <= 150 &&
           r.top >= bottom - 20 && r.top <= bottom + 150;
  });
  thumbs.forEach((img, n) => img.dataset.thumb = n);
  return thumbs.length;
}"""


def _images_from_gallery_buttons(page, max_photos: int) -> list[str]:
    """Click every thumbnail and collect each large slide that gets loaded."""
    urls: dict[str, None] = {}  # упорядоченный набор без повторов

    def collect() -> None:
        try:
            page.wait_for_function(
                """() => [...document.querySelectorAll('button span img')]
                  .filter(i => i.getBoundingClientRect().height >= 250)
                  .every(i => i.complete)""", timeout=3000)
        except PlaywrightTimeoutError:
            pass
        for raw in page.evaluate(SLIDES_JS):
            url = _normalize_image_url(raw or "")
            if url:
                urls.setdefault(url)

    try:
        page.wait_for_function(
            """() => [...document.querySelectorAll('button span img')]
              .some(i => i.getBoundingClientRect().height >= 250 && i.complete)""",
            timeout=10000)
    except PlaywrightTimeoutError:
        return []

    collect()
    total = page.evaluate(MARK_THUMBS_JS)
    for n in range(total):
        if max_photos > 0 and len(urls) >= max_photos:
            break
        try:
            page.locator(f'img[data-thumb="{n}"]').click(timeout=3000)
            page.wait_for_timeout(500)
            collect()
        except Exception:
            continue
    return list(urls)[:max_photos or None]


def extract_images(page, item_id: str, max_photos: int = 0) -> list[str]:
    urls = _images_from_gallery_buttons(page, max_photos)
    if not urls:  # запасной вариант: JSON внутри страницы
        for blob in _json_blobs(page.content()):
            urls.extend(_images_for_item(blob, item_id))
    return _dedupe(urls, max_photos)
