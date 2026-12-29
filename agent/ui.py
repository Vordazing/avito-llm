"""Весь вывод в консоль. Логики здесь нет: только форматирование.

Когда будет Telegram-интерфейс, достаточно написать аналогичный модуль,
который отправляет те же данные в чат.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import RESTRICT_TOPICS, RESULTS_PREVIEW
from .scope import scope_description


def say(text: str) -> None:
    print(f"Агент: {text}")



def print_search_summary(search: dict[str, Any], auto_run: bool = False) -> None:
    print()
    print("=" * 55)
    print("ПАРАМЕТРЫ ПОИСКА")
    print("=" * 55)

    print(f"Запрос:             {search['query']}")
    print(f"Город:              {search['region'] or 'Все регионы'}")
    print(f"Количество:         {search['limit']}")
    print(f"Тип продавца:       {search['seller_type'] or 'Все продавцы'}")
    print(f"Папка результатов:  {search['folder_name']}")
    fields = search.get("extract_fields") or []
    if fields:
        names = {
            "sn": "серийный номер", "router_sn": "серийный номер",
            "mac": "MAC-адрес", "imei": "IMEI",
            "model": "номер модели", "ios": "версия iOS",
        }
        print(f"Извлекать при поиске: {', '.join(names.get(key, key) for key in fields)}")
        mode = search.get("extract_count_mode")
        if mode == "matches":
            print("Считать количество по: распознанным данным")
        elif mode == "listings":
            print("Считать количество по: всем найденным объявлениям")

    print("=" * 55)
    if auto_run:
        print("Запускаю автоматически. Прервать сбор можно сочетанием Ctrl+C.")
    else:
        print("Запуск отложен. Можно изменить параметры обычным сообщением.")
        print("Напиши «да» или «запускай» для старта, «отмена» — для отмены.")
    print()


_JOB_MESSAGES = {
    "success": "Парсер успешно завершил работу.",
    "restricted": "Avito ограничил доступ или требуется ручная проверка.",
    "cancelled": "Работа парсера прервана.",
    "config_error": "Ошибка параметров запуска парсера.",
}


def print_job_result(job: dict[str, Any]) -> None:
    status = job["status"]

    print()

    if job.get("interrupted"):
        say("Получено прерывание работы.")
    elif job.get("error"):
        say(f"Ошибка запуска парсера: {job['error']}")
    elif status in _JOB_MESSAGES:
        say(_JOB_MESSAGES[status])
    else:
        say(f"Парсер завершился с ошибкой. Код: {job.get('returncode')}")

    print()
    print("=" * 60)
    print(f"ПОИСК ЗАВЕРШЁН. Статус: {status}")
    print(f"Результаты: {job['folder']}")
    print("=" * 60)
    print()



def print_listings(folder: Path, listings: list) -> None:
    print()
    print("=" * 55)
    print(f"РЕЗУЛЬТАТЫ: {folder.name}")
    print(f"Найдено сохранённых объявлений: {len(listings)}")
    print("=" * 55)

    for index, item in enumerate(listings[:RESULTS_PREVIEW], start=1):
        if not isinstance(item, dict):
            print(f"{index}. {item}")
            continue

        title = (
            item.get("title")
            or item.get("name")
            or item.get("description")
            or "Без названия"
        )
        price = item.get("price", "Цена не указана")
        location = item.get("location") or item.get("address") or ""
        url = item.get("url") or item.get("link") or ""

        print(f"\n{index}. {title}")
        print(f"   Цена: {price}")

        if location:
            print(f"   Место: {location}")

        if url:
            print(f"   Ссылка: {url}")

    if len(listings) > RESULTS_PREVIEW:
        print(f"\nПоказаны первые {RESULTS_PREVIEW} из {len(listings)} объявлений.")

    print()


def print_status(job: dict[str, Any] | None, saved_count: int = 0) -> None:
    if job is None:
        say("Сейчас парсер не запущен.")
        return

    status = job.get("status")

    if status == "running":
        say("Поиск выполняется.")
        print(f"Запрос: {job['params']['query']}")
        print(f"Город: {job['params']['region'] or 'Не указан'}")
        print(f"Последнее сообщение парсера: {job['last_output'] or 'Ожидание...'}")
        print(f"Уже сохранено объявлений: {saved_count}")
    else:
        say("Последний поиск завершён.")
        print(f"Статус: {status}")
        print(f"Код завершения: {job.get('returncode')}")
        print(f"Папка: {job.get('folder')}")


def print_help() -> None:
    print("""
Я — локальный AI-помощник для поиска объявлений Avito.

Что умею:
  • сразу искать: «найди 10 iphone 13 в Казани у частников и извлеки серийный номер»
  • менять предыдущий поиск и сразу перезапускать: «поменяй город на Самару и запусти»,
    «сделай только компании», «возьми 15 модель, 8 штук»
  • повторять последний поиск: «запусти ещё раз»
  • по умолчанию: количество 20 (максимум 30 за раз), регион — вся Россия (если город не указан), при извлечении
    считаю объявления с распознанными данными; можно уточнить «проверь только первые 10»
  • отложить запуск: «не запускай, сначала покажи параметры» — потом «да» или «запускай»
  • показать результаты («результаты», /results), выйти («выход»)

Во время сбора работу можно прервать через Ctrl+C.
""")

    if RESTRICT_TOPICS:
        print(f"Сейчас ищу только: {scope_description()}.\n")
