"""Основной цикл: страницы выдачи и объявления."""

from __future__ import annotations

import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from extract.fields import FIELDS
from extract.listing_scan import init_ocr_worker, scan_listing_task
from extract.pipeline import DEFAULT_ENGINES

from .access import AccessRestricted, ensure_access
from .download import download_images
from .listing import read_listing_details
from .search import collect_listings, reveal_search_cards
from .storage import (
    is_done,
    load_known,
    read_json,
    safe_name,
    save_json,
    write_listing,
)
from .urls import (
    build_search_url,
    in_region,
    validate_search_page,
    with_page,
)

MAX_PAGES = 30
MAX_EMPTY_PAGES = 8
PAUSE_BETWEEN_LISTINGS = 2

VIEWPORT = {
    "width": 1366,
    "height": 900,
}


@dataclass
class Options:
    query: str
    region: str | None
    seller_type: str | None
    limit: int
    out: str
    profile: str
    headless: bool
    folder_name: str | None = None
    extract_fields: tuple[str, ...] = ()
    extract_target: int | None = None
    extract_workers: int = 1


class Collector:
    """Хранит состояние одного запуска."""

    def __init__(self, options: Options):
        self.options = options
        self.limit = options.limit

        # Если имя папки передал агент, используем его.
        # Иначе сохраняем старое поведение — имя из поискового запроса.
        folder = options.folder_name or options.query
        folder = safe_name(folder, "search")

        self.root = Path(options.out) / folder
        self.root.mkdir(parents=True, exist_ok=True)

        self.known = load_known(self.root)

        self.checked = read_json(
            self.root / "checked.json",
            {},
        )

        self.results: list[dict[str, Any]] = []

        self.extract_fields = options.extract_fields
        self.extract_target = options.extract_target
        self.ocr_pool = (ProcessPoolExecutor(max_workers=options.extract_workers,
                                             initializer=init_ocr_worker)
                         if self.extract_fields else None)
        self.ocr_pending: dict[Future, str] = {}
        self.ocr_results: dict[str, dict] = {}
        self.ocr_matches: set[str] = set()
        self.ocr_extra_matches: set[str] = set()
        self.ocr_seen: set[str] = set()
        self.ocr_reported: set[str] = set()

        self.already = 0
        self.skipped = 0

    @property
    def full(self) -> bool:
        if self.extract_target is not None:
            return len(self.ocr_matches) >= self.extract_target
        return len(self.results) >= self.limit

    def submit_ocr(self, listing_dir: Path) -> None:
        if self.ocr_pool is None or listing_dir.name in self.ocr_seen:
            return
        if not listing_dir.is_dir():
            return
        if not any(path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                   for path in listing_dir.iterdir()):
            return
        future = self.ocr_pool.submit(
            scan_listing_task,
            (str(listing_dir), list(self.extract_fields), DEFAULT_ENGINES),
        )
        self.ocr_pending[future] = listing_dir.name
        self.ocr_seen.add(listing_dir.name)

    def poll_ocr(self, wait_one: bool = False) -> None:
        if not self.ocr_pending:
            return
        if wait_one:
            completed, _ = wait(self.ocr_pending, return_when=FIRST_COMPLETED)
        else:
            completed = {future for future in self.ocr_pending if future.done()}

        for future in completed:
            listing_id = self.ocr_pending.pop(future)
            try:
                _, found, _ = future.result()
            except Exception:
                log.exception("Ошибка OCR объявления %s", listing_id)
                print(f"Агент: Объявление {listing_id} = не удалось обработать фото", flush=True)
                self.ocr_reported.add(listing_id)
                continue

            self.ocr_results[listing_id] = found
            matched = all(
                key in found and found[key].confidence >= 0.5
                for key in self.extract_fields
            )
            extra_match = False
            if matched:
                if self.extract_target is None or len(self.ocr_matches) < self.extract_target:
                    self.ocr_matches.add(listing_id)
                else:
                    self.ocr_extra_matches.add(listing_id)
                    extra_match = True

            parts = []
            for key in self.extract_fields:
                result = found.get(key)
                title = FIELDS[key].title.replace(" (iphone)", "").replace(" (роутер)", "")
                if result is None:
                    parts.append(f"{title}: не найден")
                    continue
                uncertain = " (неуверенно)" if result.confidence < 0.5 else ""
                parts.append(f"{title}: {result.value}{uncertain}")
            summary = "; ".join(parts)
            progress = ""
            if self.extract_target is not None:
                if extra_match:
                    progress = " · дополнительно найдено"
                else:
                    found_count = min(len(self.ocr_matches), self.extract_target)
                    progress = (
                        f" · объявлений с нужными данными: "
                        f"{found_count} из {self.extract_target}"
                    )
            print(f"Агент: Объявление {listing_id} = {summary}{progress}", flush=True)
            self.ocr_reported.add(listing_id)

    def finish_ocr(self) -> None:
        while self.ocr_pending:
            self.poll_ocr(wait_one=True)
        if self.ocr_pool is not None:
            self.ocr_pool.shutdown(wait=True)

    def save_listings(self) -> None:
        save_json(
            self.root / "listings.json",
            list(self.known.values()),
        )

    def need_to_open(self, item_id: str) -> bool:
        wanted = self.options.seller_type

        if item_id in self.known and is_done(self.known[item_id]):
            self.already += 1
            known_listing = self.known[item_id]
            seller_matches = not wanted or known_listing.get("seller_type") == wanted
            if self.extract_target is not None and seller_matches:
                # The ad is visible in the current search result, so its saved
                # photos can be reused without downloading them again.
                self.submit_ocr(self.root / safe_name(item_id))
            return False

        if wanted and self.checked.get(item_id, wanted) != wanted:
            self.skipped += 1
            return False

        return True

    def process(
        self,
        context,
        page,
        listing: dict,
        user_agent: str,
    ) -> None:
        """Открывает объявление, проверяет продавца и скачивает фото."""

        options = self.options
        item_id = listing["id"]

        listing["region"] = options.region

        read_listing_details(
            page,
            listing,
            headless=options.headless,
            wanted_type=options.seller_type,
        )

        seller = listing["seller_type"]

        if seller:
            self.checked[item_id] = seller

            save_json(
                self.root / "checked.json",
                self.checked,
            )

        if options.seller_type and seller != options.seller_type:
            self.skipped += 1
            return

        listing_dir = self.root / safe_name(item_id)
        listing_dir.mkdir(parents=True, exist_ok=True)

        files = download_images(
            context,
            listing,
            listing_dir,
            user_agent,
        )

        complete = bool(files) and not listing["failed_images"]

        listing.update(
            files=files,
            saved_images=len(files),
            status="completed" if complete else "partial",
        )

        write_listing(listing_dir, listing)

        self.known[item_id] = listing
        self.save_listings()

        self.results.append(listing)

        self.submit_ocr(listing_dir)

        total = len(listing.get("images") or [])

        if complete:
            photos = len(files)
        else:
            photos = f"{len(files)} из {total}"

        if not self.extract_fields:
            print(
                f"[{len(self.results)}/{self.limit}] {item_id} · "
                f"{seller or 'тип неизвестен'} · фото: {photos}",
                flush=True,
            )


