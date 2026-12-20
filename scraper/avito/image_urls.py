"""Проверка ссылок на фото и запасной поиск в JSON страницы."""
from __future__ import annotations

import json
import re


GALLERY_KEYS = {
    "gallery", "images", "imageurls", "photos", "galleryitems",
    "galleryimages", "image_urls", "image_large_urls",
}


SIZE_KEY_RE = re.compile(r"^(\d+)x(\d+)$")


def _normalize_image_url(url: str) -> str | None:
    url = url.strip().replace("\\u002F", "/").replace("\\/", "/").replace("&amp;", "&")
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith("https://") or "img.avito.st" not in url:
        return None
    if "avatar" in url.lower() or url.lower().endswith(".svg"):
        return None
    return url


def _dedupe(urls: list[str], max_photos: int) -> list[str]:
    result, seen = [], set()
    for url in urls:
        normalized = _normalize_image_url(url)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
        if max_photos > 0 and len(result) >= max_photos:
            break
    return result


def _best_url_from_image_map(node: dict) -> str | None:
    """Pick the largest size from one Avito photo object, for example 1280x960."""
    sized: list[tuple[int, str]] = []
    for key, value in node.items():
        if not isinstance(value, str):
            continue
        match = SIZE_KEY_RE.fullmatch(str(key).lower())
        if not match:
            continue
        url = _normalize_image_url(value)
        if url:
            sized.append((int(match.group(1)) * int(match.group(2)), url))
    if not sized:
        return None
    sized.sort(reverse=True)
    return sized[0][1]


def _images_for_item(node, item_id: str) -> list[str]:
    """Collect one URL per photo from the listing object already present in the page."""
    found: list[str] = []

    def walk(current, inside_item: bool, inside_gallery: bool) -> None:
        if isinstance(current, dict):
            now_item = inside_item or str(current.get("id") or current.get("itemId") or "") == item_id
            if now_item and inside_gallery:
                best = _best_url_from_image_map(current)
                if best:
                    found.append(best)
            for key, value in current.items():
                # The size map represents one photo. Keep its best URL and
                # continue walking sibling photo objects in the gallery.
                if SIZE_KEY_RE.fullmatch(str(key).lower()):
                    continue
                child_gallery = inside_gallery or str(key).lower() in GALLERY_KEYS
                if now_item and child_gallery and isinstance(value, str):
                    url = _normalize_image_url(value)
                    if url:
                        found.append(url)
                walk(value, now_item, child_gallery)
        elif isinstance(current, list):
            for value in current:
                if inside_item and inside_gallery and isinstance(value, str):
                    url = _normalize_image_url(value)
                    if url:
                        found.append(url)
                walk(value, inside_item, inside_gallery)

    walk(node, False, False)
    return found


def _json_blobs(html: str) -> list:
    blobs = []
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.I | re.S)
    for text in scripts:
        raw = text.strip()
        if "img.avito.st" not in raw and "1280x960" not in raw:
            continue
        match = re.search(r"=\s*(\{.*\})\s*;?\s*$", raw, flags=re.S)
        candidate = match.group(1) if match else raw
        if not candidate.startswith(("{", "[")):
            continue
        try:
            blobs.append(json.loads(candidate))
        except json.JSONDecodeError:
            continue
    return blobs
