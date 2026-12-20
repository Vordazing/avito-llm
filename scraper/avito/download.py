"""Скачивание фото."""
from __future__ import annotations

import hashlib
import mimetypes
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from .access import AccessRestricted
from .urls import BASE_URL


def image_extension(content_type: str, url: str) -> str:
    ext = mimetypes.guess_extension(content_type.split(";")[0].strip().lower())
    if ext == ".jpe":
        ext = ".jpg"
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return ".jpg" if ext == ".jpeg" else ext
    path_ext = Path(urlparse(url).path).suffix.lower()
    return path_ext if path_ext in (".jpg", ".jpeg", ".png", ".webp", ".gif") else ".jpg"


def fetch_image(context, url: str, headers: dict) -> tuple[bytes, str] | None:
    """Скачать картинку; при сетевой ошибке повторить ещё два раза."""
    for _ in range(3):
        try:
            response = context.request.get(url, timeout=25000, headers=headers)
            if response.status == 429:
                raise AccessRestricted("Картинки: HTTP 429. Подожди и запусти позже.")
            content_type = response.headers.get("content-type", "")
            if not response.ok or not content_type.lower().startswith("image/"):
                return None
            return response.body(), content_type
        except AccessRestricted:
            raise
        except Exception:
            time.sleep(3)
    return None


def remove_stale_photos(listing_dir: Path, keep: set[str]) -> None:
    """Убрать фото от прошлой неполной загрузки, которых нет в новой."""
    for path in listing_dir.iterdir():
        if re.fullmatch(r"\d{3}\.(jpg|png|webp|gif)", path.name) and path.name not in keep:
            path.unlink()


def download_images(context, listing: dict, listing_dir: Path, user_agent: str) -> list[str]:
    saved: list[str] = []
    hashes: set[str] = set()
    failed = 0
    headers = {
        "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
        "Referer": listing.get("url") or BASE_URL + "/",
    }
    if user_agent:
        headers["User-Agent"] = user_agent
    for url in listing.get("images", []):
        result = fetch_image(context, url, headers)
        if result is None or len(result[0]) < 1000:
            failed += 1
            continue
        data, content_type = result
        data_hash = hashlib.sha256(data).hexdigest()
        if data_hash not in hashes:
            filename = f"{len(saved) + 1:03d}{image_extension(content_type, url)}"
            (listing_dir / filename).write_bytes(data)
            saved.append(filename)
            hashes.add(data_hash)
        time.sleep(0.5)
    listing["failed_images"] = failed
    if saved and not failed:
        remove_stale_photos(listing_dir, set(saved))
    return saved
