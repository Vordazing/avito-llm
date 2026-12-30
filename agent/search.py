"""Параметры поиска: собрать из ответа модели и изменить по просьбе пользователя.

Модуль ничего не печатает и не вызывает Ollama: он получает уже готовый
ответ модели (dict) и возвращает новый словарь с параметрами.
"""

from __future__ import annotations

import re
from typing import Any

from .config import CLARIFY_FIELDS, DEFAULT_LIMIT
from .text_utils import (
    extract_limit_from_message,
    extract_region_from_message,
    make_folder_name,
    mask_models,
    looks_like_city,
    mentions_anywhere,
    mentions_same,
    normalize_query,
    normalize_region,
    normalize_seller_type,
    parse_limit_answer,
    update_iphone_model,
)


def _limit_from_model(llm_result: dict, message: str) -> int | None:
    """Количество от модели принимаем, только если это число есть в самом сообщении.

    Так «13» из «iPhone 13» не превратится в «13 объявлений», даже если модель ошиблась.
    """
    try:
        value = llm_result.get("limit")

        if value is None:
            return None

        value = int(value)

        if value < 1:
            return None

        if re.search(rf"(?<!\d){value}(?!\d)", mask_models(message)):
            return value
    except (ValueError, TypeError):
        pass

    return None


_SELLER_WORDS = re.compile(r"частн|компан|организац|продав|магазин", re.IGNORECASE)


def _seller_from_message(message: str, llm_value: Any = None) -> str | None:
    """Тип продавца детерминированно из текста, с моделью как запасным вариантом."""
    if re.search(r"(?:все|любые|любой)\s+продавц|без\s+фильтра\s+продавц", message, re.I):
        return None
    if re.search(r"частн", message, re.I):
        return "Частное лицо"
    if re.search(r"компан|организац|магазин", message, re.I):
        return "Компания"
    return normalize_seller_type(llm_value)
_EXTRACT_INTENT = re.compile(
    r"извлеч|вытащ|распозн|прочитай|считай|данн\w*\s+(?:с|из)\s+(?:короб|этикет)",
    re.IGNORECASE,
)
_FIELD_ALIASES = {
    "sn": re.compile(r"серийн\w*\s*(?:номер\w*)?|серийник|serial\s*(?:no|number)?|\bs\s*/?\s*n\b|\bsn\b", re.I),
    "imei": re.compile(r"\bimei\b|имеи|имей|мей\s*код", re.I),
    "mac": re.compile(r"\bmac\b|мак\s*(?:-?адрес)?", re.I),
    "model": re.compile(r"номер\s+модел\w*|model\s+number", re.I),
    "ios": re.compile(r"верси\w*\s+ios|ios\s+version", re.I),
}
_DEFAULT_EXTRACT_FIELDS = {
    "iphone": ("sn", "imei"),
    "router": ("router_sn", "mac"),
}
_ROUTER_TYPE = re.compile(
    r"роутер|маршрутизатор|router|tp-?link|mercusys|tenda|keenetic|zyxel|"
    r"d-?link|mikrotik|netgear|ubiquiti|archer|beeline\s+smartbox",
    re.I,
)
_IPHONE_TYPE = re.compile(r"iphone|айфон|ифон", re.I)


def _device_type_from_text(text: str) -> str | None:
    if _ROUTER_TYPE.search(text):
        return "router"
    if _IPHONE_TYPE.search(text):
        return "iphone"
    return None


_MATCH_COUNT_WORDS = re.compile(
    r"(?:^\s*втор\w*(?:\s+(?:вариант|случай))?\s*[.!)]?\s*$|\bвтор\w*\s+(?:вариант|случа\w*)|"
    r"\b\d+\s+(?:mac|мак|imei|серийн\w*\s*номер)\b|\bискать\s+дальше\b|\bгде\b.*\b(?:есть|найден|распознан|прочитан)\w*|"
    r"\b(?:до|пока|именно|только)\b.*\b(?:найд\w*|распозн\w*|прочитан\w*|объявлен\w*)\b|"
    r"\b(?:с|у)\s+(?:найден\w*\s+|распознан\w*\s+)?(?:mac|мак(?:-?адрес)?|imei|серийн\w*\s+номер|серийник))",
    re.I,
)
_LISTING_COUNT_WORDS = re.compile(
    r"(?:^\s*перв\w*(?:\s+(?:вариант|случай))?\s*[.!)]?\s*$|\bперв\w*\s+(?:вариант|случа\w*)|\bвсего\s+\d+\s+объявлен\w*|\b\d+\s+объявлен\w*\s+всего|"
    r"\bиз\s+(?:них|всех|кажд\w*)\b|\bв\s+кажд\w*\s+объявлен\w*|\bдля\s+кажд\w*\s+объявлен\w*|"
    r"\bсначала\s+найди\b|\bперв\w*\s+\d+\b|\bровно\s+\d+\s+найденн\w*\s+объявлен\w*|"
    r"\bпо\s+всем\s+(?:найденн\w*\s+)?объявлен\w*|\bвсе\s+(?:найденн\w*\s+)?объявлен\w*|"
    r"\bвсе\b|\bобъявлен\w*.*\bбудут\s+найден\w*)", re.I
)
_COUNT_MODE_CHOICE = re.compile(
    r"^\s*(?:перв\w*(?:\s+вариант)?|втор\w*(?:\s+вариант)?)\s*[.!)]?\s*$",
    re.I,
)


