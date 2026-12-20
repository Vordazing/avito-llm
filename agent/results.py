"""Чтение результатов парсера (listings.json)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .config import DATA_DIR, LISTINGS_KEYS
from .state import Session

log = logging.getLogger(__name__)


def get_latest_folder(session: Session) -> Path | None:
    """Ищет папку с результатами: сначала у текущего поиска, затем самую свежую."""
    if session.pending_search:
        folder = DATA_DIR / session.pending_search["folder_name"]

        if (folder / "listings.json").exists():
            return folder

    if session.active_job and session.active_job.get("folder"):
        folder = Path(session.active_job["folder"])

        if folder.exists():
            return folder

    if not DATA_DIR.exists():
        return None

    folders = [
        item for item in DATA_DIR.iterdir()
        if item.is_dir() and (item / "listings.json").exists()
    ]

    if not folders:
        return None

    return max(folders, key=lambda item: item.stat().st_mtime)


def read_listings(folder: Path) -> list:
    file_path = folder / "listings.json"

    if not file_path.exists():
        return []

    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))

        if isinstance(data, list):
            return data

        if isinstance(data, dict):
            for key in LISTINGS_KEYS:
                if isinstance(data.get(key), list):
                    return data[key]

        return []

    except Exception as exc:
        log.error("Ошибка чтения результатов %s: %s", file_path, exc)
        return []
