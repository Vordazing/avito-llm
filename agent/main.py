"""Запуск агента: логирование, проверка Ollama, цикл ввода."""

from __future__ import annotations

import logging

from .config import LOG_FILE, MODEL, ensure_dirs
from .handlers import ExitAgent, handle_message
from .llm import check_connection
from .state import Session
from .ui import say

log = logging.getLogger(__name__)


def setup_logging() -> None:
    """Подробный лог — в файл, только предупреждения и ошибки — в консоль."""
    root = logging.getLogger()

    if root.handlers:  # уже настроено
        return

    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    console.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)

    root.addHandler(console)
    root.addHandler(file_handler)

    # httpx (его использует ollama) пишет строку на каждый запрос — это шум.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    setup_logging()
    ensure_dirs()

    session = Session()
    session.load()

    print("=" * 55)
    print("          AVITO AI AGENT v1")
    print("=" * 55)
    print(f"Модель Ollama: {MODEL}")
    print("Подключение к локальной модели...")

    try:
        check_connection()
        print("Статус: подключено")
    except Exception as exc:
        log.error("Нет подключения к Ollama: %s", exc)
        print("Статус: ошибка подключения")
        print(f"Ошибка: {exc}")
        print()
        print("Проверь, что Ollama запущена и модель установлена.")
        return

    print("AI-агент готов к работе.")
    print("=" * 55)
    print("Можешь писать.")
    print("Для завершения напиши «выход».")
    print()

    while True:
        try:
            handle_message(session, input("Ты: "))

        except KeyboardInterrupt:
            print()
            say("Для выхода напиши «выход».")

        except (ExitAgent, EOFError):
            break

        except Exception as exc:
            log.exception("Необработанная ошибка в цикле диалога")
            say(f"Произошла ошибка: {exc}")

