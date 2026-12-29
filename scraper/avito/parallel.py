"""Прокси-режим: несколько окон, у каждого свой прокси и свой профиль.

Браузеры работают в отдельных потоках (у каждого свой Playwright).
Списки, checked.json и OCR ведёт только главный поток.
"""
from __future__ import annotations

import hashlib
import queue
import random
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from playwright.sync_api import sync_playwright

from . import access
from .access import AccessRestricted
from .download import download_images
from .listing import read_listing_details
from .runner import MAX_PAGES, VIEWPORT, Collector, open_search_page
from .search import collect_listings, reveal_search_cards
from .storage import safe_name, save_json, write_listing
from .urls import build_search_url, validate_search_page, with_page

MAX_ERRORS_IN_ROW = 3
IP_CHECK_URL = "https://api.ipify.org"
AVITO_CHECK_URL = "https://avito.ru"


def requests_proxy_url(proxy: dict) -> str:
    """Build the authenticated proxy URL used by requests.Session."""
    parts = urlsplit(proxy["server"])
    auth = ""
    if proxy.get("username"):
        auth = f"{quote(proxy['username'], safe='')}:{quote(proxy.get('password', ''), safe='')}@"
    return f"{parts.scheme}://{auth}{parts.netloc}"


def collect_after_hydration(page, region, timeout=15):
    """Wait for search cards and retry if navigation replaced the JS context."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            items = collect_listings(page, region)
        except Exception as exc:
            if "Execution context was destroyed" not in str(exc):
                raise
            items = []
        if items or time.monotonic() >= deadline:
            return items
        page.wait_for_timeout(500)


class Worker(threading.Thread):
    def __init__(self, number, proxy, slot, config, options, outbox, stop):
        total = min(config.workers, len(config.proxies))
        self.label = "Прокси" if total == 1 else f"Окно {number}"
        super().__init__(daemon=True, name=self.label)
        self.number = number
        self.proxy = proxy
        self.config = config
        self.options = options
        self.outbox = outbox
        self.stop = stop
        self.inbox: queue.Queue = queue.Queue()
        key = f"{proxy['server']}|{proxy.get('username', '')}"
        self.profile = f"{options.profile}_proxy/{hashlib.sha1(key.encode()).hexdigest()[:10]}_{slot}"
        self.slowdown = 1.0

    def send(self, *message):
        self.outbox.put((message[0], self, *message[1:]))

    def run(self):
        try:
            if self.stop.wait((self.number - 1) * self.config.start_stagger):
                return
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=self.profile,
                    headless=self.options.headless,
                    proxy=self.proxy,
                    locale="ru-RU",
                    viewport=VIEWPORT,
                    accept_downloads=False,
                )
                try:
                    self.work(context)
                finally:
                    context.close()
        except AccessRestricted as exc:
            self.send("blocked", ("preflight", None), str(exc))
        except Exception as exc:
            self.send("dead", str(exc).splitlines()[0])

    def work(self, context):
        proxy_url = requests_proxy_url(self.proxy)
        with requests.Session() as session:
            session.proxies.update({"http": proxy_url, "https": proxy_url})
            session.trust_env = False
            ip_response = session.get(IP_CHECK_URL, timeout=30)
            ip_response.raise_for_status()
            proxy_ip = ip_response.text.strip()
            avito_response = session.get(AVITO_CHECK_URL, timeout=30, allow_redirects=True)
            print(f"{self.label}: IP прокси {proxy_ip}; Avito HTTP "
                  f"{avito_response.status_code} {avito_response.reason}; "
                  f"URL {avito_response.url}", flush=True)
            if avito_response.status_code in (403, 429):
                raise AccessRestricted(
                    f"Avito вернул HTTP {avito_response.status_code} на проверочном запросе. "
                    "Сбор остановлен; попробуйте позже."
                )
        page = context.pages[0] if context.pages else context.new_page()
        user_agent = page.evaluate("() => navigator.userAgent")
        self.send("ready", proxy_ip)

        while not self.stop.is_set():
            task = self.inbox.get()
            if task is None:
                return
            while access.CHECK_PENDING.is_set():
                if self.stop.wait(1):
                    return
            kind, payload = task
            checks_before = access.checks_in_this_thread()
            try:
                if kind == "search":
                    result = self.search(page, *payload)
                else:
                    result = self.listing(context, page, payload, user_agent)
            except AccessRestricted as exc:
                self.send("blocked", task, str(exc))
                return
            except Exception as exc:
                self.send("error", task, str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
            else:
                self.send(kind, task, result)

            if access.checks_in_this_thread() > checks_before:
                self.slowdown = min(self.slowdown * 2, 4.0)
                print(f"{self.label}: была проверка, увеличиваю паузы.", flush=True)
            if kind == "listing":
                pause = random.uniform(self.config.delay_min, self.config.delay_max)
                self.stop.wait(pause * self.slowdown)

    def search(self, page, number, url):
        open_search_page(page, url, self.options.headless)
        if number == 1:
            try:
                validate_search_page(page, self.options.region)
            except ValueError as exc:
                print(f"Предупреждение: {exc}", flush=True)
        final_url = page.url
        reveal_search_cards(page)
        items = collect_after_hydration(page, self.options.region)
        if not items:
            access.ensure_access(page, headless=self.options.headless)
            items = collect_after_hydration(page, self.options.region)
        merged = {item["id"]: item for item in items}
        for item in collect_after_hydration(page, self.options.region, timeout=3):
            merged.setdefault(item["id"], item)
        return list(merged.values()), final_url

    def listing(self, context, page, listing, user_agent):
        options = self.options
        listing = dict(listing, region=options.region)
        read_listing_details(page, listing, headless=options.headless,
                             wanted_type=options.seller_type)
        if options.seller_type and listing["seller_type"] != options.seller_type:
            return listing
        listing_dir = Path(self.root) / safe_name(listing["id"])
        listing_dir.mkdir(parents=True, exist_ok=True)
        files = download_images(context, listing, listing_dir, user_agent)
        complete = bool(files) and not listing["failed_images"]
        listing.update(files=files, saved_images=len(files),
                       status="completed" if complete else "partial")
        write_listing(listing_dir, listing)
        return listing


def record(collector: Collector, listing: dict) -> None:
    """Учесть готовое объявление (как в Collector.process)."""
    options = collector.options
    item_id, seller = listing["id"], listing["seller_type"]
    if seller:
        collector.checked[item_id] = seller
        save_json(collector.root / "checked.json", collector.checked)
    if options.seller_type and seller != options.seller_type:
        collector.skipped += 1
        return
    collector.known[item_id] = listing
    collector.save_listings()
    collector.results.append(listing)
    collector.submit_ocr(collector.root / safe_name(item_id))
    if not collector.extract_fields:
        photos = listing["saved_images"]
        if listing["status"] != "completed":
            photos = f"{photos} из {len(listing.get('images') or [])}"
        print(f"[{len(collector.results)}/{collector.limit}] {item_id} · "
              f"{seller or 'тип неизвестен'} · фото: {photos}", flush=True)


def crawl_parallel(collector: Collector, config) -> None:
    options = collector.options
    slots = [(proxy, 0) for proxy in config.proxies]
    count = min(config.workers, len(slots))
    if count < config.workers:
        print(f"По настройкам прокси можно открыть окон: {count}.", flush=True)

    outbox: queue.Queue = queue.Queue()
    stop = threading.Event()
    spare = deque(slots[count:])
    workers: set[Worker] = set()
    idle: list[Worker] = []
    busy: dict[Worker, tuple] = {}
    number = 0

    def start(proxy, slot):
        nonlocal number
        number += 1
        worker = Worker(number, proxy, slot, config, options, outbox, stop)
        worker.root = collector.root
        workers.add(worker)
        worker.start()

    search_url = build_search_url(options.query, options.region)
    base_url = search_url
    page_number, exhausted, searching = 1, False, False
    pending: deque = deque()
    retry: deque = deque()
    seen: set[str] = set()
    blocked = errors_in_row = 0

    def can_open() -> bool:
        if collector.full:
            return False
        opening = sum(task[0] == "listing" for task in busy.values())
        if collector.extract_target is not None:
            return len(collector.ocr_pending) < options.extract_workers
        return len(collector.results) + opening < collector.limit

    def next_task():
        nonlocal searching
        if can_open():
            if retry:
                return "listing", retry.popleft()
            while pending:
                listing = pending.popleft()
                if collector.need_to_open(listing["id"]):
                    return "listing", listing
                if collector.full:
                    return None
        if not (pending or retry or searching or exhausted or collector.full):
            searching = True
            url = search_url if page_number == 1 else with_page(base_url, page_number)
            if page_number > 1:
                print(f"Страница {page_number}...", flush=True)
            return "search", (page_number, url)
        return None

    def handle(message):
        nonlocal searching, exhausted, page_number, base_url, blocked, errors_in_row
        kind, worker = message[0], message[1]
        if kind == "ready":
            idle.append(worker)
            print(f"{worker.label}: работает, IP {message[2]}", flush=True)
            return
        if kind == "dead":
            print(f"{worker.label}: отключено: {message[2]}", flush=True)
            workers.discard(worker)
            if worker in idle:
                idle.remove(worker)
            task = busy.pop(worker, None)
            if task and task[0] == "listing":
                retry.append(task[1])
            elif task:
                searching = False
            if spare:
                start(*spare.popleft())
            return

        busy.pop(worker, None)
        task, value = message[2], message[3] if len(message) > 3 else None
        if kind == "blocked":
            blocked += 1
            workers.discard(worker)
            print(f"{worker.label}: сбор остановлен: {message[3]}", flush=True)
            if task[0] == "listing":
                retry.append(task[1])
            else:
                searching = False
            if blocked >= config.max_blocked:
                raise AccessRestricted(f"Заблокировано окон: {blocked}. Сбор остановлен.")
            return

        idle.append(worker)
        if kind == "error":
            errors_in_row += 1
            if task[0] == "listing":
                print(f"Ошибка в объявлении {task[1]['id']}: {value}", flush=True)
            else:
                raise RuntimeError(f"Не открылась выдача: {value}")
            if errors_in_row >= MAX_ERRORS_IN_ROW * max(1, len(workers)):
                raise RuntimeError("Слишком много ошибок подряд, проверьте прокси.")
            return
        errors_in_row = 0
        if kind == "search":
            searching = False
            items, final_url = value
            if page_number == 1:
                base_url = final_url
            new = [item for item in items if item["id"] not in seen]
            seen.update(item["id"] for item in new)
            pending.extend(new)
            page_number += 1
            if not new:
                print("Объявления в выдаче закончились.", flush=True)
            exhausted = not new or page_number > MAX_PAGES
        else:
            record(collector, value)

    print(f"Ищу: {search_url}\nРежим прокси" + (f", окон: {count}" if count > 1 else ""),
          flush=True)
    for slot in slots[:count]:
        start(*slot)

    try:
        while True:
            collector.poll_ocr()
            for worker in list(idle):
                task = next_task()
                if task is None:
                    break
                idle.remove(worker)
                busy[worker] = task
                worker.inbox.put(task)

            if not busy:
                if collector.full:
                    break
                if not workers:
                    if blocked:
                        raise AccessRestricted("Все окна остановлены проверками Авито.")
                    raise RuntimeError("Ни один прокси не работает.")
                if idle:
                    if collector.ocr_pending:
                        collector.poll_ocr(wait_one=True)
                        continue
                    if exhausted and not pending and not retry:
                        break
            try:
                handle(outbox.get(timeout=0.5))
            except queue.Empty:
                pass
    finally:
        stop.set()
        for worker in workers:
            worker.inbox.put(None)
        for worker in workers:
            worker.join(timeout=60)
