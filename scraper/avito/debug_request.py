"""Флаг --debug: IP, адрес и статус каждого перехода по страницам."""
from __future__ import annotations

import time

from .access import challenge_text

ENABLED = False
WAIT_SECONDS = 300
IP_CHECK_URL = "https://api.ipify.org"


def current_ip(page) -> str:
    try:
        return page.context.request.get(IP_CHECK_URL, timeout=3000).text().strip()
    except Exception as exc:
        return f"не удалось узнать ({type(exc).__name__})"


def goto(page, url: str, **kwargs):
    if not ENABLED:
        return page.goto(url, **kwargs)
    for attempt in (1, 2):
        print(f"\nIP: {current_ip(page)}\nЗапрос: {url}", flush=True)
        try:
            response = page.goto(url, **kwargs)
        except Exception as exc:
            print(f"Нет ответа: {str(exc).splitlines()[0]}", flush=True)
            if attempt == 2:
                raise
        else:
            status = response.status if response else None
            text = response.status_text if response else ""
            print(f"HTTP-статус: {status} {text}\nИтоговый URL: {page.url}", flush=True)
            if status in (200, 404, 410) or attempt == 2 or challenge_text(page):
                return response
        print(f"Пауза {WAIT_SECONDS // 60} минут, затем одна повторная попытка.", flush=True)
        time.sleep(WAIT_SECONDS)
