"""Диалог с пользователем.

Диалог ведёт модель (llm.py): она понимает свободную речь, задаёт вопросы
и отвечает по-человечески. Код здесь только следит за правилами:
    • количество объявлений обязательно и принимается только цифрой;
    • поиск запускается лишь после явного согласия пользователя;
    • значения от модели проверяются, прежде чем попасть в параметры поиска.

Порядок разбора (handle_message):
    1. выход и быстрые команды (/results, /status, /help) — без обращения к модели
    2. однозначные «да» / «отмена» при подготовленном поиске
    3. всё остальное разбирает модель, а код применяет её ответ к черновику поиска
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from . import ui
from .config import MAX_LIMIT, SCRAPER_SCRIPT
from .llm import ask_ai, summarize_job_result
from .results import get_latest_folder, read_listings
from .scope import is_in_scope, refusal_text
from .scraper_runner import execute, new_job
from .search import answer_missing, apply_changes, build_search
from .state import Session
from .text_utils import is_affirmative, is_negative
from .ui import say

log = logging.getLogger(__name__)


class ExitAgent(Exception):
    """Пользователь попросил завершить работу."""


_EXIT_WORDS = {"/bye", "/exit", "exit", "выход", "quit"}
_HELP_WORDS = {"помощь", "help", "/help", "что ты умеешь", "команды"}

# Быстрые фразы. Всё остальное («покажи результаты», «как дела с поиском»)
# разбирает модель.
_RESULTS_RE = re.compile(r"\b(результат|объявлени|что найдено|покажи найденное)\b")
_STATUS_RE = re.compile(r"\b(статус|как идёт|как идет|сколько собрано|прогресс)\b")

# Стандартные вопросы — запасной вариант, если модель сама не задала нужный.
_QUESTIONS = {
    "limit": "Сколько объявлений собрать?",
    "region": "В каком городе искать?",
    "device_type": "В какой категории искать объявления: роутеры или iPhone?",
}
_QUESTION_HINTS = {
    "limit": re.compile(r"сколько|колич|штук|объявлен", re.IGNORECASE),
    "region": re.compile(r"город|регион|где|област", re.IGNORECASE),
    "device_type": re.compile(r"категори|роутер|iphone|айфон", re.IGNORECASE),
    "extract_count_mode": re.compile(r"объявлен|распознан|данн|мак|серийн|imei|всех|искать|пока|до|перв|втор", re.IGNORECASE),
}


def _say(session: Session, text: str) -> None:
    say(text)
    session.remember("assistant", text)


# ---------------------------------------------------------------------------
# Результаты, статус, запуск
# ---------------------------------------------------------------------------

def show_results(session: Session) -> None:
    folder = get_latest_folder(session)

    if folder is None:
        say("Пока нет сохранённых результатов.")
        return

    listings = read_listings(folder)

    if not listings:
        say(f"В папке {folder.name} пока нет объявлений.")
        return

    ui.print_listings(folder, listings)


def show_status(session: Session) -> None:
    job = session.active_job
    saved = 0

    if job and job.get("status") == "running":
        saved = len(read_listings(Path(job["folder"])))

    ui.print_status(job, saved)


def start_scraper(session: Session) -> None:
    if session.pending_search is None:
        say("Нет подготовленного поиска.")
        return

    if session.clarify:
        _ask_missing(session, "Сначала уточню детали.")
        return

    if session.is_running:
        say("Парсер уже работает.")
        return

    if not SCRAPER_SCRIPT.exists():
        say(f"Не найден файл парсера: {SCRAPER_SCRIPT}")
        return

    search = dict(session.pending_search)
    job = new_job(search)

    log.info("Запуск парсера: %s", search)

    session.pending_search = None
    session.active_job = job

    execute(job)  # блокирует, пока парсер не завершится

    session.history.append({
        "query": search["query"],
        "params": search,
        "folder": job["folder"],
        "status": job["status"],
        "returncode": job["returncode"],
        "finished_at": job["finished_at"],
    })
    session.save()

    log.info("Парсер завершён: status=%s returncode=%s", job["status"], job["returncode"])
    if job["status"] == "success":
        try:
            _say(session, summarize_job_result(search, job))
        except Exception as exc:
            log.exception("Не удалось сформулировать итог поиска через модель")
            ui.print_job_result(job)
    else:
        ui.print_job_result(job)

# ---------------------------------------------------------------------------
# Черновик поиска и уточняющие вопросы
# ---------------------------------------------------------------------------

def _cancel_pending(session: Session) -> None:
    session.pending_search = None
    session.clarify = []
    session.dialog.clear()
    _say(session, "Подготовленный поиск отменён.")


def _question(session: Session, field: str) -> str:
    if field == "extract_count_mode":
        count = (session.pending_search or {}).get("limit", "нужного числа")
        return (
            f"Проверить фото у первых {count} найденных объявлений или искать дальше, "
            "пока не найдётся столько объявлений с распознанными данными?"
        )

    if field == "region":
        return "В каком городе искать?"

    return _QUESTIONS[field]


def _without_questions(reply: str) -> str:
    """Убирает из реплики вопросы: когда всё уточнено, они уже неактуальны."""
    sentences = re.split(r"(?<=[.!?])\s+", reply.strip())

    return " ".join(s for s in sentences if "?" not in s).strip()


def _ask_missing(session: Session, lead: str = "") -> None:
    """Говорит lead (реплика модели) и, если в ней нет вопроса о нужном, задаёт его."""
    field = session.clarify[0]
    lead = lead.strip()
    question = _question(session, field)

    if field in {"region", "device_type", "extract_count_mode"}:
        text = question
    elif lead and "?" in lead and _QUESTION_HINTS[field].search(lead):
        text = lead
    elif lead:
        text = f"{lead} {question}"
    else:
        text = question

    _say(session, text)


def _start_draft(session: Session, message: str, result: dict, reply: str) -> None:
    old_region = (session.pending_search or {}).get("region") or ""
    context = " ".join(m["content"] for m in session.dialog) + " " + str(old_region)

    built = build_search(message, result, context)

    if built is None:
        _say(session, reply or "Не удалось определить, что именно нужно искать. Что ищем?")
        return

    search, missing = built

    if not is_in_scope(search["query"]) and "device_type" not in missing:
        _say(session, refusal_text())
        return

    session.pending_search = search
    session.clarify = missing
    log.info("Подготовлен поиск: %s, нужно уточнить: %s", search, missing)

    if missing:
        _ask_missing(session, reply)
    else:
        reply = _without_questions(reply)

        if reply:
            _say(session, reply)

        ui.print_search_summary(search)


def _update_draft(session: Session, message: str, result: dict, action: str, reply: str) -> None:
    before = dict(session.pending_search)
    asked = list(session.clarify)

    # В разговоре («а ты кто?») параметры поиска не меняем.
    updated = dict(before) if action == "chat" else apply_changes(before, message, result)

    if (
        updated["query"] != before["query"]
        and not is_in_scope(updated["query"])
        and "device_type" not in asked
    ):
        _say(session, refusal_text())
        return

    last_region = (session.last_search or {}).get("region")
    left = answer_missing(updated, asked, message, result, action, last_region)

    if not left and not is_in_scope(updated["query"]):
        _say(session, refusal_text())
        return

    changed = updated != before or len(left) != len(asked)

    session.pending_search = updated
    session.clarify = left

    if changed:
        log.info("Параметры изменены: %s, осталось уточнить: %s", updated, left)

    if left:
        if "limit" in left and "limit" in asked and not reply and not changed:
            reply = f"Нужно число от 1 до {MAX_LIMIT}."

        _ask_missing(session, reply)

    elif changed or action != "chat":
        _say(session, _without_questions(reply) or "Обновил параметры поиска.")
        ui.print_search_summary(updated)

    else:
        _say(session, reply or "Я готовлю поиск. Если всё верно — напиши «да».")


def _confirm(session: Session) -> None:
    if session.clarify:
        _ask_missing(session, "Сначала уточню детали.")
    else:
        start_scraper(session)


# ---------------------------------------------------------------------------
# Главный обработчик
# ---------------------------------------------------------------------------

def handle_message(session: Session, message: str) -> None:
    message = message.strip()

    if not message:
        return

    lower = message.lower()

    if lower in _EXIT_WORDS:
        if session.pending_search:
            _cancel_pending(session)

        say("Завершаю работу. До встречи!")
        raise ExitAgent

    # Быстрые команды можно выполнять в любой момент, в том числе во время поиска.
    if lower == "/results" or _RESULTS_RE.search(lower):
        show_results(session)
        return

    if lower == "/status" or _STATUS_RE.search(lower):
        show_status(session)
        return

    if lower in _HELP_WORDS:
        ui.print_help()
        return

    has_draft = session.pending_search is not None

    # Однозначные «да» / «отмена» не требуют модели.
    if has_draft and is_negative(message):
        session.remember("user", message)
        _cancel_pending(session)
        return

    if has_draft and is_affirmative(message):
        session.remember("user", message)
        _confirm(session)
        return

    # Всё остальное понимает модель.
    result = ask_ai(message, session)
    session.remember("user", message)

    action = str(result.get("action") or "chat").lower()
    reply = str(result.get("reply") or "").strip()

    if action in ("results", "status"):
        show_results(session) if action == "results" else show_status(session)

    elif action == "help":
        ui.print_help()

    elif action == "exit":
        if has_draft:
            _cancel_pending(session)
        else:
            _say(session, "Для завершения напиши «выход».")

    elif action == "cancel" and has_draft:
        _cancel_pending(session)

    elif action == "confirm" and has_draft:
        _confirm(session)

    elif session.is_running and action in ("search", "modify"):
        _say(session, "Текущий поиск ещё выполняется. Новый можно будет подготовить после его завершения.")

    elif action == "search" and (not has_draft or result.get("query")):
        # Новый поиск; если уже был черновик — он заменяется.
        _start_draft(session, message, result, reply)

    elif has_draft:
        _update_draft(session, message, result, action, reply)

    else:
        _say(session, reply or "Я слушаю.")
