"""Состояние диалога и история запусков.

Раньше это были глобальные переменные (pending_search, active_job, history).
Теперь всё собрано в одном объекте Session, который передаётся в обработчики.
Для Telegram это значит: один Session на каждого пользователя.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .config import DIALOG_KEEP, HISTORY_KEEP, STATE_FILE

log = logging.getLogger(__name__)


@dataclass
class Session:
    # Подготовленный, но ещё не запущенный поиск (ждёт подтверждения).
    pending_search: dict[str, Any] | None = None
    # Параметры, о которых агент ещё должен спросить («limit», «region»).
    clarify: list[str] = field(default_factory=list)
    # Последние реплики диалога: модель видит их и понимает контекст («а в Питере?»).
    dialog: list[dict[str, str]] = field(default_factory=list)
    # Текущий или последний запуск парсера.
    active_job: dict[str, Any] | None = None
    # История запусков (сохраняется в state.json).
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_running(self) -> bool:
        return bool(self.active_job and self.active_job.get("status") == "running")

    @property
    def last_search(self) -> dict[str, Any] | None:
        """Параметры последнего запущенного поиска (хранятся в истории)."""
        for entry in reversed(self.history):
            if entry.get("params"):
                return entry["params"]

        return None

    def remember(self, role: str, text: str) -> None:
        """role: «user» или «assistant»."""
        self.dialog.append({"role": role, "content": text})
        del self.dialog[:-DIALOG_KEEP]

    def load(self) -> None:
        if not STATE_FILE.exists():
            return

        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            self.history = data.get("history", [])
        except Exception:
            log.warning("Не удалось прочитать %s, история сброшена", STATE_FILE)
            self.history = []

    def save(self) -> None:
        try:
            data = {
                "updated_at": datetime.now().isoformat(),
                "history": self.history[-HISTORY_KEEP:],
            }

            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            log.error("Не удалось сохранить историю: %s", exc)
