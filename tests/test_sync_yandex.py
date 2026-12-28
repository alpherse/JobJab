import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from app.sync_yandex import collect, live_rows
from app.yandex import LIST, catalog, check_url, parse, vacancy


ITEM = {
    "id": 42, "title": "Инженер", "status": "published", "publication_slug_url": "engineer-42",
    "vacancy": {"cities": [{"name": "Москва"}], "work_modes": [{"slug": "mixed", "name": "Гибрид"}]},
}
URL = LIST + "/engineer-42"
LINK = "/jobs/api/jobs/publications?cursor=abc"


def page(count, link=None):
    data = {"pages": [{"count": count, "results": [ITEM], "next": link}]}
    return "self.__next_f.push(" + json.dumps([1, json.dumps(data, separators=(",", ":"))]) + ")</script>"


class TestYandex(unittest.TestCase):
    def test_pagination_without_last_next(self):
        client = Mock(side_effect=[(page(2, LINK), LIST),
                                   (json.dumps({"count": 2, "results": [ITEM | {"id": 43}]}), LINK)])
        self.assertEqual([x["id"] for x in catalog(client)], [42, 43])

    def test_incomplete_catalog(self):
        with self.assertRaises(RuntimeError):
            catalog(lambda url: (page(2), url))

    def test_untrusted_redirects(self):
        for url in ["http://yandex.ru/jobs/vacancies", LIST + "/../private",
                    "https://yandex.ru.evil.org/jobs/vacancies", "https://localhost/"]:
            with self.assertRaises(ValueError):
                check_url(url)

    def test_job_posting(self):
        job = {"@type": "JobPosting", "identifier": {"value": "42"},
               "description": "<p>Разработка</p>" * 12, "datePosted": "2026-01-02"}
        html = f'<script type="application/ld+json">{json.dumps(job)}</script>Откликнуться'
        details = parse(ITEM, html, URL, None)
        row = vacancy(ITEM, *details)
        self.assertEqual(row["external_id"], "42")
        self.assertEqual(row["region"], "Москва")
        self.assertEqual(row["work_format"], "hybrid")
        self.assertEqual(row["status"], "active")
        self.assertNotIn("status", vacancy(ITEM, *details, snapshot=True))
        self.assertNotIn("<p>", row["description"])
        with self.assertRaises(ValueError):
            parse(ITEM | {"id": 43}, html, URL, None)

    @patch("app.sync_yandex.catalog")
    def test_shared_archive_and_failed_page(self, listing):
        url = "https://komanda.yandex.ru/remote/job"
        item = ITEM | {"redirect_url": url}
        listing.return_value = [item, item | {"id": 43}, ITEM | {"id": 44}]
        client = Mock(side_effect=[("На эту позицию мы уже нашли человека", url),
                                   HTTPError(URL, 404, "Gone", {}, None)])
        batch, errors = collect(live_rows(client))
        self.assertEqual(client.call_count, 2)
        self.assertEqual([r["external_id"] for r in batch.vacancies], ["42", "43"])
        self.assertTrue(all(r["status"] == "closed" for r in batch.vacancies))
        self.assertEqual(errors, ["Яндекс #44: HTTP 404"])
