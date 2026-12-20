"""listings.json, checked.json и info.json."""
from __future__ import annotations

import json
import re
from pathlib import Path


def safe_name(value: str, fallback: str = "listing") -> str:
    value = re.sub(r"[^\w.-]+", "_", value.strip(), flags=re.UNICODE)
    return value.strip("._")[:80] or fallback


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, value) -> None:
    """Запись через временный файл: обрыв не испортит старые данные."""
    text = json.dumps(value, ensure_ascii=False, indent=2)
    temp = path.with_suffix(".tmp")
    temp.write_text(text, encoding="utf-8")
    try:
        temp.replace(path)
    except PermissionError:  # файл держит, например, синхронизация OneDrive
        path.write_text(text, encoding="utf-8")
        temp.unlink()


def load_known(output_root: Path) -> dict[str, dict]:
    """Всё, что уже парсили: listings.json и info.json из папок объявлений."""
    items = read_json(output_root / "listings.json", [])
    items += [read_json(path, {}) for path in output_root.glob("*/info.json")]
    return {item["id"]: item for item in items if item.get("id")}


def is_done(item: dict) -> bool:
    """Скачано полностью? Неполные объявления парсим повторно."""
    saved = item.get("saved_images", 0)
    if item.get("status") != "completed" or not saved:
        return False
    if "failed_images" in item:
        return item["failed_images"] == 0
    return saved >= len(item.get("images", []))


def write_listing(listing_dir: Path, listing: dict) -> None:
    save_json(listing_dir / "info.json", listing)
