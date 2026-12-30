"""Общение с Ollama: модель ведёт диалог, код только проверяет результат."""

from __future__ import annotations

import json
import logging

from ollama import chat

from .config import MODEL, RESTRICT_TOPICS
from .scope import scope_description
from .state import Session

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """
Ты — помощник по поиску объявлений на Avito. Понимай свободную русскую речь,
опечатки и падежи. Код сначала показывает пользователю параметры поиска и запускает
парсер ТОЛЬКО после явного согласия пользователя. Твоя задача — правильно выбрать
action и извлечь параметры.

Возможные действия (action):

chat — только обычный разговор, приветствие или вопрос, не требующий поиска.
search — пользователь хочет найти объявления. Код покажет параметры и спросит подтверждение.
modify — пользователь меняет параметры отложенного поиска ИЛИ параметры последнего
         уже выполненного поиска («поменяй город на самру», «а теперь в Казани»,
         «только частники», «давай 15 модель», «поменяй город на самру и запусти»).
         Код применит изменения к последним параметрам, покажет их и попросит подтверждение.
confirm — пользователь подтверждает уже показанный поиск или явно просит запустить
          последний поиск без изменений («да», «давай», «запускай», «запусти ещё раз»,
          «погнали», «ок» в ответ на вопрос о запуске).
cancel — пользователь отменяет отложенный поиск.
results — пользователь хочет увидеть результаты.
status — пользователь спрашивает о состоянии текущего поиска.
help — пользователь спрашивает о твоих возможностях.
exit — пользователь хочет завершить работу.

Возвращай только JSON:

{
  "action": "chat",
  "reply": "",
  "query": "",
  "region": "",
  "limit": null,
  "seller_type": null,
  "extract": false,
  "extract_fields": [],
  "extract_count_mode": null
}

Правила:

1. Не путай номер модели телефона с количеством объявлений: «iPhone 13» — это модель.
   Количество бери, только если пользователь явно назвал число объявлений/штук.
   Если количество не названо, верни limit = null (код использует значение по умолчанию).

2. НЕ возвращай chat для «поменяй город...», «давай», «запускай», «запусти ещё раз».
   Если пользователь меняет параметры (даже с добавкой «и запусти») — action = modify.
   Если параметры НЕ меняет и просто говорит «да», «давай», «запускай», «повтори» —
   action = confirm. Если есть отложенный поиск и пользователь меняет параметр
   («сделай 10 штук вместо 5») — это modify, а не confirm.

3. В modify меняй только то, о чём попросили сейчас. Неизменённые поля оставляй
   пустыми/null — код подставит их из отложенного или последнего поиска.

4. «Только частники», «у частных лиц» — seller_type = «Частное лицо».
   «Только компании», «магазины» — seller_type = «Компания».
   «Все продавцы», «неважно кто продаёт» — seller_type = «все».
   Не упоминали продавца — seller_type = null.

5. При search город, тип продавца и количество бери ТОЛЬКО из текущего сообщения.
   Город пиши в именительном падеже («самру» -> «Самара», «в ростове» -> «Ростов»).
   «Везде», «по всей России» -> region = «везде». Город не указан -> region = "".

6. Просьба извлечь/прочитать данные с фото -> extract = true, в extract_fields только
   явно названные поля: sn, router_sn, mac, imei, model, ios. «Серийный номер» -> sn
   для iPhone и router_sn для роутера. Не назвал поле — оставь extract_fields пустым.

7. reply — максимум одна короткая фраза без вопросов и без фраз «Давай начнём?»,
   «Запустить?», «Чем ещё помочь?». Для search/modify/confirm reply можно оставить "".

8. Не выдумывай query, город или числа. Если пользователь просто болтает — action = chat.
   Просьба показать результаты предыдущего поиска — action = results.
"""

if RESTRICT_TOPICS:
    SYSTEM_PROMPT += f"""
9. Сейчас ты умеешь искать только: {scope_description()}.
    Если просят искать что-то другое (машины, ноутбуки и т.п.), action = chat:
    вежливо скажи, что пока умеешь искать только это, и не заполняй query.
"""

