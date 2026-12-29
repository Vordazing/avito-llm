"""Юнит-тесты парсера. Браузер, интернет и установка пакетов не нужны."""
import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import search_avito
from avito import download, listing, search, urls
from avito.listing import read_listing_details
from avito import runner
from avito.runner import Collector, Options
from db.database import Database


class FakeSearchPage:
    """Вместо страницы выдачи."""

    def eval_on_selector_all(self, selector, script):
        return [
            {"href": "/kazan/telefony/a_11111111", "title": "A"},
            {"href": "/kazan/telefony/a_11111111", "title": "повтор"},
            {"href": "/moskva/telefony/b_22222222", "title": "B"},
        ]


class FakeListingPage:
    """Вместо страницы объявления."""

    def __init__(self, text):
        self.text = text

    def locator(self, selector):
        return self

    def all_inner_texts(self):
        return [self.text]


class FakeDetailsLocator:
    def __init__(self, selector):
        self.selector = selector
        self.first = self

    def wait_for(self, **kwargs):
        return None

    def inner_text(self, **kwargs):
        return "iPhone 13, 128 ГБ" if self.selector == "h1" else ""

    def all_inner_texts(self):
        return ["Компания"]


class FakeDetailsPage:
    def locator(self, selector):
        return FakeDetailsLocator(selector)

    def title(self):
        return "Avito"


class UrlTests(unittest.TestCase):
    def test_region_slug(self):
        cases = {"Москва": "moskva", "казань": "kazan", "россия": ""}
        for city, slug in cases.items():
            with self.subTest(city=city):
                self.assertEqual(urls.region_slug(city), slug)

    def test_in_region(self):
        href = "/kazan/telefony/iphone_13_8443962985"
        self.assertTrue(urls.in_region(href, "казань"))
        self.assertFalse(urls.in_region(href, "москва"))
        self.assertTrue(urls.in_region(href, "россия"))

    def test_with_page_replaces_old_number(self):
        url = urls.with_page("https://www.avito.ru/moskva?q=iphone&p=2", 3)
        self.assertEqual(url, "https://www.avito.ru/moskva?q=iphone&p=3")


