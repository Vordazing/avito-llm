"""Настройки агента: модель, пути, значения по умолчанию.

Всё, что хочется менять без чтения кода (модель, лимиты, пути), живёт здесь.
"""

from pathlib import Path
from db.database import DB_PATH

MODEL = "qwen2.5:7b"

AGENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AGENT_DIR.parent
SCRAPER_SCRIPT = PROJECT_ROOT / "scraper" / "search_avito.py"
DB_DIR = DB_PATH.parent
STATE_FILE = AGENT_DIR / "state.json"
LOG_FILE = AGENT_DIR / "agent.log"

DEFAULT_LIMIT = 1

RESTRICT_TOPICS = True

# False — перед каждым запуском показывать параметры и ждать «да» от пользователя.
AUTO_RUN = False
CLARIFY_FIELDS: tuple[str, ...] = ()

HISTORY_KEEP = 30
DIALOG_KEEP = 8
RESULTS_PREVIEW = 20

def ensure_dirs() -> None:
    DB_DIR.mkdir(parents=True, exist_ok=True)
