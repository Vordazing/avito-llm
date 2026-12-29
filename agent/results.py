"""Read Avito results from SQLite."""

from __future__ import annotations

from pathlib import Path

from db import get_database
from .config import DB_DIR
from .state import Session


def get_latest_folder(session: Session) -> Path | None:
    """Return a virtual model path for the most relevant stored results."""
    candidates = []
    if session.pending_search:
        candidates.append(session.pending_search.get("folder_name"))
    if session.active_job:
        candidates.append((session.active_job.get("params") or {}).get("folder_name"))
    candidates.extend((entry.get("params") or {}).get("folder_name") for entry in reversed(session.history))
    db = get_database()
    for model in candidates:
        if model and db.get_ads(model):
            return DB_DIR / "storage" / model
    stored = db.get_ads()
    return DB_DIR / "storage" / stored[-1]["model"] if stored else None


def read_listings(folder: Path) -> list[dict]:
    """Return ads for the model represented by a virtual path."""
    return get_database().get_ads(folder.name)
