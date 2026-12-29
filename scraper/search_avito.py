
"""Запуск парсера Avito.

Пример:
python scraper/search_avito.py "iphone 13" --limit 3 --region Казань --type все
"""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from avito.runner import Options, run
from avito import debug_request
from avito.access import AccessRestricted
from avito.proxy_config import load_proxy_config


SELLER_TYPES = {
    "все": None,
    "любой": None,
    "любые": None,
    "частное лицо": "Частное лицо",
    "частное": "Частное лицо",
    "частно": "Частное лицо",
    "частник": "Частное лицо",
    "компания": "Компания",
    "компании": "Компания",
}


def parse_options() -> Options:
    parser = argparse.ArgumentParser(
        description="Скачать объявления и фотографии с Avito"
    )

    add = parser.add_argument

    add(
        "query",
        help="что искать",
    )

    add(
        "--limit",
        type=int,
        required=True,
        help="количество объявлений от 1 до 30",
    )

    add(
        "--region",
        required=True,
        help="город или регион",
    )

    add(
        "--type",
        nargs="+",
        help="фильтр продавца: частное лицо / компания; без параметра — все продавцы",
    )

    add(
        "--out",
        default="data",
        help="общая папка для результатов",
    )

    add(
        "--folder-name",
        default=None,
        help="имя папки конкретного поиска, например iphone_13",
    )

    add(
        "--profile",
        default=".pw_profile",
        help="папка профиля браузера",
    )

    add(
        "--headless",
        action="store_true",
        help="запуск браузера без окна",
    )

    add("--extract-fields", help="поля OCR через запятую, например router_sn,mac")
    add("--extract-target", type=int,
        help="искать до этого количества объявлений с распознанными данными")
    add("--extract-workers", type=int, default=1,
        help="сколько OCR задач выполнять параллельно (по умолчанию: 1)")

    add("--proxy", action="store_true", help="запустить через прокси")
    add("--debug", action="store_true", help="показывать IP, URL и HTTP-статус")
    add("--proxy-config", default=str(PROJECT_ROOT / "proxy_config.json"),
        help="файл с прокси и настройками")

    args = parser.parse_args()
    debug_request.ENABLED = args.debug

    if not 1 <= args.limit <= 30:
        parser.error("--limit должен быть от 1 до 30")


    seller = " ".join(args.type).strip().lower() if args.type else "все"

    if seller not in SELLER_TYPES:
        parser.error(
            '--type должен быть "все", "частное лицо" или "компания"'
        )

    extract_fields = tuple(key.strip() for key in args.extract_fields.split(",") if key.strip()) \
        if args.extract_fields else ()
    unknown_fields = [key for key in extract_fields if key not in {"sn", "router_sn", "mac", "imei", "model", "ios"}]
    if unknown_fields:
        parser.error(f"неизвестные OCR поля: {unknown_fields}")
    if args.extract_target is not None and not extract_fields:
        parser.error("--extract-target требует --extract-fields")
    if args.extract_target is not None and args.extract_target < 1:
        parser.error("--extract-target должен быть не меньше 1")
    if args.extract_workers < 1:
        parser.error("--extract-workers должен быть не меньше 1")

    proxy_config = None
    if args.proxy:
        try:
            proxy_config = load_proxy_config(args.proxy_config)
        except ValueError as exc:
            parser.error(str(exc))

    return Options(
        query=args.query,
        region=args.region,
        seller_type=SELLER_TYPES[seller],
        limit=args.limit,
        out=args.out,
        profile=args.profile,
        headless=args.headless,
        folder_name=args.folder_name,
        extract_fields=extract_fields,
        extract_target=args.extract_target,
        extract_workers=args.extract_workers,
        proxy_config=proxy_config,
    )


def main() -> int:
    try:
        options = parse_options()
        run(options)
        return 0

    except AccessRestricted as exc:
        print(
            f"\nОСТАНОВКА: требуется проверка доступа или CAPTCHA.\n{exc}",
            file=sys.stderr,
        )
        return 3

    except KeyboardInterrupt:
        print("\nСбор прерван пользователем.", file=sys.stderr)
        return 4

    except Exception as exc:
        print(
            f"\nОШИБКА ПАРСЕРА: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
