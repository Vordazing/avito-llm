"""Настройки агента: модель, пути, значения по умолчанию.

Всё, что хочется менять без чтения кода (модель, лимиты, пути), живёт здесь.
"""

from pathlib import Path

MODEL = "qwen2.5:7b"

AGENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AGENT_DIR.parent
SCRAPER_SCRIPT = PROJECT_ROOT / "scraper" / "search_avito.py"
DATA_DIR = PROJECT_ROOT / "data"
STATE_FILE = AGENT_DIR / "state.json"
LOG_FILE = AGENT_DIR / "agent.log"

DEFAULT_LIMIT = 20
MAX_LIMIT = 500

RESTRICT_TOPICS = True

CLARIFY_FIELDS = ("region",)

HISTORY_KEEP = 30
DIALOG_KEEP = 8
RESULTS_PREVIEW = 20

LISTINGS_KEYS = ("listings", "results", "items", "ads")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
