import argparse
from concurrent.futures import ProcessPoolExecutor
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from extract.fields import FIELDS
from extract.listing_scan import init_ocr_worker, scan_listing_task
from extract.pipeline import DEFAULT_ENGINES
from ocr.engine import ENGINES
from db import get_database

LOW_CONF = 0.5
DEVICE_FIELDS = {"iphone": ("sn", "mac", "model", "ios", "imei"), "router": ("router_sn", "mac")}
TYPE_NAMES = {"iphone": "iphone", "айфон": "iphone", "router": "router", "роутер": "router"}


def main():
    parser = argparse.ArgumentParser(description="Поиск идентификаторов на фото объявлений из SQLite")
    parser.add_argument("--search", required=True,
                        help="модель в БД, например iphone_13")
    parser.add_argument("--type", required=True, choices=("iphone", "router", "айфон", "роутер"),
                        help="тип устройства: iphone или router")
    parser.add_argument("--what", choices=("sn", "mac", "imei", "all"), default="all",
                        help="что искать; all = все поля выбранного типа")
    parser.add_argument("--fields", help=f"через запятую: {','.join(FIELDS)}")
    parser.add_argument("--engine", default=",".join(DEFAULT_ENGINES),
                        help=f"OCR через запятую, по порядку: {','.join(ENGINES)}. "
                             "Следующий включается, только если предыдущий не уверен")
    parser.add_argument("--workers", type=int, default=1,
                        help="сколько объявлений обрабатывать одновременно (по умолчанию: 1)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers должен быть не меньше 1")

    kind = TYPE_NAMES[args.type]
    db = get_database()
    photos = db.get_images_for_ocr(kind, args.search)
    if not photos:
        parser.error(f"В БД нет фотографий для {kind}/{args.search}")

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")

    if args.fields:
        keys = [k.strip() for k in args.fields.split(",")]
    elif args.type:
        available = DEVICE_FIELDS[kind]
        if args.what == "all":
            keys = list(available)
        else:
            aliases = {"sn": {"iphone": "sn", "router": "router_sn"},
                       "imei": {"iphone": "imei", "router": None},
                       "mac": {"iphone": "mac", "router": "mac"}}
            key = aliases[args.what][kind]
            if key is None:
                parser.error(f"поле {args.what} не поддерживается для {kind}")
            keys = [key]
    else:
        parser.error("укажите --type iphone или --type router")
    unknown = [k for k in keys if k not in FIELDS]
    if unknown:
        parser.error(f"неизвестные поля: {unknown}. Есть: {list(FIELDS)}")

    engines = tuple(e.strip() for e in args.engine.split(","))
    bad = [e for e in engines if e not in ENGINES]
    if bad:
        parser.error(f"неизвестный движок: {bad}. Есть: {list(ENGINES)}")

    ad_ids = list(dict.fromkeys(ad_id for ad_id, _, _ in photos))
    worker_count = min(args.workers, max(len(ad_ids), 1))
    print(f"Модель: {args.search} · объявлений: {len(ad_ids)} · "
          f"OCR: {' -> '.join(engines)} · параллельно: {worker_count}")
    run_started = time.perf_counter()
    paths_by_ad = {ad_id: [str(db.path.parent / stored) for current_id, stored, _ in photos
                           if current_id == ad_id]
                   for ad_id in ad_ids}
    tasks = ((paths_by_ad[ad_id], keys, engines) for ad_id in ad_ids)
    with ProcessPoolExecutor(max_workers=worker_count,
                             initializer=init_ocr_worker if worker_count > 1 else None) as pool:
        for index, (listing_name, best, elapsed) in enumerate(pool.map(scan_listing_task, tasks), 1):
            parts = []
            for key in keys:
                title = FIELDS[key].title.replace(" (роутер)", "")
                result = best.get(key)
                if result is None:
                    continue
                if key in {"sn", "router_sn", "mac", "imei"} and result.value and result.photo_path:
                    db.save_identifier(listing_name, key, result.value,
                                       result.confidence, result.photo_path)
                uncertain = " (неуверенно)" if result.confidence < LOW_CONF else ""
                parts.append(f"{title}: {result.value} · уверенность {result.confidence:.0%}{uncertain}")
            summary = " / ".join(parts) if parts else "ничего не нашёл"
            print(f"[{index}/{len(ad_ids)}] Объявление {listing_name} = {summary} · "
                  f"{elapsed:.1f} с", flush=True)
    print(f"Готово · прошло: {time.perf_counter() - run_started:.1f} с")


if __name__ == "__main__":
    main()
