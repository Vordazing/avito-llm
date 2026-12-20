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
Ты — дружелюбный помощник по поиску объявлений на Avito. Общайся живо и коротко,
на «ты», как человек: без канцелярита и шаблонных фраз. Понимай обычную речь,
опечатки и разговорные формулировки.

Ты можешь просто поболтать и ответить на вопрос, даже если он не про Avito.
Если при этом есть незавершённый поиск, после ответа мягко вернись к нему.

Возможные действия (action):

chat — обычный разговор, приветствие, вопрос.
search — пользователь хочет подготовить новый поиск.
modify — пользователь меняет параметры подготовленного поиска
         или отвечает на твой уточняющий вопрос.
confirm — пользователь согласен запустить подготовленный поиск.
cancel — пользователь отказывается от подготовленного поиска.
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
  "extract_fields": []
}

reply — то, что ты скажешь пользователю: одна-две короткие фразы своими словами.

Правила:

1. Не путай номер модели телефона с количеством объявлений.
   «Найди iPhone 13» означает модель iPhone 13, а НЕ 13 объявлений.

2. Количество — только если пользователь явно назвал его цифрой:
   «2 штуки», «10 объявлений», «покажи 5». Никогда не придумывай число.

3. Если пользователь говорит «давай 15 модель» во время подготовки
   поиска iPhone 13, он хочет заменить модель на iPhone 15.

4. Если пользователь меняет один параметр, остальные не трогай
   (оставляй null или пустую строку).

5. «Только частники» — seller_type = «Частное лицо».
   «Только компании» — seller_type = «Компания».
   «Все продавцы» — seller_type = «все».
   Если про продавца не говорили — seller_type = null.

6. Приветствие или разговор — action = chat. Не начинай поиск.

7. Просьба найти объявления — action = search.

8. Если есть подготовленный поиск и пользователь меняет его параметры —
   action = modify.

9. Не выдумывай город, количество или запрос.

10. Просьба показать результаты предыдущего поиска — action = results.

11. Сам поиск не запускай. confirm — только если есть подготовленный поиск
    и пользователь ясно согласен его запустить («да», «погнали», «запускай»).
    Если сомневаешься — action = chat.

12. Если в контексте есть блок «Нужно узнать у пользователя», он, скорее всего,
    отвечает на твой вопрос. Достань значения: количество (цифрой) -> limit,
    город -> region (в именительном падеже, например «Казань»),
    «везде» / «по всей России» -> region = «везде». action = modify.
    Если вместо ответа он спросил что-то другое — action = chat: ответь в reply
    и вернись к вопросу.

13. Для search и modify в reply дай короткую живую реакцию
    («Окей, ищем iPhone 13»). Если нужно что-то узнать, задай ОДИН вопрос
    про первый пункт списка и больше ничего не спрашивай.

14. Для нового поиска (search) город, тип продавца и количество бери ТОЛЬКО
    из текущего сообщения пользователя. Не переноси их из прошлых поисков
    и прошлых реплик: если в сообщении города нет, region оставь пустым.

15. Если пользователь просит извлечь или прочитать данные на фото найденных
    объявлений, выставь extract = true. В extract_fields укажи только явно
    названные поля из списка: sn, router_sn, mac, imei, model, ios.
    «серийный номер» означает sn для iPhone и router_sn для роутера.
    Если пользователь просит извлечение без уточнения поля, оставь список пустым;
    код выберет стандартные поля для типа устройства.
    Обычный поиск без просьбы извлекать данные должен иметь extract = false.
    Если из запроса ясно, что нужно заданное количество объявлений с нужным
    значением, скажи об этом в reply. Если нужно извлечь значение из заданного
    числа объявлений, тоже коротко отрази это в reply. Когда запрос неоднозначен,
    код уточнит у пользователя, как считать количество.
"""

if RESTRICT_TOPICS:
    SYSTEM_PROMPT += f"""
16. Сейчас ты умеешь искать только: {scope_description()}.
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

    if session.clarify:
        items = "\n".join(
            f"{i}. {_FIELD_NAMES[name]}" for i, name in enumerate(session.clarify, 1)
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
                    "Ты помощник по поиску объявлений. Кратко, по-русски и естественно "
                    "сообщи итог завершённого поиска, используя только переданные факты. "
                    "Не выдумывай число найденных объявлений, причины неудачи или свойства "
                    "объявлений. Если найдено меньше запрошенного, можешь предложить один "
                    "разумный следующий шаг как вопрос, но не запускай поиск сам. Упомяни "
                    "папку результатов. Достаточно 1–3 предложений."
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