def _extract_count_mode(message: str) -> str | None:
    if _MATCH_COUNT_WORDS.search(message):
        return "matches"
    if _LISTING_COUNT_WORDS.search(message):
        return "listings"
    return None


def _extract_fields(message: str, query: str, llm_result: dict) -> list[str]:
    """Normalize an extraction request to the OCR field keys for this device."""
    device = "router" if re.search(r"роутер|маршрутизатор|router", query, re.I) else "iphone"
    requested = []

    raw_fields = llm_result.get("extract_fields") or []
    if isinstance(raw_fields, str):
        raw_fields = re.split(r"[,;/\s]+", raw_fields)
    if isinstance(raw_fields, list):
        requested.extend(str(value).strip().lower() for value in raw_fields)

    for key, pattern in _FIELD_ALIASES.items():
        if pattern.search(message):
            requested.append(key)

    normalized = []
    for key in requested:
        if key in ("serial", "serial_number", "router_sn"):
            key = "router_sn" if device == "router" else "sn"
        if key == "sn":
            key = "router_sn" if device == "router" else "sn"
        if key in ("sn", "router_sn", "mac", "imei", "model", "ios") and key not in normalized:
            normalized.append(key)

    extraction_requested = bool(llm_result.get("extract")) or bool(normalized) or bool(_EXTRACT_INTENT.search(message))
    if not extraction_requested:
        return []
    if normalized:
        return normalized
    return list(_DEFAULT_EXTRACT_FIELDS[device])


def _inherited_region(region: str, message: str, context: str) -> bool:
    """Город «подтянулся» из прошлых реплик/поиска, а в этом сообщении его нет."""
    stem = region.lower()[: max(3, len(region) - 2)]

    return stem in context.lower() and stem not in message.lower()


def build_search(
    message: str, llm_result: dict, context: str = ""
) -> tuple[dict[str, Any], list[str]] | None:
    """Создаёт новый поиск.

    Город, продавец и количество берутся только из ТЕКУЩЕГО сообщения:
    context — прошлые реплики и прошлый черновик, из них ничего не наследуем.

    Возвращает (параметры, что_нужно_уточнить) или None, если непонятно, что искать.
    Пока параметр не уточнён, в словаре лежит значение по умолчанию.
    """
    query = normalize_query(llm_result.get("query", ""))

    if not query:
        if not _extract_fields(message, "", llm_result):
            return None
        query = "устройство"

    limit = extract_limit_from_message(message)

    if limit is None:
        limit = _limit_from_model(llm_result, message)

    region_raw = str(llm_result.get("region") or "").strip()

    if region_raw and _inherited_region(region_raw, message, context):
        region_raw = ""

    message_region = extract_region_from_message(message)
    region = None if mentions_anywhere(message) else normalize_region(message_region or region_raw)

    missing = []

    if not region and "region" in CLARIFY_FIELDS:
        missing.append("region")

    extract_fields = _extract_fields(message, query, llm_result)
    explicit_extract_fields = bool(llm_result.get("extract_fields")) or any(
        pattern.search(message) for pattern in _FIELD_ALIASES.values()
    )
    device_type = _device_type_from_text(query) or _device_type_from_text(message)
    model_mode = llm_result.get("extract_count_mode")
    model_mode = model_mode if model_mode in ("matches", "listings") else None
    count_mode = _extract_count_mode(message) or model_mode or ("matches" if extract_fields else None)

    search = {
        "query": query,
        "region": region,
        "limit": limit if limit is not None else DEFAULT_LIMIT,
        "seller_type": (
            _seller_from_message(message, llm_result.get("seller_type"))
            if _SELLER_WORDS.search(message)
            else None
        ),
        "folder_name": make_folder_name(query),
        "extract_fields": extract_fields,
        "extract_default_fields": bool(extract_fields) and not explicit_extract_fields,
        "device_type": device_type,
        "extract_count_mode": count_mode,
    }

    if extract_fields and not device_type:
        missing.append("device_type")

    return search, missing


