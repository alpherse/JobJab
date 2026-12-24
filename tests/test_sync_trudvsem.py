import io
import json
import unittest
from unittest.mock import patch

from app.sync_trudvsem import _fetch_batch, main


def response(total=361):
    rows = [{"vacancy": {"id": str(i)}} for i in range(5)]
    return io.BytesIO(json.dumps({"status": "200", "meta": {"total": total},
                                  "results": {"vacancies": rows}}).encode())


class SyncTest(unittest.TestCase):
    @patch("app.sync_trudvsem.urlopen")
    def test_browser_request(self, fetch):
        fetch.return_value = response()
        with patch("sys.argv", "sync --query python --page-size 5 --timeout 90 --first-page --dry-run".split()):
            self.assertEqual(main(), 0)
        fetch.assert_called_once()
        self.assertTrue(fetch.call_args.args[0].full_url.endswith("?text=python&offset=0&limit=5"))
        self.assertEqual(fetch.call_args.kwargs["timeout"], 90)

    @patch("app.sync_trudvsem.urlopen")
    def test_repeated_page_stops_import(self, fetch):
        fetch.side_effect = [response(), response()]
        with self.assertRaisesRegex(RuntimeError, "повторил"):
            _fetch_batch("python", page_size=5)

    @patch("app.sync_trudvsem._request_page")
    def test_more_than_100_pages(self, fetch):
        def page(query, offset, size, timeout):
            return {"status": 200, "meta": {"total": 101},
                    "results": {"vacancies": [{"vacancy": {"id": str(offset)}}]}}
        fetch.side_effect = page
        with patch("sys.stderr", new=io.StringIO()):
            batch = _fetch_batch("python", page_size=1)
        self.assertEqual(fetch.call_count, 101)
        self.assertEqual(len(batch.vacancies), 101)
        self.assertEqual(batch.vacancies[-1]["external_id"], "100")

    @patch("app.sync_trudvsem.urlopen")
    def test_first_page_respects_limit(self, fetch):
        fetch.return_value = response()
        with self.assertRaisesRegex(RuntimeError, "превысил"):
            _fetch_batch("python", page_size=2, first_page=True)
