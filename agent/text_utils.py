"""Чистые текстовые функции: нормализация, разбор чисел, да/нет.

Здесь нет ни Ollama, ни print, ни состояния: функции можно тестировать отдельно.
"""

from __future__ import annotations

import re
from typing import Any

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

_IPHONE_MODEL = (
    r"(?:iphone|айфон)\s*(\d{1,2})"
    r"(?:\s*(pro\s*max|pro|max|plus|mini))?"
)

_ROUTER_FILLER = r"роутер\w*|маршрутизатор\w*|routers?|wi-?fi|вай-?фай"

_COUNT_UNITS = r"(?:шт|штук|объявлен\w*|результат\w*|вариант\w*)"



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

    if ROUTER_PATTERN.search(query):
        rest = re.sub(_ROUTER_FILLER, " ", query, flags=re.IGNORECASE)
        rest = re.sub(r"[\s_.,]+", " ", rest).strip(" -")

        return f"routers_{transliterate(rest)}" if rest else "routers"

    return transliterate(query)


def normalize_query(query: str) -> str:
    query = str(query or "").strip()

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



def extract_limit_from_message(message: str) -> int | None:
    """
    Количество меняется только при явном указании количества.

    Число в названии модели не считается количеством:
        «найди iphone 13»             -> None
        «найди 30 iphone 13 на avito» -> 30
    """
    text = re.sub(_IPHONE_MODEL, "<model>", message, flags=re.IGNORECASE)

    patterns = [
        rf"(?:давай|покажи|найди|собери|нужно|хочу)\s+(\d+)\s*{_COUNT_UNITS}",
        rf"(\d+)\s*{_COUNT_UNITS}",
        r"(?:первые|первых)\s+(\d+)\b",
        r"(?:количество|лимит)\b[^\d]{0,20}?(\d+)",
        r"(?:покажи|собери|найди)\s+(\d+)\s*$",
        r"(?:покажи|собери|найди)\s+(\d+)\s+(?:<model>|iphone|айфон)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            value = int(match.group(1))

            if value >= 1:
                return value

    return None


def update_iphone_model(query: str, message: str) -> str:
    """
    Позволяет менять модель короткими сообщениями:
    «давай 15 модель» -> iPhone 15. «Лимит поставь 2» модель НЕ меняет.
    """
    mentions_limit_only = (
        re.search(r"лимит|количество", message, re.IGNORECASE)
        and not re.search(r"модел", message, re.IGNORECASE)
    )
    if mentions_limit_only:
        return query

    message_match = re.search(_IPHONE_MODEL, message, re.IGNORECASE)

    if not message_match:
        message_match = re.search(
            r"(?:давай|лучше|нужен|нужна|модель(?:\s+на|\s+до|\s+поставь|\s+сделай)?)\s+(\d{1,2})(?!\d)"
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



_ANYWHERE_STRICT = re.compile(
    r"везде|по всей (?:росси\w*|стране|рф)|вся росси\w*|по росси\w*|по рф|"
    r"любой город|любом городе|все города|все регионы|по всем (?:городам|регионам)|регион не важен",
    re.IGNORECASE,
)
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

_NOT_CITY_WORDS = {
    "так", "же", "также", "тот", "там", "знаю", "помню", "любой", "какой",
    "давай", "ладно", "может", "да", "нет", "ну", "хз", "не", "что", "как",
    "еще", "ещё", "тоже", "все", "всё", "ок", "окей",
}


def mentions_same(text: str) -> bool:
    """«Так же», «в том же городе», «как раньше» — то есть как в прошлый раз."""
    return bool(_SAME_RE.search(text))


# Основные города и их устойчивые основы: позволяют вернуть именительный падеж
# из «в Самаре», «на Казань», «самру» и т.п. «Ростов» по умолчанию — Ростов-на-Дону,
# потому что /rostov на Авито ведёт в маленький Ростов Ярославской области.
_CITY_STEMS = [
    ("Москва", ("москв",), ("москва", "москве", "москву", "москвой")),
    ("Санкт-Петербург", ("санкт-петербург", "петербург"), ("спб", "питер", "питере")),
    ("Самара", ("самар",), ("самру", "самаре", "самару", "самары")),
    ("Ростов-на-Дону", ("ростов-на-дону", "ростов на дону", "ростов"), ()),
    ("Казань", ("казан",), ("казань",)),
    ("Екатеринбург", ("екатеринбург",), ()),
    ("Новосибирск", ("новосибирск",), ()),
    ("Нижний Новгород", ("нижний новгород", "нижнего новгорода", "нижнем новгороде"), ("н новгород", "нн")),
    ("Краснодар", ("краснодар",), ()),
    ("Воронеж", ("воронеж",), ()),
    ("Челябинск", ("челябинск",), ()),
    ("Уфа", ("уфа", "уфе", "уфу"), ()),
    ("Пермь", ("пермь", "перми", "пермь"), ()),
    ("Омск", ("омск",), ()),
    ("Волгоград", ("волгоград",), ()),
    ("Тюмень", ("тюмень", "тюмени"), ()),
    ("Красноярск", ("красноярск",), ()),
    ("Саратов", ("саратов",), ()),
    ("Владивосток", ("владивосток",), ()),
    ("Сочи", ("сочи",), ()),
    ("Калининград", ("калининград",), ()),
    ("Ярославль", ("ярославл",), ()),
    ("Тула", ("тула", "туле", "тулу"), ()),
    ("Иркутск", ("иркутск",), ()),
    ("Хабаровск", ("хабаровск",), ()),
    ("Мурманск", ("мурманск",), ()),
    ("Оренбург", ("оренбург",), ()),
    ("Пенза", ("пенза", "пензе", "пензу"), ()),
    ("Тамбов", ("тамбов",), ()),
    ("Белгород", ("белгород",), ()),
    ("Тверь", ("тверь", "твери"), ()),
    ("Ставрополь", ("ставрополь", "ставрополе"), ()),
    ("Курск", ("курск",), ()),
    ("Владимир", ("владимир",), ()),
    ("Рязань", ("рязань", "рязани"), ()),
    ("Липецк", ("липецк",), ()),
    ("Брянск", ("брянск",), ()),
    ("Иваново", ("иваново", "иванове"), ()),
    ("Смоленск", ("смоленск",), ()),
    ("Псков", ("псков",), ()),
    ("Орёл", ("орел", "орл", "орёл", "орле"), ("орёл", "орел")),
]

_CASE_ENDINGS = {"", "а", "у", "е", "и", "ы", "о", "ом", "ой", "ю", "ам", "ами", "ах", "ь", "ев", "ёв"}


def _clean_region_phrase(value: str) -> str:
    text = str(value or "").strip().strip(" .,!?«»\"'")
    text = re.sub(r"^(?:город|г\.?)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:в|во|из)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _match_known_city(text: str) -> str | None:
    normalized = text.lower().replace("ё", "е").replace("—", "-")
    normalized_hyphen = normalized.replace(" - ", "-").replace(" ", "-")

    for canonical, stems, exact in _CITY_STEMS:
        if normalized in exact:
            return canonical
        for stem in stems:
            stem_n = stem.replace("ё", "е")
            if normalized.startswith(stem_n) and normalized[len(stem_n):] in _CASE_ENDINGS:
                return canonical
            stem_hyphen = stem_n.replace(" ", "-")
            if normalized_hyphen.startswith(stem_hyphen) and normalized_hyphen[len(stem_hyphen):] in _CASE_ENDINGS:
                return canonical

    return None


def normalize_region(value: str | None) -> str | None:
    """Приводит город к именительному падежу и читаемому регистру."""
    if not value:
        return None

    cleaned = _clean_region_phrase(value)
    if not cleaned or mentions_anywhere(cleaned):
        return None

    known = _match_known_city(cleaned)
    if known:
        return known

    words = cleaned.split()
    if len(words) <= 4 and all(re.fullmatch(r"[А-Яа-яЁёA-Za-z-]+", w) for w in words):
        return "-".join(part[:1].upper() + part[1:] for part in cleaned.split("-"))

    return cleaned


def extract_region_from_message(message: str) -> str | None:
    """Достаёт явно названный город из текста, если модель не вернула region."""
    if mentions_anywhere(message):
        return None

    patterns = [
        r"(?:поменяй|смени|измени)\s+город\s+(?:на\s+|в\s+)?([А-Яа-яЁё][А-Яа-яЁё-]{2,})",
        r"\bгород\s+(?:на\s+|в\s+)?([А-Яа-яЁё][А-Яа-яЁё-]{2,})",
        r"\b(?:в|во)\s+([А-Яа-яЁё][А-Яа-яЁё-]{2,}(?:\s+[А-Яа-яЁё][А-Яа-яЁё-]{2,})?)\b",
    ]

    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if not match:
            continue
        candidate = match.group(1).strip()
        known = _match_known_city(candidate)
        if known:
            return known
        if pattern is patterns[0] or pattern is patterns[1]:
            normalized = normalize_region(candidate)
            if normalized and normalized.lower() not in {"частных", "лиц", "все", "частники"}:
                return normalized

    return None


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
    text = mask_models(text.lower().strip())

    if "модел" in text:
        return None

    if len(text.split()) <= 4:
        match = re.search(r"\d+", text)

        if match and int(match.group()) >= 1:
            return int(match.group())

    return None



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