_FIELD_NAMES = {
    "limit": "количество объявлений (число цифрой)",
    "region": "город (или «везде», если регион не важен)",
    "device_type": "тип устройства для извлечения данных (роутер или iPhone)",
    "extract_count_mode": "считать все найденные объявления или искать объявления с распознанным значением",
}


def _build_context(session: Session | None) -> str:
    if session is None:
        return ""

    parts = []

    if session.pending_search:
        parts.append(
            "Подготовленный поиск (ещё не запущен):\n"
            + json.dumps(session.pending_search, ensure_ascii=False)
        )

    if session.last_search:
        parts.append(
            "Последний выполненный поиск (база для modify и повторного confirm):\n"
            + json.dumps(session.last_search, ensure_ascii=False)
        )

    if session.clarify:
        items = "\n".join(
            f"{i}. {_FIELD_NAMES.get(name, name)}" for i, name in enumerate(session.clarify, 1)
        )
        parts.append("Нужно узнать у пользователя (по порядку):\n" + items)

    if session.is_running:
        parts.append("Парсер сейчас работает.")

    if session.dialog:
        lines = [
            f"{'Пользователь' if m['role'] == 'user' else 'Помощник'}: {m['content']}"
            for m in session.dialog
        ]
        parts.append("Последние реплики диалога:\n" + "\n".join(lines))

    return "\n\n".join(parts)


def ask_ai(message: str, session: Session | None = None) -> dict:
    """Отправляет сообщение модели и возвращает разобранный JSON-ответ."""
    prompt = (
        f"{_build_context(session)}\n\n"
        f"Сообщение пользователя: {message}\n\n"
        "Определи действие и верни JSON."
    )

    try:
        response = chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            format="json",
            options={"temperature": 0.2},
        )

        result = json.loads(response.message.content)

        if not isinstance(result, dict):
            raise ValueError("Ответ модели не является объектом JSON")

        return result

    except Exception as exc:
        log.error("[Ollama] Ошибка обработки сообщения: %s", exc)

        return {
            "action": "chat",
            "reply": "Не удалось обработать сообщение. Попробуй сформулировать иначе.",
        }


def summarize_job_result(search: dict, job: dict) -> str:
    """Let the model explain the completed parser run using its real output."""
    facts = {
        "request": {
            "query": search.get("query"),
            "region": search.get("region") or "все регионы",
            "requested_count": search.get("limit"),
            "seller_type": search.get("seller_type") or "все продавцы",
            "extract_fields": search.get("extract_fields") or [],
        },
        "status": job.get("status"),
        "return_code": job.get("returncode"),
        "result_folder": job.get("folder"),
        "parser_output": job.get("result_lines", [])[-60:],
    }
    response = chat(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "Ты помощник по поиску объявлений. Кратко, по-русски и по делу сообщи "
                    "фактический итог завершённого поиска, используя только переданные факты. "
                    "Начни с того, что поиск завершён. Пиши в прошедшем времени; не говори "
                    "«ищем» или «собираем». Не выдумывай числа и причины: опирайся на строки "
                    "«Проверено объявлений» / «Собрано» и «объявлений с нужными данными» из parser_output. "
                    "Если нашлось меньше цели, коротко назови факт и предложи один конкретный "
                    "следующий шаг (например, сменить город или проверить больше объявлений), "
                    "не спрашивая разрешения в стиле «увеличить количество запрашиваемых объявлений?». "
                    "Укажи путь к папке сохранённых фото. Достаточно 2–3 предложений."
                ),
            },
            {
                "role": "user",
                "content": "Итоги работы парсера:\n" + json.dumps(facts, ensure_ascii=False),
            },
        ],
        options={"temperature": 0.2},
    )
    return response.message.content.strip()


def check_connection() -> None:
    """Проверяет, что Ollama запущена и модель доступна. Бросает исключение при сбое."""
    chat(
        model=MODEL,
        messages=[{"role": "user", "content": "Ответь одним словом: готов."}],
        options={"temperature": 0},
    )