def open_search_page(page, url: str, headless: bool) -> None:
    response = page.goto(
        url,
        wait_until="domcontentloaded",
        timeout=45000,
    )

    ensure_access(
        page,
        response,
        headless=headless,
    )

    try:
        page.locator("a[href]").first.wait_for(
            state="attached",
            timeout=15000,
        )
    except PlaywrightTimeoutError:
        pass

    ensure_access(
        page,
        headless=headless,
    )


def walk_search(
    collector: Collector,
    context,
    page,
) -> None:
    """Идёт по страницам выдачи, пока не наберёт нужное количество."""

    options = collector.options

    user_agent = page.evaluate(
        "() => navigator.userAgent",
    )

    search_url = build_search_url(
        options.query,
        options.region,
    )

    print(f"Ищу: {search_url}", flush=True)

    base_url = search_url
    seen = set()
    empty_pages = 0

    for number in range(1, MAX_PAGES + 1):

        collector.poll_ocr()
        if collector.full:
            return

        if number > 1:
            print(f"Страница {number}...", flush=True)

        current_url = (
            search_url
            if number == 1
            else with_page(base_url, number)
        )

        open_search_page(
            page,
            current_url,
            options.headless,
        )

        if number == 1:
            try:
                validate_search_page(
                    page,
                    options.region,
                )
            except ValueError as exc:
                print(
                    f"Предупреждение: {exc}",
                    flush=True,
                )

            base_url = page.url

        reveal_search_cards(page)

        new = [
            item
            for item in collect_listings(page, options.region)
            if item["id"] not in seen
        ]

        if not new:
            print(
                "Объявления в выдаче закончились.",
                flush=True,
            )
            return

        seen.update(
            item["id"]
                for item in new
        )

        # collect_listings уже применяет региональный фильтр. Повторно
        # проверяем здесь только как защиту от изменившейся разметки.
        local = [item for item in new if in_region(item["url"], options.region)]

        empty_pages = 0 if local else empty_pages + 1

        if empty_pages >= MAX_EMPTY_PAGES:
            print(
                "Объявлений из этого города больше не видно.",
                flush=True,
            )
            return

        for listing in local:

            if collector.extract_target is not None and len(collector.ocr_pending) >= collector.options.extract_workers:
                collector.poll_ocr(wait_one=True)

            if collector.full:
                return

            if not collector.need_to_open(listing["id"]):
                continue

            try:
                collector.process(
                    context,
                    page,
                    listing,
                    user_agent,
                )

            except AccessRestricted:
                raise

            except Exception as exc:
                print(
                    f"Ошибка в объявлении {listing['id']}: "
                    f"{str(exc).splitlines()[0]}",
                    flush=True,
                )

            time.sleep(PAUSE_BETWEEN_LISTINGS)
            collector.poll_ocr()

        if collector.full:
            return


