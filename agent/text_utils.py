"""Чистые текстовые функции: нормализация, разбор чисел, да/нет.

Здесь нет ни Ollama, ни print, ни состояния: функции можно тестировать отдельно.
"""

from __future__ import annotations

import re
from typing import Any

from .config import MAX_LIMIT
from .scope import ROUTER_PATTERN

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g",
    "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k",
    "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}

# «iPhone 13», «айфон 15 pro max» и т.п.
_IPHONE_MODEL = (
    r"(?:iphone|айфон)\s*(\d{1,2})"
    r"(?:\s*(pro\s*max|pro|max|plus|mini))?"
)

# Слова, которые не нужны в названии папки роутеров.
_ROUTER_FILLER = r"роутер\w*|маршрутизатор\w*|routers?|wi-?fi|вай-?фай"

# Слова, после которых число означает количество объявлений.
_COUNT_UNITS = r"(?:шт|штук|объявлен\w*|результат\w*|вариант\w*)"


# ---------------------------------------------------------------------------
# Запрос и папка результатов
# ---------------------------------------------------------------------------

def transliterate(text: str) -> str:
    text = text.lower().strip()
    result = "".join(_TRANSLIT.get(char, char) for char in text)
    result = re.sub(r"[^a-z0-9]+", "_", result)
    return result.strip("_") or "search"


def make_folder_name(query: str) -> str:
    """
    Все варианты одной модели iPhone сохраняются в общей папке.

    iPhone 13 Pro     -> iphone_13
    iPhone 13 Pro Max -> iphone_13
    iPhone 15         -> iphone_15
    """
    match = re.search(_IPHONE_MODEL, query, re.IGNORECASE)

    if match:
        return f"iphone_{match.group(1)}"

    # Все формы слова («роутер», «роутеры», «маршрутизатор») — одна общая папка.
    # Если указан бренд или модель, папка получает суффикс:
    #   роутеры            -> routers
    #   роутер TP-Link     -> routers_tp_link
    #   TP-Link Archer C6  -> routers_tp_link_archer_c6
    if ROUTER_PATTERN.search(query):
        rest = re.sub(_ROUTER_FILLER, " ", query, flags=re.IGNORECASE)
        rest = re.sub(r"[\s_.,]+", " ", rest).strip(" -")

        return f"routers_{transliterate(rest)}" if rest else "routers"

    return transliterate(query)


