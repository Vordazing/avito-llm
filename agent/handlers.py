"""Диалог с пользователем.

Модель разбирает свободную речь, а код превращает её решение в действие:
    • понятный новый поиск сразу запускается (без обязательного «да»);
    • «поменяй город/модель/количество» после поиска берёт последние параметры,
      применяет изменения и сразу запускает парсер;
    • уточняющий вопрос задаётся только тогда, без которого запуск невозможен
      (например, совсем непонятен поисковый запрос или тип устройства для OCR);
    • отложить запуск можно явной просьбой «не запускай, сначала покажи параметры».
"""

from __future__ import annotations

import copy
import logging
import re

from . import ui
from .config import AUTO_RUN, MAX_LIMIT, SCRAPER_SCRIPT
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

_RESULTS_RE = re.compile(r"\b(результат|объявлени|что найдено|покажи найденное)\b")
_STATUS_RE = re.compile(r"\b(статус|как идёт|как идет|сколько собрано|прогресс)\b")
_HOLD_RUN_RE = re.compile(
    r"не\s+(?:запускай|запускать|запустить)|только\s+подготов\w*|"
    r"сначала\s+покажи|покажи\s+параметры|подожди\s+с\s+запуском",
    re.IGNORECASE,
)
_RUN_NOW_RE = re.compile(
    r"\b(запусти|запускай|запускаем|начинай|погнали|поехали)\b",
    re.IGNORECASE,
)
_RERUN_RE = re.compile(
    r"запусти|запускай|повтори\w*|ещ[её]\s*раз|поищи\s+ещ[её]|погнали|поехали",
    re.IGNORECASE,
)
_MODIFY_CUES_RE = re.compile(
    r"(?:поменяй|смени|измени|поставь|сделай)\b.*(?:город|модел|продавц|частн|компан|в\s+[а-яё]{3,})|"
    r"\b(?:только\s+(?:частники|частных|компании)|все\s+продавцы|\d+\s*штук)\b",
    re.IGNORECASE,
)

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
        folder = get_latest_folder(session)
        saved = len(read_listings(folder)) if folder else 0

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

    search = copy.deepcopy(session.pending_search)
    job = new_job(search)

    log.info("Запуск парсера: %s", search)

    session.pending_search = None
    session.hold_search = False
    session.clarify = []
    session.active_job = job

    execute(job)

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


def _cancel_pending(session: Session) -> None:
    session.pending_search = None
    session.hold_search = False
    session.clarify = []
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


def _launch_or_hold(session: Session, search: dict, missing: list[str], hold: bool) -> None:
    """Запускает готовый поиск либо оставляет черновик на паузе / для уточнения."""
    session.pending_search = search
    session.clarify = list(missing)
    session.hold_search = bool(hold and not missing)

    if missing:
        _ask_missing(session, "Чтобы запустить, уточню одну деталь.")
        return

    if hold:
        _say(session, "Параметры подготовлены, запуск пока не начинаю. Скажи «да» или «запускай», когда будешь готов.")
        ui.print_search_summary(search, auto_run=False)
        return

    ui.print_search_summary(search, auto_run=True)
    start_scraper(session)


def _start_draft(
    session: Session,
    message: str,
    result: dict,
    reply: str,
    hold: bool = False,
) -> None:
    old_region = (session.pending_search or {}).get("region") or ""
    context = " ".join(m["content"] for m in session.dialog[-6:]) + " " + str(old_region)

    built = build_search(message, result, context)

    if built is None:
        # «Повтори ещё раз» / «запусти снова» после завершённого поиска.
        if session.last_search and _RERUN_RE.search(message):
            _rerun_from_last(session, message, result, hold=hold)
            return
        _say(session, _without_questions(reply) or "Что именно искать? Напиши модель устройства или товар.")
        return

    search, missing = built

    if not is_in_scope(search["query"]) and "device_type" not in missing:
        _say(session, refusal_text())
        return

    log.info("Подготовлен поиск: %s, нужно уточнить: %s", search, missing)
    _launch_or_hold(session, search, missing, hold)


def _rerun_from_last(
    session: Session,
    message: str,
    result: dict,
    hold: bool = False,
) -> None:
    """Изменяет параметры последнего запущенного поиска и сразу запускает его."""
    if not session.last_search:
        _start_draft(session, message, result, "", hold=hold)
        return

    updated = apply_changes(copy.deepcopy(session.last_search), message, result)

    if not is_in_scope(updated["query"]):
        _say(session, refusal_text())
        return

    missing: list[str] = []
    if updated.get("extract_fields") and not updated.get("device_type"):
        device = _device_type_from_text_loose(updated["query"] + " " + message)
        if device:
            updated["device_type"] = device
        else:
            missing.append("device_type")

    log.info("Повторный поиск с изменениями: %s, нужно уточнить: %s", updated, missing)
    _launch_or_hold(session, updated, missing, hold)