def run(options: Options) -> list[dict]:
    """
    Выполняет сбор объявлений.

    Важно:
    - результаты сохраняются даже при ошибке;
    - AccessRestricted передаётся вызывающему коду;
    - остальные ошибки тоже не скрываются.
    """

    collector = Collector(options)

    context = None
    error: Exception | None = None

    try:
        with sync_playwright() as playwright:

            context = playwright.chromium.launch_persistent_context(
                user_data_dir=options.profile,
                headless=options.headless,
                locale="ru-RU",
                viewport=VIEWPORT,
                accept_downloads=False,
            )

            try:
                page = context.new_page()

                walk_search(
                    collector,
                    context,
                    page,
                )

            except Exception as exc:
                error = exc

            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception as close_exc:
                        if error is None:
                            error = close_exc

    except Exception as exc:
        if error is None:
            error = exc

    # Сохраняем всё, что успели собрать, даже при ошибке.
    try:
        collector.finish_ocr()
    except Exception as ocr_exc:
        if error is None:
            error = ocr_exc

    try:
        collector.save_listings()
        # только то, что найдено этим запуском: это показывает агент
        save_json(collector.root / "last_run.json", collector.results)
    except Exception as save_exc:
        if error is None:
            error = save_exc

    if collector.extract_target is not None:
        found_count = min(len(collector.ocr_matches), collector.extract_target)
        extra_summary = (
            f" Дополнительно найдено: {len(collector.ocr_extra_matches)}."
            if collector.ocr_extra_matches else ""
        )
        print(
            f"\nПроверено объявлений: {len(collector.ocr_reported)}. "
            f"Найдено с нужными данными: {found_count} из {collector.extract_target}."
            f"{extra_summary}",
            flush=True,
        )
    else:
        print(
            f"\nСобрано: {len(collector.results)} из {collector.limit}. "
            f"Уже были: {collector.already}, "
            f"не тот тип: {collector.skipped}.",
            flush=True,
        )

    print(
        f"Папка: {collector.root.resolve()}",
        flush=True,
    )

    # Не скрываем ошибку: CLI должен получить её и вернуть
    # соответствующий код завершения.
    if error is not None:
        raise error

    return collector.results
