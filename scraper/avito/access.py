"""Проверки и ограничения Авито. Капчу проходит человек."""
from __future__ import annotations




CHALLENGE_MARKERS = (
    "captcha", "подозрительная активность", "проблема с ip",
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
        print("Авито показал проверку. Пройдите её в окне браузера "
              "и нажмите Enter (стоп: q).")
        try:
            answer = input().strip().lower()
        except EOFError as exc:
            raise AccessRestricted("Нет ввода с клавиатуры, проверку пройти нельзя.") from exc
        if answer in {"stop", "стоп", "q"}:
            raise AccessRestricted("Остановлено вручную на проверке.")
        page.wait_for_timeout(1000)
        if not challenge_text(page):
            print("Проверка больше не видна, продолжаю.")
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
        wait_until_user_passes(page)
        return
    if status in (403, 429):
        raise AccessRestricted(
            f"HTTP {status}: {page.url}. "
            "Подожди и запусти сбор позже."
        )
