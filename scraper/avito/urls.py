"""Адреса Авито: регионы, поиск, id объявлений."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse


BASE_URL = "https://www.avito.ru"


ITEM_ID_RE = re.compile(r"[-_](\d{8,})/?$")


REGION_SLUG_OVERRIDES = {
    "санкт-петербург": "sankt-peterburg",
    "питер": "sankt-peterburg",
    "спб": "sankt-peterburg",
    "ростов-на-дону": "rostov-na-donu",
    "ростов на дону": "rostov-na-donu",
    # В разговоре «Ростов» обычно означает Ростов-на-Дону; /rostov — город Ростов Ярославской обл.
    "ростов": "rostov-na-donu",
    "россия": "",
    "вся россия": "",
}


TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


def region_slug(region: str | None) -> str:
    """Convert a Russian city name or an already supplied Avito slug to a path slug."""
    if not region:
        return ""
    value = region.strip().lower().replace("ё", "е")
    if value in REGION_SLUG_OVERRIDES:
        return REGION_SLUG_OVERRIDES[value]
    if re.search(r"[а-я]", value):
        value = value.translate(TRANSLIT)
        value = re.sub(r"[^a-z0-9]+", "_", value).strip("_")
    return value


def build_search_url(query: str, region: str | None) -> str:
    """Build a direct Avito search URL; no seller-type filter is applied."""
    slug = region_slug(region)
    path = f"/{slug}" if slug else ""
    return f"{BASE_URL}{path}?q={quote_plus(query)}"


def with_page(url: str, number: int) -> str:
    """Добавить в адрес поиска номер страницы (параметр p)."""
    parts = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "p"]
    query.append(("p", str(number)))
    return urlunparse(parts._replace(query=urlencode(query)))


def validate_search_page(page, region: str | None) -> None:
    """Check that Avito kept the requested regional path after navigation."""
    expected_region = region_slug(region)
    if not expected_region:
        return
    parsed = urlparse(page.url)
    path_parts = [part.lower() for part in parsed.path.strip("/").split("/") if part]
    if expected_region in path_parts:
        return
    actual_region = path_parts[0] if path_parts else ""
    raise ValueError(
        f"Avito открыл не тот регион: {page.url}. Ожидался '{expected_region}', "
        f"в пути '{actual_region}'. Проверь название или передай slug, например --region kazan."
    )


def normalize_listing_url(url: str) -> str:
    absolute = urljoin(BASE_URL, url)
    parsed = urlparse(absolute)
    return f"{parsed.scheme or 'https'}://{parsed.netloc or 'www.avito.ru'}{parsed.path}"


def item_id_from_href(href: str) -> str | None:
    """Return the listing id from a relative or absolute Avito item URL."""
    if not href or href.startswith(("javascript:", "mailto:", "#")):
        return None
    path = urlparse(urljoin(BASE_URL, href.split("#", 1)[0])).path
    match = ITEM_ID_RE.search(path)
    return match.group(1) if match else None


def in_region(url: str, region: str | None) -> bool:
    """True, если объявление из выбранного города (по первой части пути)."""
    slug = region_slug(region)
    if not slug:
        return True
    return urlparse(urljoin(BASE_URL, url)).path.strip("/").split("/")[0].lower() == slug
