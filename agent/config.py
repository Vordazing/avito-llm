"""Настройки агента: модель, пути, значения по умолчанию.

Всё, что хочется менять без чтения кода (модель, лимиты, пути), живёт здесь.
"""

from pathlib import Path

# --- Модель -----------------------------------------------------------------
MODEL = "qwen2.5:7b"

# --- Пути -------------------------------------------------------------------
# Структура проекта:
#   <PROJECT_ROOT>/agent/      <- этот пакет
#   <PROJECT_ROOT>/scraper/    <- парсер Avito
#   <PROJECT_ROOT>/data/       <- результаты поисков
AGENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AGENT_DIR.parent
SCRAPER_SCRIPT = PROJECT_ROOT / "scraper" / "search_avito.py"
DATA_DIR = PROJECT_ROOT / "data"
STATE_FILE = AGENT_DIR / "state.json"
LOG_FILE = AGENT_DIR / "agent.log"

# --- Параметры поиска -------------------------------------------------------
DEFAULT_LIMIT = 20       # только техническая заглушка в черновике, пока пользователь не ответил
MAX_LIMIT = 500          # верхняя граница, защита от опечаток и номеров моделей

# Временная заглушка: искать только темы из scope.py (iPhone и роутеры).
# False — разрешить любые запросы.
RESTRICT_TOPICS = True

# Количество объявлений агент спрашивает всегда, если оно не названо.
# Здесь — какие ещё параметры переспрашивать (уберите "region", чтобы не спрашивал город).
CLARIFY_FIELDS = ("region",)

# --- Прочее -----------------------------------------------------------------
HISTORY_KEEP = 30        # сколько последних запусков хранить в state.json
DIALOG_KEEP = 8          # сколько последних реплик диалога видит модель (чем больше, тем медленнее)
RESULTS_PREVIEW = 20     # сколько объявлений показывать по команде «результаты»

# Ключи, под которыми парсер может хранить список в listings.json
LISTINGS_KEYS = ("listings", "results", "items", "ads")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
