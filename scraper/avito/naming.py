"""Safe names for models and listing identifiers."""
from __future__ import annotations

import re


def safe_name(value: str, fallback: str = "listing") -> str:
    """Normalize a path component while preserving Unicode letters."""
    value = re.sub(r"[^\w.-]+", "_", value.strip(), flags=re.UNICODE)
    return value.strip("._")[:80] or fallback
