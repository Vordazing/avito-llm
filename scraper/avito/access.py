"""Проверки и ограничения Авито. Капчу проходит человек."""
from __future__ import annotations

import threading
import time


HUMAN_LOCK = threading.Lock()
CHECK_PENDING = threading.Event()
_local = threading.local()


def checks_in_this_thread() -> int:
    return getattr(_local, "checks", 0)

CHALLENGE_MARKERS = (
    "captcha", "подозрительная активность", "пройти проверку",
    "доступ ограничен", "доступ временно ограничен",
    "подтвердите, что вы не робот",
)


class AccessRestricted(RuntimeError):
    """Avito denied access or displayed an access challenge."""


def challenge_text(page) -> str | None:
    try:
        title = (page.title() or "").lower()
        body = page.locator("body").inner_text(timeout=2000).lower()[:5000]
    except Exception:
        title, body = "", ""
    if any(marker in title or marker in body for marker in CHALLENGE_MARKERS):
        return "Avito showed a check"
    if "проблем с ip" in body or "страница не загрузилась" in body:
        try:
            if page.get_by_role("button", name="Пройти проверку").is_visible():
                return "Avito showed a check"
        except Exception:
            return "Avito showed a check"
    try:
        frames = page.locator("iframe").evaluate_all(
            "els => els.map(frame => ((frame.src || '') + ' ' + (frame.title || '')).toLowerCase())"
        )
    except Exception:
        frames = []
    blob = " ".join(frames)
    if any(token in blob for token in ("captcha", "hcaptcha", "recaptcha", "geetest")):
        return "Avito showed a check"
    return None


def wait_until_user_passes(page) -> None:
    """Keep the browser open until the person passes the visible check."""
    try:
        page.bring_to_front()
    except Exception:
        pass
    for attempt in range(1, 6):
        name = threading.current_thread().name
        where = f" ({name})" if name.startswith("Окно") else ""
        print(f"Авито показал проверку{where}. Пройдите её в окне браузера "
              "и нажмите Enter (стоп: q).")
        try:
            answer = input().strip().lower()
        except EOFError as exc:
            raise AccessRestricted("Нет ввода с клавиатуры, проверку пройти нельзя.") from exc
        if answer in {"stop", "стоп", "q"}:
            raise AccessRestricted("Остановлено вручную на проверке.")
        deadline = time.monotonic() + 20
        while challenge_text(page) and time.monotonic() < deadline:
            page.wait_for_timeout(500)
        if not challenge_text(page):
            print("Проверка больше не видна, продолжаю.")
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:
                pass
            return
        print(f"Проверка всё ещё на экране ({attempt}/5).")
    raise AccessRestricted("Проверка всё ещё на экране. Сбор остановлен.")


def ensure_access(page, response=None, *, headless: bool) -> None:
    """Pause for a manual check. Stop when Avito returns 403/429 without one."""
    status = response.status if response is not None else None
    if challenge_text(page):
        if headless:
            raise AccessRestricted(
                "Авито показал проверку."
            )
        _local.checks = checks_in_this_thread() + 1
        with HUMAN_LOCK:
            CHECK_PENDING.set()
            try:
                wait_until_user_passes(page)
            finally:
                CHECK_PENDING.clear()
        return
    if status in (403, 429):
        raise AccessRestricted(
            f"HTTP {status}: {page.url}. "
            "Подожди и запусти сбор позже."
        )
