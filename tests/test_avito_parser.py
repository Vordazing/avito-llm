"""Юнит-тесты парсера. Браузер, интернет и установка пакетов не нужны."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import search_avito
from avito import download, listing, search, storage, urls
from avito.runner import Collector, Options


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


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_save_and_load_known(self):
        storage.save_json(self.folder / "listings.json", [{"id": "1"}])
        self.assertIn("1", storage.load_known(self.folder))

    def test_is_done(self):
        full = {"status": "completed", "saved_images": 3, "failed_images": 0}
        partial = {"status": "partial", "saved_images": 2, "failed_images": 1}
        self.assertTrue(storage.is_done(full))
        self.assertFalse(storage.is_done(partial))

    def test_download_counts_failures_and_skips_duplicates(self):
        answers = {
            "u1": (b"a" * 2000, "image/jpeg"),
            "u2": (b"a" * 2000, "image/jpeg"),  # то же самое фото
            "u3": None,                          # не скачалось
        }
        item = {"images": ["u1", "u2", "u3"]}
        with mock.patch.object(download, "fetch_image", lambda c, url, h: answers[url]), \
                mock.patch.object(download.time, "sleep"):
            files = download.download_images(None, item, self.folder, "")
        self.assertEqual(files, ["001.jpg"])
        self.assertEqual(item["failed_images"], 1)

    def test_need_to_open(self):
        options = Options(
            query="iphone", region="москва", seller_type="Частное лицо",
            limit=3, out=str(self.folder), profile="profile", headless=True
        )
        collector = Collector(options)
        collector.known["1"] = {"status": "completed", "saved_images": 1, "failed_images": 0}
        collector.checked["2"] = "Компания"
        self.assertFalse(collector.need_to_open("1"))  # уже скачано
        self.assertFalse(collector.need_to_open("2"))  # не тот тип
        self.assertTrue(collector.need_to_open("3"))   # новое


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


if __name__ == "__main__":
    unittest.main()