def apply_changes(search: dict, message: str, llm_result: dict) -> dict[str, Any]:
    """Применяет к подготовленному поиску изменения из сообщения пользователя."""
    updated = dict(search)

    new_query = normalize_query(llm_result.get("query", ""))

    limit_only_change = bool(
        re.search(r"лимит|количество", message, re.I)
        and not re.search(r"модел|iphone|айфон|роутер", message, re.I)
    )
    if new_query and new_query.lower() not in ("null", "none") and not limit_only_change:
        updated["query"] = new_query

    region_raw = str(llm_result.get("region") or "").strip()
    message_region = extract_region_from_message(message)

    if mentions_same(message):
        pass
    elif mentions_anywhere(message):
        updated["region"] = None
    elif message_region or region_raw:
        updated["region"] = normalize_region(message_region or region_raw)

    if _SELLER_WORDS.search(message) or llm_result.get("seller_type") is not None:
        updated["seller_type"] = _seller_from_message(message, llm_result.get("seller_type"))

    explicit_limit = (
        None
        if _COUNT_MODE_CHOICE.fullmatch(message)
        else extract_limit_from_message(message)
    )

    if explicit_limit is not None:
        updated["limit"] = explicit_limit

    updated["query"] = update_iphone_model(updated["query"], message)
    updated["query"] = normalize_query(updated["query"])
    updated["folder_name"] = make_folder_name(updated["query"])

    extract_fields = _extract_fields(message, updated["query"], llm_result)
    if extract_fields:
        updated["extract_fields"] = extract_fields

    model_mode = llm_result.get("extract_count_mode")
    count_mode = _extract_count_mode(message) or (model_mode if model_mode in ("matches", "listings") else None)
    if count_mode:
        updated["extract_count_mode"] = count_mode
    elif extract_fields and not updated.get("extract_count_mode"):
        updated["extract_count_mode"] = "matches"

    if updated.get("extract_fields"):
        updated["device_type"] = (
            _device_type_from_text(updated["query"])
            or updated.get("device_type")
            or _device_type_from_text(message)
        )

    return updated


def answer_missing(
    search: dict,
    missing: list[str],
    message: str,
    llm_result: dict,
    action: str,
    last_region: str | None = None,
) -> list[str]:
    """Заполняет в search то, о чём спрашивали. Возвращает, что осталось неизвестным.

    Количество принимается только цифрой: из текста пользователя
    или от модели (если эта цифра действительно есть в сообщении).
    """
    left = list(missing)

    if "limit" in left:
        value = (
            extract_limit_from_message(message)
            or parse_limit_answer(message)
            or _limit_from_model(llm_result, message)
        )

        if value:
            search["limit"] = value
            left.remove("limit")

    if "region" in left:
        region_raw = str(llm_result.get("region") or "").strip()
        if mentions_same(message):
            if last_region:
                search["region"] = last_region
                left.remove("region")

        elif mentions_anywhere(message, loose=True) or mentions_anywhere(region_raw):
            search["region"] = None
            left.remove("region")

        elif region_raw:
            search["region"] = normalize_region(region_raw)
            left.remove("region")

        elif (
            "?" not in message
            and looks_like_city(message)
        ):
            cleaned = re.sub(
                r"^(?:в|во|г\.?|город)\s+", "", message.strip(), flags=re.IGNORECASE
            ).strip(" .,!?")

            if cleaned:
                search["region"] = cleaned[:1].upper() + cleaned[1:]
                left.remove("region")

    if "device_type" in left:
        device_type = _device_type_from_text(message)
        if device_type:
            search["device_type"] = device_type
            search["query"] = "роутер" if device_type == "router" else "iphone"
            search["folder_name"] = make_folder_name(search["query"])

            if search.get("extract_default_fields"):
                search["extract_fields"] = list(_DEFAULT_EXTRACT_FIELDS[device_type])
            elif device_type == "router":
                search["extract_fields"] = [
                    "router_sn" if key == "sn" else key
                    for key in search.get("extract_fields", [])
                ]
            else:
                search["extract_fields"] = [
                    "sn" if key == "router_sn" else key
                    for key in search.get("extract_fields", [])
                ]

            left.remove("device_type")

    if "extract_count_mode" in left:
        count_mode = _extract_count_mode(message)
        if count_mode:
            search["extract_count_mode"] = count_mode
            left.remove("extract_count_mode")

    return left
