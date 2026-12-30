"""SQLite persistence for Avito listings and OCR results."""

from .database import DB_PATH, Database, get_database

__all__ = ["DB_PATH", "Database", "get_database"]
