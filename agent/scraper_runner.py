"""Запуск внешнего парсера (scraper/search_avito.py) как подпроцесса."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from datetime import datetime
from typing import Any

from .config import DATA_DIR, PROJECT_ROOT, SCRAPER_SCRIPT

log = logging.getLogger(__name__)

# Коды завершения парсера -> статус задачи. Всё остальное — "error".
STATUS_BY_CODE = {
    0: "success",
    2: "config_error",
    3: "restricted",     # Avito ограничил доступ / нужна ручная проверка
    4: "cancelled",
}


def build_command(search: dict[str, Any]) -> list[str]:
    command = [
        sys.executable,
        "-u",
        str(SCRAPER_SCRIPT),
        search["query"],
        "--limit", str(search["limit"]),
        "--out", str(DATA_DIR),
        "--folder-name", search["folder_name"],
    ]

    if search.get("seller_type"):
        command.extend(["--type", search["seller_type"]])

    extract_fields = search.get("extract_fields") or []
    if extract_fields:
        command.extend(["--extract-fields", ",".join(extract_fields), "--extract-workers", "1"])
        if search.get("extract_count_mode") == "matches":
            command.extend(["--extract-target", str(search["limit"])])

    if search["region"]:
        command.extend(["--region", search["region"]])

    return command


def new_job(search: dict[str, Any]) -> dict[str, Any]:
    return {
        "params": search,
        "folder": str(DATA_DIR / search["folder_name"]),
        "status": "running",
        "started_at": datetime.now().isoformat(),
        "finished_at": None,
        "returncode": None,
        "last_output": "",
        "result_lines": [],
    }


def execute(job: dict[str, Any]) -> dict[str, Any]:
    """Запускает парсер и ждёт завершения. Обновляет и возвращает job.

    Вывод парсера сразу показывается в консоли и сохраняется для итоговой сводки.
    """
    process = None
    try:
        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "1"
        process = subprocess.Popen(
            build_command(job["params"]),
            cwd=str(PROJECT_ROOT),
            stdin=None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=environment,
        )

        if process.stdout is not None:
            for line in process.stdout:
                print(line, end="", flush=True)
                clean_line = line.rstrip()
                job["last_output"] = clean_line
                if (
                    clean_line.startswith("Агент: Объявление")
                    or clean_line.startswith("Проверено объявлений:")
                    or clean_line.startswith("Собрано:")
                    or re.match(r"^\[\d+/\d+\]", clean_line)
                ):
                    job["result_lines"].append(clean_line)

        job["returncode"] = process.wait()
        job["status"] = STATUS_BY_CODE.get(job["returncode"], "error")

    except KeyboardInterrupt:
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait()
        job["status"] = "cancelled"
        job["interrupted"] = True

    except Exception as exc:
        log.exception("Ошибка запуска парсера")
        job["status"] = "error"
        job["error"] = str(exc)

    finally:
        job["finished_at"] = datetime.now().isoformat()

    return job
