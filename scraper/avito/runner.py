"""Основной цикл: страницы выдачи и объявления."""

from __future__ import annotations

import logging
import re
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
from db import get_database

from . import debug_request
from .access import AccessRestricted, ensure_access
from .download import download_images
from .listing import is_gallery_caption, read_listing_details
from .search import collect_listings, reveal_search_cards
from .naming import safe_name
from .urls import (
    build_search_url,
    in_region,
    validate_search_page,
    with_page,
)

log = logging.getLogger(__name__)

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
    profile: str
    headless: bool
    folder_name: str | None = None
    extract_fields: tuple[str, ...] = ()
    extract_target: int | None = None
    extract_workers: int = 1
    proxy_config: Any = None


class Collector:
    """Хранит состояние одного запуска."""

    def __init__(self, options: Options):
        self.options = options
        self.limit = options.limit
        folder = options.folder_name
        if not folder:
            iphone = re.search(r"(?:iphone|айфон)\s*(\d{1,2})", options.query, re.I)
            folder = f"iphone_{iphone.group(1)}" if iphone else options.query
        self.model = safe_name(folder, "search").lower()
        self.device_type = ("router" if self.model.startswith("routers") or
                            re.search(r"роут|маршрутизатор|router", options.query, re.I) else "iphone")
        self.db = get_database()
        self.root = self.db.storage_dir
        self.known = {item["id"]: item for item in self.db.get_ads(self.model)}

        self.results: list[dict[str, Any]] = []

        self.extract_fields = options.extract_fields
        self.extract_target = options.extract_target
        self.ocr_pool = (ProcessPoolExecutor(max_workers=options.extract_workers,
                                             initializer=init_ocr_worker if options.extract_workers > 1 else None)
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
        ad = self.db.get_ad(listing_dir.name)
        photo_paths = [str(self.db.path.parent / path) for path in (ad or {}).get("files", [])
                       if (self.db.path.parent / path).is_file()]
        if not photo_paths:
            return
        future = self.ocr_pool.submit(
            scan_listing_task,
            (photo_paths, list(self.extract_fields), DEFAULT_ENGINES),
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
            for key, result in found.items():
                if key in {"sn", "router_sn", "mac", "imei"} and result.value and result.photo_path:
                    try:
                        self.db.save_identifier(listing_id, key, result.value,
                                                result.confidence, result.photo_path)
                    except Exception:
                        log.exception("Не удалось сохранить OCR %s объявления %s", key, listing_id)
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
                uncertain = " · неуверенно" if result.confidence < 0.5 else ""
                parts.append(f"{title}: {result.value} · уверенность {result.confidence:.0%}{uncertain}")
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

    def need_to_open(self, item_id: str) -> bool:
        wanted = self.options.seller_type
        known = self.known.get(item_id)
        if known is None:
            known = self.db.get_ad(item_id)
            if known is not None:
                self.known[item_id] = known

        if known and known.get("status") == "completed":
            if is_gallery_caption(known.get("title", "")):
                return True
            self.already += 1
            seller_matches = not wanted or known.get("seller_type") == wanted
            if self.extract_target is not None and seller_matches:
                self.submit_ocr(self.root / safe_name(item_id))
            return False

        if wanted and known and known.get("seller_type") != wanted:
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

        if options.seller_type and seller != options.seller_type:
            self.db.upsert_ad(listing, self.device_type, self.model)
            self.skipped += 1
            return

        known = self.known.get(item_id)
        if known and known.get("status") == "completed" and not is_gallery_caption(listing.get("title", "")):
            self.db.upsert_ad(listing, self.device_type, self.model)
            self.known[item_id] = self.db.get_ad(item_id) or listing
            self.already += 1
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

        self.db.upsert_ad(listing, self.device_type, self.model)
        self.db.add_images(item_id, (listing_dir / name for name in files))

        self.known[item_id] = listing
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
    response = debug_request.goto(
        page,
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


def collect_page_listings(page, region: str | None, retries: int = 3) -> list[dict]:
    """Retry empty result pages in case Avito has not rendered their cards yet."""
    for attempt in range(retries):
        items = collect_listings(page, region)
        if items:
            return items
        if attempt + 1 < retries:
            page.wait_for_timeout(1000)
    return []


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
    stale_pages = 0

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

        items = collect_page_listings(page, options.region)
        new = [
            item
            for item in items
            if item["id"] not in seen
        ]

        if not new:
            stale_pages += 1
            if stale_pages >= 2:
                print("Объявления в выдаче закончились.", flush=True)
                return
            print("На странице нет новых объявлений, проверяю следующую...", flush=True)
            continue

        stale_pages = 0

        seen.update(
            item["id"]
                for item in new
        )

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
    error: BaseException | None = None

    if options.proxy_config is not None:
        from .parallel import crawl_parallel

        try:
            crawl_parallel(collector, options.proxy_config)
        except (Exception, KeyboardInterrupt) as exc:
            error = exc
    else:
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

    try:
        collector.finish_ocr()
    except Exception as ocr_exc:
        if error is None:
            error = ocr_exc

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

    if error is not None:
        raise error

    return collector.results