def _device_type_from_text_loose(text: str) -> str | None:
    if re.search(r"роутер|маршрутизатор|router", text, re.I):
        return "router"
    if re.search(r"iphone|айфон|ифон", text, re.I):
        return "iphone"
    return None


def _update_draft(
    session: Session,
    message: str,
    result: dict,
    action: str,
    reply: str,
    hold: bool = False,
) -> None:
    before = copy.deepcopy(session.pending_search)
    asked = list(session.clarify)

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

    if updated.get("extract_fields") and not updated.get("extract_count_mode"):
        updated["extract_count_mode"] = "matches"
        left = [item for item in left if item != "extract_count_mode"]

    changed = updated != before or len(left) != len(asked)
    if changed:
        log.info("Параметры изменены: %s, осталось уточнить: %s", updated, left)

    auto_launch = AUTO_RUN and (not session.hold_search or bool(_RUN_NOW_RE.search(message))) and not hold
    if not left and (auto_launch or changed or action != "chat"):
        _launch_or_hold(session, updated, left, hold=not auto_launch)
    elif left:
        if "limit" in left and "limit" in asked and not reply and not changed:
            reply = f"Нужно число от 1 до {MAX_LIMIT}."
        session.pending_search = updated
        session.clarify = left
        _ask_missing(session, reply)
    else:
        session.pending_search = updated
        _say(session, _without_questions(reply) or "Параметры сохранены. Скажи «запускай», чтобы начать.")


def _confirm(session: Session) -> None:
    if session.clarify:
        _ask_missing(session, "Сначала уточню детали.")
    else:
        start_scraper(session)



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

    if lower == "/results" or _RESULTS_RE.search(lower):
        show_results(session)
        return

    if lower == "/status" or _STATUS_RE.search(lower):
        show_status(session)
        return

    if lower in ("отмена", "отмени") and session.pending_search is None:
        _say(session, "Нет отложенного поиска — отменять нечего. Парсер сейчас не запущен.")
        return

    if lower in _HELP_WORDS:
        ui.print_help()
        return

    has_draft = session.pending_search is not None

    if has_draft and is_negative(message):
        session.remember("user", message)
        _cancel_pending(session)
        return

    if has_draft and is_affirmative(message):
        session.remember("user", message)
        _confirm(session)
        return

    result = ask_ai(message, session)
    session.remember("user", message)

    action = str(result.get("action") or "chat").lower()
    reply = str(result.get("reply") or "").strip()
    hold = bool(_HOLD_RUN_RE.search(message))

    # Страховка от qwen, если она ответила chat на явную команду изменения/запуска.
    if action == "chat" and not has_draft and session.last_search:
        if _MODIFY_CUES_RE.search(message):
            action = "modify"
        elif _RUN_NOW_RE.search(message) or _RERUN_RE.search(message):
            action = "confirm"

    if action in ("results", "status"):
        show_results(session) if action == "results" else show_status(session)

    elif action == "help":
        ui.print_help()

    elif action == "exit":
        if has_draft:
            _cancel_pending(session)
        else:
            say("Завершаю работу. До встречи!")
            raise ExitAgent

    elif action == "cancel":
        if has_draft:
            _cancel_pending(session)
        else:
            _say(session, "Сейчас нет отложенного поиска, который можно отменить.")

    elif action == "confirm" and has_draft:
        _confirm(session)

    elif session.is_running and action in ("search", "modify", "confirm"):
        _say(session, "Текущий поиск ещё выполняется. Новый запуск будет доступен после его завершения.")

    elif action == "search":
        if not has_draft and not result.get("query") and session.last_search and _RERUN_RE.search(message):
            _rerun_from_last(session, message, result, hold=hold)
        elif has_draft and session.clarify and not result.get("query"):
            _update_draft(session, message, result, "modify", reply, hold=hold)
        else:
            _start_draft(session, message, result, reply, hold=hold)

    elif action == "modify":
        if has_draft:
            _update_draft(session, message, result, action, reply, hold=hold)
        elif session.last_search:
            _rerun_from_last(session, message, result, hold=hold)
        else:
            _start_draft(session, message, result, reply, hold=hold)

    elif action == "confirm" and not has_draft:
        if session.last_search:
            _rerun_from_last(session, message, result, hold=False)
        else:
            _say(session, "Что нужно найти? Напиши запрос — я сразу запущу поиск.")

    elif has_draft:
        # Модель иногда помечает ответ на уточняющий вопрос как chat — применяем его к черновику.
        _update_draft(session, message, result, "modify", reply, hold=hold)

    elif session.last_search and _RUN_NOW_RE.search(message):
        _rerun_from_last(session, message, result, hold=False)

    else:
        _say(session, reply or "Я слушаю. Напиши, что найти на Avito.")
