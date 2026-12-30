"""SQLite storage for listings, images, and device identifiers."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

DB_PATH = Path(__file__).resolve().parent / "app.db"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
SCHEMA_VERSION = 1


class Database:
    """One SQLite connection and the filesystem paths rooted beside it."""

    def __init__(self, path: str | Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_dir = self.path.parent / "storage"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.initialize()

    def initialize(self) -> None:
        """Create the current schema if it does not exist."""
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS ads (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                region TEXT,
                title TEXT NOT NULL,
                device_type TEXT NOT NULL CHECK (device_type IN ('iphone', 'router')),
                model TEXT NOT NULL,
                seller_type TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ads_device_type ON ads(device_type);
            CREATE INDEX IF NOT EXISTS idx_ads_model ON ads(model);
            CREATE TABLE IF NOT EXISTS ad_images_url (
                ad_id TEXT NOT NULL REFERENCES ads(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                url TEXT NOT NULL,
                PRIMARY KEY (ad_id, position)
            );
            CREATE TABLE IF NOT EXISTS ad_images_local (
                ad_id TEXT NOT NULL REFERENCES ads(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                path TEXT NOT NULL,
                PRIMARY KEY (ad_id, position)
            );
            CREATE TABLE IF NOT EXISTS iphone_data (
                ad_id TEXT PRIMARY KEY REFERENCES ads(id) ON DELETE CASCADE,
                sn TEXT, sn_confidence REAL, sn_photo_path TEXT,
                mac TEXT, mac_confidence REAL, mac_photo_path TEXT,
                imei TEXT, imei_confidence REAL, imei_photo_path TEXT
            );
            CREATE TABLE IF NOT EXISTS router_data (
                ad_id TEXT PRIMARY KEY REFERENCES ads(id) ON DELETE CASCADE,
                sn TEXT, sn_confidence REAL, sn_photo_path TEXT,
                mac TEXT, mac_confidence REAL, mac_photo_path TEXT
            );
        """)
        for table, columns in {
            "iphone_data": ("sn_confidence", "mac_confidence", "imei_confidence"),
            "router_data": ("sn_confidence", "mac_confidence"),
        }.items():
            existing = {row[1] for row in self.connection.execute(f"PRAGMA table_info({table})")}
            for column in columns:
                if column not in existing:
                    self.connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} REAL")
        version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if version < 1:
            for table, column in (
                ("iphone_data", "sn_confidence"),
                ("iphone_data", "mac_confidence"),
                ("iphone_data", "imei_confidence"),
                ("router_data", "sn_confidence"),
                ("router_data", "mac_confidence"),
            ):
                self.connection.execute(
                    f"UPDATE {table} SET {column}=CAST(ROUND({column} * 100) AS INTEGER) "
                    f"WHERE {column} IS NOT NULL"
                )
            self.connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def upsert_ad(self, ad: dict[str, Any], device_type: str, model: str) -> None:
        """Insert or update an Avito ad and its image URLs."""
        ad_id = str(ad["id"])
        urls = list(dict.fromkeys(ad.get("images") or []))
        with self.connection:
            self.connection.execute("""
                INSERT INTO ads(id, url, region, title, device_type, model, seller_type)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    url=excluded.url, region=excluded.region, title=excluded.title,
                    device_type=excluded.device_type, model=excluded.model,
                    seller_type=excluded.seller_type
            """, (ad_id, ad.get("url", ""), ad.get("region"), ad.get("title", ""),
                  device_type, model, ad.get("seller_type")))
            if "images" in ad:
                self.connection.execute("DELETE FROM ad_images_url WHERE ad_id=?", (ad_id,))
                self.connection.executemany(
                    "INSERT INTO ad_images_url(ad_id, position, url) VALUES (?, ?, ?)",
                    [(ad_id, index, url) for index, url in enumerate(urls, 1)],
                )

    def add_images(self, ad_id: str, paths: Iterable[str | Path]) -> None:
        """Replace an ad's local image paths with DB-relative paths."""
        stored = []
        for path in paths:
            absolute = Path(path).resolve()
            stored.append(absolute.relative_to(self.path.parent.resolve()).as_posix())
        with self.connection:
            self.connection.execute("DELETE FROM ad_images_local WHERE ad_id=?", (str(ad_id),))
            self.connection.executemany(
                "INSERT INTO ad_images_local(ad_id, position, path) VALUES (?, ?, ?)",
                [(str(ad_id), index, path) for index, path in enumerate(stored, 1)],
            )

    def save_identifier(self, ad_id: str, kind: str, value: str, confidence: float,
                        photo_path: str | Path) -> None:
        """Save an OCR value, confidence percent, and the source photo path."""
        row = self.connection.execute("SELECT device_type FROM ads WHERE id=?", (str(ad_id),)).fetchone()
        if row is None:
            raise KeyError(f"Unknown ad id: {ad_id}")
        iphone = row["device_type"] == "iphone"
        if kind not in {"sn", "router_sn", "mac", "imei"} or (kind == "imei" and not iphone):
            raise ValueError(f"Unsupported identifier {kind} for {row['device_type']}")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("OCR confidence must be between 0 and 1")
        confidence_percent = round(confidence * 100)
        path = Path(photo_path).resolve().relative_to(self.path.parent.resolve()).as_posix()
        column = "sn" if kind in {"sn", "router_sn"} else kind
        statements = {
            (True, "sn"): """INSERT INTO iphone_data(ad_id, sn, sn_confidence, sn_photo_path) VALUES (?, ?, ?, ?)
                ON CONFLICT(ad_id) DO UPDATE SET sn=excluded.sn, sn_confidence=excluded.sn_confidence,
                sn_photo_path=excluded.sn_photo_path""",
            (True, "mac"): """INSERT INTO iphone_data(ad_id, mac, mac_confidence, mac_photo_path) VALUES (?, ?, ?, ?)
                ON CONFLICT(ad_id) DO UPDATE SET mac=excluded.mac, mac_confidence=excluded.mac_confidence,
                mac_photo_path=excluded.mac_photo_path""",
            (True, "imei"): """INSERT INTO iphone_data(ad_id, imei, imei_confidence, imei_photo_path) VALUES (?, ?, ?, ?)
                ON CONFLICT(ad_id) DO UPDATE SET imei=excluded.imei, imei_confidence=excluded.imei_confidence,
                imei_photo_path=excluded.imei_photo_path""",
            (False, "sn"): """INSERT INTO router_data(ad_id, sn, sn_confidence, sn_photo_path) VALUES (?, ?, ?, ?)
                ON CONFLICT(ad_id) DO UPDATE SET sn=excluded.sn, sn_confidence=excluded.sn_confidence,
                sn_photo_path=excluded.sn_photo_path""",
            (False, "mac"): """INSERT INTO router_data(ad_id, mac, mac_confidence, mac_photo_path) VALUES (?, ?, ?, ?)
                ON CONFLICT(ad_id) DO UPDATE SET mac=excluded.mac, mac_confidence=excluded.mac_confidence,
                mac_photo_path=excluded.mac_photo_path""",
        }
        with self.connection:
            self.connection.execute(
                statements[iphone, column], (str(ad_id), value, confidence_percent, path))

    def get_ads_for_ocr(self, device_type: str, model: str) -> list[dict[str, Any]]:
        """Return ads and existing local photos for an OCR model."""
        rows = self.connection.execute("""
            SELECT a.*, GROUP_CONCAT(i.path, char(10)) AS local_paths
            FROM ads AS a LEFT JOIN ad_images_local AS i ON i.ad_id=a.id
            WHERE a.device_type=? AND a.model=? GROUP BY a.id ORDER BY a.rowid
        """, (device_type, model)).fetchall()
        return [dict(row) | {"local_paths": row["local_paths"].splitlines() if row["local_paths"] else []}
                for row in rows]

    def get_ad(self, ad_id: str) -> dict[str, Any] | None:
        """Return one ad with ordered image URL and local path arrays."""
        row = self.connection.execute("SELECT * FROM ads WHERE id=?", (str(ad_id),)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["images"] = [r[0] for r in self.connection.execute(
            "SELECT url FROM ad_images_url WHERE ad_id=? ORDER BY position", (str(ad_id),))]
        item["files"] = [r[0] for r in self.connection.execute(
            "SELECT path FROM ad_images_local WHERE ad_id=? ORDER BY position", (str(ad_id),))]
        item["saved_images"] = len(item["files"])
        item["status"] = "completed" if item["files"] and len(item["files"]) >= len(item["images"]) else "partial"
        return item

    def get_ads(self, model: str | None = None) -> list[dict[str, Any]]:
        """Return stored ads, optionally filtered by model."""
        if model:
            rows = self.connection.execute("SELECT id FROM ads WHERE model=? ORDER BY rowid", (model,)).fetchall()
        else:
            rows = self.connection.execute("SELECT id FROM ads ORDER BY rowid").fetchall()
        return [item for row in rows if (item := self.get_ad(row[0])) is not None]

    def get_images_for_ocr(self, device_type: str, model: str) -> list[tuple[str, str, str]]:
        """Return (ad id, stored path, absolute path) for available photos."""
        result = []
        for ad in self.get_ads_for_ocr(device_type, model):
            for stored in ad["local_paths"]:
                absolute = self.path.parent / stored
                if absolute.is_file() and absolute.suffix.lower() in IMAGE_EXTS:
                    result.append((ad["id"], stored, str(absolute)))
        return result


_DEFAULT: Database | None = None


def get_database() -> Database:
    """Return the process-wide database connection."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Database(DB_PATH)
    return _DEFAULT