def normalize_query(query: str) -> str:
    query = str(query or "").strip()

    # Убираем типичные ошибки форматирования модели.
    query = re.sub(r"\.model\b", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+", " ", query)

    return query.strip(" .,")


def normalize_seller_type(value: Any) -> str | None:
    if value is None:
        return None

    value = str(value).strip().lower()

    if value in ("", "все", "всё", "любой", "любые", "всех"):
        return None

    if any(x in value for x in ("частн", "частник")):
        return "Частное лицо"

    if any(x in value for x in ("компан", "организац")):
        return "Компания"

    return None


# ---------------------------------------------------------------------------
# Количество и модель
# ---------------------------------------------------------------------------

def extract_limit_from_message(message: str) -> int | None:
    """
    Количество меняется только при явном указании количества.

    Число в названии модели не считается количеством:
        «найди iphone 13»             -> None
        «найди 30 iphone 13 на avito» -> 30
    """
    # Прячем «iPhone 13», чтобы 13 не путалось с количеством.
    text = re.sub(_IPHONE_MODEL, "<model>", message, flags=re.IGNORECASE)

    patterns = [
        rf"(?:давай|покажи|найди|собери|нужно|хочу)\s+(\d+)\s*{_COUNT_UNITS}",
        rf"(\d+)\s*{_COUNT_UNITS}",
        r"(?:количество|лимит)\s*[:=]?\s*(\d+)",
        r"(?:покажи|собери|найди)\s+(\d+)\s*$",
        # «найди 30 iphone 13» / «найди 5 iphone»
        r"(?:покажи|собери|найди)\s+(\d+)\s+(?:<model>|iphone|айфон)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            value = int(match.group(1))

            if 1 <= value <= MAX_LIMIT:
                return value

    return None


def update_iphone_model(query: str, message: str) -> str:
    """
    Позволяет менять модель короткими сообщениями:
    «давай 15 модель» -> iPhone 15.
    """
    message_match = re.search(_IPHONE_MODEL, message, re.IGNORECASE)

    # Например: «давай 15 модель».
    # Число, за которым идёт «штук/объявлений…», — это количество, а не модель.
    if not message_match:
        message_match = re.search(
            r"(?:давай|лучше|поставь|нужен|нужна|модель)\s+(\d{1,2})(?!\d)"
            rf"(?!\s*{_COUNT_UNITS})\s*(?:модель)?",
            message,
            re.IGNORECASE,
        )

    if not message_match:
        return query

    if not re.search(r"(?:iphone|айфон)", query, re.IGNORECASE):
        return query

    number = message_match.group(1)

    suffix = ""

    if message_match.lastindex and message_match.lastindex >= 2:
        suffix = message_match.group(2) or ""

    suffix = re.sub(r"\s+", " ", suffix).strip()

    if suffix:
        return f"iPhone {number} {suffix.title()}"

    return f"iPhone {number}"


# ---------------------------------------------------------------------------
# Ответы на уточняющие вопросы
# ---------------------------------------------------------------------------

# Однозначные фразы: «город не важен».
_ANYWHERE_STRICT = re.compile(
    r"везде|по всей (?:росси\w*|стране|рф)|вся росси\w*|по росси\w*|по рф|"
    r"любой город|любом городе|все города|все регионы|по всем (?:городам|регионам)|регион не важен",
    re.IGNORECASE,
)
# Расплывчатые («не важно», «всё равно») годятся только как ответ на вопрос о городе.
_ANYWHERE_LOOSE = re.compile(
    r"без разницы|не важно|неважно|всё равно|все равно|по всем(?: городам| регионам)?",
    re.IGNORECASE,
)

_SAME_RE = re.compile(
    r"так же|также|тот же|тем же|там же|в том же|в этом же|как раньше|"
    r"как прошл\w+ раз|как в прошл\w+ раз|как и раньше|прежн\w+|"
    r"то же самое|тоже самое",
    re.IGNORECASE,
)

# Слова, по которым видно, что ответ — не название города.
_NOT_CITY_WORDS = {
    "так", "же", "также", "тот", "там", "знаю", "помню", "любой", "какой",
    "давай", "ладно", "может", "да", "нет", "ну", "хз", "не", "что", "как",
    "еще", "ещё", "тоже", "все", "всё", "ок", "окей",
}


def mentions_same(text: str) -> bool:
    """«Так же», «в том же городе», «как раньше» — то есть как в прошлый раз."""
    return bool(_SAME_RE.search(text))


def looks_like_city(text: str) -> bool:
    """Похоже ли короткое сообщение на название города («Казань», «в Нижнем Новгороде»)."""
    cleaned = re.sub(r"^(?:в|во|г\.?|город)\s+", "", text.strip(), flags=re.IGNORECASE)

    if not re.fullmatch(r"[А-Яа-яЁёA-Za-z-]{3,}(?:\s+[А-Яа-яЁёA-Za-z-]{3,})?", cleaned):
        return False

    return not (set(cleaned.lower().split()) & _NOT_CITY_WORDS)


def mask_models(text: str) -> str:
    """«найди 30 iPhone 13» -> «найди 30 <model>» (чтобы 13 не считалось числом)."""
    return re.sub(_IPHONE_MODEL, "<model>", text, flags=re.IGNORECASE)


def mentions_anywhere(text: str, loose: bool = False) -> bool:
    """Пользователь сказал, что город не важен («везде», «по всей России»).

    loose=True — ещё и «не важно», «всё равно» (только когда спросили про город).
    """
    if _ANYWHERE_STRICT.search(text):
        return True

    return loose and bool(_ANYWHERE_LOOSE.search(text))


def parse_limit_answer(text: str) -> int | None:
    """Ответ на вопрос «сколько объявлений?»: «30», «давай 50 штук». Без числа — None."""
    # Номер модели не считаем, «давай 15 модель» — это смена модели, а не количество.
    text = mask_models(text.lower().strip())

    if "модел" in text:
        return None

    if len(text.split()) <= 4:
        match = re.search(r"\d+", text)

        if match and 1 <= int(match.group()) <= MAX_LIMIT:
            return int(match.group())

    return None


# ---------------------------------------------------------------------------
# Подтверждение / отмена
# ---------------------------------------------------------------------------

def is_affirmative(message: str) -> bool:
    text = message.lower().strip()

    return bool(re.fullmatch(
        r"(да|давай|запускай|подтверждаю|подтверждаю запуск|"
        r"начинай|всё верно|все верно|ок|окей|поехали|запусти)[!. ]*",
        text,
    ))


def is_negative(message: str) -> bool:
    text = message.lower().strip()

    return bool(re.fullmatch(
        r"(нет|отмена|отмени|не надо|не запускай|стоп)[!. ]*",
        text,
    ))
