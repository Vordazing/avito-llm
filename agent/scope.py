"""Ограничение тем поиска (временная заглушка).

Сейчас агент ищет только iPhone (любые модели) и роутеры (любые модели и бренды).
Всё остальное (машины, ноутбуки и т.д.) он вежливо отклоняет.

Как расширить:  добавь строку в TOPICS — название темы и регулярку с ключевыми словами.
Как выключить:  RESTRICT_TOPICS = False в config.py — тогда искать можно что угодно.
"""

from __future__ import annotations

import re

from .config import RESTRICT_TOPICS

ROUTER_PATTERN = re.compile(
    r"роутер|маршрутизатор|router|tp-?link|mercusys|tenda|keenetic|zyxel|"
    r"d-?link|mikrotik|netgear|ubiquiti|archer|\brt-?(?:ax|ac|n)\d",
    re.IGNORECASE,
)

TOPICS: dict[str, re.Pattern] = {
    "iPhone (любые модели)": re.compile(
        r"iphone|айфон|ифон",
        re.IGNORECASE,
    ),
    "роутеры и маршрутизаторы (любые модели и бренды)": ROUTER_PATTERN,
}


def is_in_scope(query: str) -> bool:
    """Подходит ли поисковый запрос под разрешённые темы."""
    if not RESTRICT_TOPICS:
        return True

    return any(pattern.search(query) for pattern in TOPICS.values())


def scope_description() -> str:
    return "; ".join(TOPICS)


def refusal_text() -> str:
    return (
        "Пока я умею искать только: "
        + scope_description()
        + ". Остальное (машины, ноутбуки и т.п.) добавим позже."
    )