class PageTests(unittest.TestCase):
    def test_collect_listings_filters_city_and_duplicates(self):
        found = search.collect_listings(FakeSearchPage(), "казань")
        self.assertEqual([item["id"] for item in found], ["11111111"])

    def test_read_seller_type(self):
        cases = {
            "Компания": "Компания",
            "Частное лицо · На Авито с 2024 года": "Частное лицо",
            "Частное\xa0лицо": "Частное лицо",
            "Компания Apple выпустила телефон": None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(listing.read_seller_type(FakeListingPage(text)), expected)

    def test_listing_uses_page_heading_instead_of_gallery_caption(self):
        item = {"id": "1", "url": "https://avito/1", "title": "Ещё3 фото"}
        with mock.patch("avito.listing.debug_request.goto"), \
                mock.patch("avito.listing.ensure_access"), \
                mock.patch("avito.listing.extract_images", return_value=[]):
            read_listing_details(FakeDetailsPage(), item, headless=True)
        self.assertEqual(item["title"], "iPhone 13, 128 ГБ")
        self.assertTrue(listing.is_gallery_caption("Ещё3 фото"))


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = Database(self.folder / "app.db")
        self.addCleanup(self.db.close)

    def test_schema_and_upsert_without_duplicates(self):
        ad = {"id": "1", "title": "Phone", "url": "https://avito/1", "region": "Kazan",
              "seller_type": "Компания", "images": ["https://img/1", "https://img/2"]}
        self.db.upsert_ad(ad, "iphone", "iphone_13")
        self.db.upsert_ad(ad, "iphone", "iphone_13")
        self.assertEqual(len(self.db.get_ads("iphone_13")), 1)
        self.assertEqual(self.db.get_ad("1")["images"], ad["images"])

    def test_save_identifier_with_photo_path(self):
        photo = self.folder / "storage" / "1" / "1.jpg"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(b"photo")
        self.db.upsert_ad({"id": "1", "title": "Phone", "url": "u"}, "iphone", "iphone_13")
        self.db.add_images("1", [photo])
        self.db.save_identifier("1", "imei", "123456789012345", 0.87, photo)
        row = self.db.connection.execute(
            "SELECT imei, imei_confidence, imei_photo_path FROM iphone_data").fetchone()
        self.assertEqual(tuple(row), ("123456789012345", 87, "storage/1/1.jpg"))

    def test_existing_database_gets_confidence_columns(self):
        path = self.folder / "old.db"
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE iphone_data (
            ad_id TEXT PRIMARY KEY, sn TEXT, sn_photo_path TEXT,
            mac TEXT, mac_photo_path TEXT, imei TEXT, imei_photo_path TEXT)""")
        conn.execute("""CREATE TABLE router_data (
            ad_id TEXT PRIMARY KEY, sn TEXT, sn_photo_path TEXT,
            mac TEXT, mac_photo_path TEXT)""")
        conn.commit()
        conn.close()
        legacy = Database(path)
        self.addCleanup(legacy.close)
        columns = {row[1] for row in legacy.connection.execute("PRAGMA table_info(iphone_data)")}
        self.assertTrue({"sn_confidence", "mac_confidence", "imei_confidence"} <= columns)

    def test_existing_confidence_values_are_converted_to_percent_once(self):
        path = self.folder / "confidence.db"
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE iphone_data (
            ad_id TEXT PRIMARY KEY, sn TEXT, sn_confidence REAL, sn_photo_path TEXT,
            mac TEXT, mac_confidence REAL, mac_photo_path TEXT,
            imei TEXT, imei_confidence REAL, imei_photo_path TEXT)""")
        conn.execute("""CREATE TABLE router_data (
            ad_id TEXT PRIMARY KEY, sn TEXT, sn_confidence REAL, sn_photo_path TEXT,
            mac TEXT, mac_confidence REAL, mac_photo_path TEXT)""")
        conn.execute("INSERT INTO iphone_data(ad_id, sn_confidence) VALUES ('1', 0.87)")
        conn.execute("INSERT INTO router_data(ad_id, sn_confidence) VALUES ('2', 1)")
        conn.commit()
        conn.close()
        legacy = Database(path)
        self.addCleanup(legacy.close)
        iphone = legacy.connection.execute(
            "SELECT sn_confidence FROM iphone_data WHERE ad_id='1'").fetchone()[0]
        router = legacy.connection.execute(
            "SELECT sn_confidence FROM router_data WHERE ad_id='2'").fetchone()[0]
        self.assertEqual((iphone, router), (87, 100))
        legacy.initialize()
        router_again = legacy.connection.execute(
            "SELECT sn_confidence FROM router_data WHERE ad_id='2'").fetchone()[0]
        self.assertEqual(router_again, 100)

    def test_download_counts_failures_and_skips_duplicates(self):
        answers = {
            "u1": (b"a" * 2000, "image/jpeg"),
            "u2": (b"a" * 2000, "image/jpeg"),
            "u3": None,
        }
        item = {"images": ["u1", "u2", "u3"]}
        with mock.patch.object(download, "fetch_image", lambda c, url, h: answers[url]), \
                mock.patch.object(download.time, "sleep"):
            files = download.download_images(None, item, self.folder, "")
        self.assertEqual(files, ["1.jpg"])
        self.assertEqual(item["failed_images"], 1)

    def test_need_to_open(self):
        photo = self.folder / "storage" / "1" / "1.jpg"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(b"photo")
        self.db.upsert_ad({"id": "1", "title": "Phone", "url": "u",
                           "seller_type": "Частное лицо"}, "iphone", "iphone_13")
        self.db.add_images("1", [photo])
        self.db.upsert_ad({"id": "2", "title": "Phone", "url": "u",
                           "seller_type": "Компания"}, "iphone", "iphone_13")
        options = Options(
            query="iphone", region="москва", seller_type="Частное лицо",
            limit=3, profile="profile", headless=True
        )
        with mock.patch.object(runner, "get_database", return_value=self.db):
            collector = Collector(options)
        self.assertFalse(collector.need_to_open("1"))
        self.assertFalse(collector.need_to_open("2"))
        self.assertTrue(collector.need_to_open("3"))


class CommandLineTests(unittest.TestCase):
    def parse(self, command):
        with mock.patch.object(sys, "argv", command.split()):
            return search_avito.parse_options()

    def test_parse_options(self):
        options = self.parse("x iphone --limit 3 --region казань --type частное лицо")
        self.assertEqual((options.seller_type, options.limit), ("Частное лицо", 3))

    def test_limit_over_30_is_rejected(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            self.parse("x iphone --limit 31 --region казань --type все")

    def test_region_is_optional_for_russia_wide_search(self):
        options = self.parse("x iphone --limit 3 --type частное лицо")
        self.assertIsNone(options.region)

    def test_rostov_defaults_to_rostov_on_don_slug(self):
        self.assertEqual(urls.region_slug("Ростов"), "rostov-na-donu")
        self.assertEqual(urls.region_slug("Ростов-на-Дону"), "rostov-na-donu")


class SearchPageRetryTests(unittest.TestCase):
    def test_retries_empty_page_once_before_returning_cards(self):
        class FakePage:
            waits = 0

            def wait_for_timeout(self, _):
                self.waits += 1

        page = FakePage()
        with mock.patch.object(runner, "collect_listings", side_effect=[[], [{"id": "1"}]]):
            items = runner.collect_page_listings(page, "ростов")
        self.assertEqual(items, [{"id": "1"}])
        self.assertEqual(page.waits, 1)


if __name__ == "__main__":
    unittest.main()
