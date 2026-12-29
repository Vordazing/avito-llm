"""Настройки прокси-режима из proxy_config.json."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


@dataclass
class ProxyConfig:
    proxies: list[dict]
    workers: int = 1
    delay_min: float = 2.0
    delay_max: float = 4.0
    start_stagger: float = 0.0
    max_blocked: int = 1


def load_proxy_config(path: str | Path) -> ProxyConfig:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"нет файла настроек прокси: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"ошибка JSON в {path}: {exc}") from exc

    entries = [raw] if raw.get("server") else raw.get("proxies", [])
    proxies, seen = [], set()
    for entry in entries:
        server = str(entry.get("server", "")).strip()
        if not server:
            continue
        if "://" not in server:
            server = "http://" + server
        proxy = {"server": server}
        if entry.get("username"):
            if urlparse(server).scheme.startswith("socks"):
                raise ValueError("Chromium не умеет SOCKS с паролем, возьмите HTTP-прокси")
            proxy["username"] = str(entry["username"])
            proxy["password"] = str(entry.get("password", ""))
        key = (server, proxy.get("username"))
        if key not in seen:
            seen.add(key)
            proxies.append(proxy)
    if not proxies:
        raise ValueError(f"в {path} не указано ни одного прокси")

    config = ProxyConfig(proxies=proxies)
    for name in ("workers", "max_blocked"):
        setattr(config, name, int(raw.get(name, getattr(config, name))))
    for name in ("delay_min", "delay_max", "start_stagger"):
        setattr(config, name, float(raw.get(name, getattr(config, name))))
    if len(proxies) == 1:
        config.workers = 1
    if not 1 <= config.workers <= 10:
        raise ValueError("workers должен быть от 1 до 10")
    if not 1 <= config.delay_min <= config.delay_max:
        raise ValueError("нужно 1 <= delay_min <= delay_max")
    if config.max_blocked < 1:
        raise ValueError("max_blocked должен быть не меньше 1")
    return config
