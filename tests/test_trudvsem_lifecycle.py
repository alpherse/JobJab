"""Use JJ_TEST_POSTGRES=1 with a test PostgreSQL. Each test has a private schema."""
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from uuid import uuid4

from app.trudvsem import SOURCE, lookup


class LookupTests(unittest.TestCase):
    @patch("app.trudvsem.urlopen")
    def test_validate_detail(self, get):
        job = {"id": "42", "company": {"companycode": "org"}, "job-name": "QA", "vac_url": "https://example.org"}
        data = {"status": "200", "results": {"vacancies": [{"vacancy": job}]}}
        get.return_value = io.BytesIO(json.dumps(data).encode())
        self.assertEqual(lookup("org", "42", 90), "active")
        self.assertTrue(get.call_args.args[0].endswith("/vacancy/org/42"))
        get.return_value = io.BytesIO(json.dumps(data).encode())
        with self.assertRaises(ValueError):
            lookup("org", "43", 90)

    @patch("app.trudvsem.urlopen")
    def test_only_404_is_missing(self, get):
        get.side_effect = HTTPError("", 404, "", None, None)
        self.assertEqual(lookup("org", "42", 90), "missing")
        get.side_effect = HTTPError("", 503, "", None, None)
        with self.assertRaises(HTTPError):
            lookup("org", "42", 90)


@unittest.skipUnless(os.getenv("JJ_TEST_POSTGRES") == "1", "requires test database")
class LifecycleTest(unittest.TestCase):
    def setUp(self):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from app import db, import_vacancies, vacancy_lifecycle

        schema = "test_" + uuid4().hex
        with db.engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")

        def drop():
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")

        self.addCleanup(db.engine.dispose)
        self.addCleanup(drop)
        self.engine = create_engine(db.engine.url, connect_args={"options": f"-csearch_path={schema}"})
        self.addCleanup(self.engine.dispose)
        for module in (db, import_vacancies, vacancy_lifecycle):
            self.enterContext(patch.object(module, "engine", self.engine))
        command.upgrade(Config("alembic.ini"), "head")
        self.session = self.enterContext(Session(self.engine))
        self.reconcile = vacancy_lifecycle.reconcile

    def batch(self, keys, query="python", mode="apply"):
        from app.import_schema import SourceBatch
        from app.import_vacancies import import_source, start_run
        batch = SourceBatch(source=SOURCE, vacancies=[
            {"external_id": key, "title": "Engineer", "original_url": f"https://example.org/{key}",
             "description": "contacts", "employer": {"external_id": "org", "name": "Company"}}
            for key in keys
        ])
        return import_source(batch, started=start_run(batch, query), mode=mode)

    def job(self, key):
        from sqlalchemy import select
        from app.models import Vacancy
        self.session.expire_all()
        return self.session.scalar(select(Vacancy).where(Vacancy.external_id == key))

    def test_scope_and_guardrails(self):
        self.batch("abcd")
        self.batch("z", "java")
        check = Mock(return_value="missing")
        for keys in ("", "ab", "abbc"):
            run = self.batch(keys)
            self.assertFalse(run.complete)
            self.reconcile([run], check, "apply")
        self.reconcile([self.batch("abc"), self.batch("dz", "java")], check, "apply")
        self.reconcile([self.batch("abcd")], check, "apply")
        check.assert_not_called()
        self.assertFalse(self.reconcile([self.batch("abc")], check, "apply"))
        self.assertIsNone(self.job("d").first_missing_at)

    def test_miss_reopen_and_manual(self):
        self.batch("abcd")
        check = lambda code, key: "missing" if key == "d" else "active"
        self.reconcile([self.batch("abc")], check, "apply")
        job = self.job("d")
        original_id = job.id
        self.assertIsNotNone(job.first_missing_at)
        self.assertEqual(job.status, "active")
        first = job.first_missing_at
        self.reconcile([self.batch("abc")], check, "apply")
        self.assertEqual(self.job("d").first_missing_at, first)
        self.assertEqual(job.status, "active")
        job.first_missing_at -= timedelta(days=1)
        self.session.commit()
        self.reconcile([self.batch("abc")], check, "report")
        self.assertEqual(self.job("d").status, "active")
        self.reconcile([self.batch("abc")], check, "apply")
        self.assertEqual(self.job("d").close_reason, "missing")
        self.batch("abcd")
        self.assertEqual(self.job("d").id, original_id)
        self.assertIsNone(job.first_missing_at)
        job.status, job.close_reason = "closed", "manual"
        self.session.commit()
        self.batch("abcd")
        self.assertEqual(self.job("d").status, "closed")

    def test_aging_and_retention(self):
        from sqlalchemy import text
        from app.auth_models import User
        from app.favorite_models import Favorite
        from app.models import Vacancy
        self.batch("abcdefghij")
        now = datetime.now(timezone.utc)
        for key in "hij":
            job = self.job(key)
            job.confirmed_at = now - timedelta(days=14 if key == "h" else 30)
            self.session.commit()
        check = lambda code, key: "unknown" if key in "hij" else "active"
        self.reconcile([self.batch("abcdefg")], check, "apply")
        self.assertIsNotNone(self.job("h").hidden_at)
        self.assertEqual(self.job("i").close_reason, "unconfirmed")
        self.assertEqual(self.session.query(Vacancy).filter(Vacancy.visible()).count(), 7)
        self.assertEqual(self.session.scalar(text("select count(*) from vacancy_ranking")), 7)
        for key in "ij":
            job = self.job(key)
            job.closed_at = now - timedelta(days=45)
            self.session.commit()
        user = User(email="test@example.org", password_hash="x")
        self.session.add(user)
        self.session.flush()
        self.session.add(Favorite(user_id=user.id, vacancy_id=job.id))
        self.session.commit()
        self.reconcile([self.batch("abcdefg")], check, "apply", purge=True)
        self.assertIsNone(self.job("i"))
        self.assertIsNone(self.job("j").description)
        self.assertEqual(self.session.query(Favorite).count(), 1)
        self.assertEqual(self.batch("i", query=None).status, "failed")
        self.batch("abcdefghij")
        self.assertEqual(self.job("i").status, "active")
        self.assertEqual(self.job("j").description, "contacts")

    def test_deadline_and_retention_protection(self):
        from app.vacancy_lifecycle import expire_due
        run = self.batch("abcd")
        job = self.job("a")
        job.valid_until = datetime.now(timezone.utc) - timedelta(days=1)
        self.session.commit()
        run = self.batch("bcd")
        expire_due(run, "apply")
        self.assertEqual(self.job("a").close_reason, "expired")
        job.close_reason = "manual"
        job.closed_at -= timedelta(days=46)
        self.session.commit()
        self.reconcile([run], Mock(), "apply", purge=True)
        self.assertEqual(self.job("a").status, "closed")

    def test_failed_cycle_does_not_count_misses(self):
        from app.sync_trudvsem import main
        from app.models import ImportRun
        from app.import_schema import SourceBatch
        self.batch("abcd")
        batch = SourceBatch(source=SOURCE, vacancies=[
            {"external_id": key, "title": "Engineer", "original_url": "https://example.org"}
            for key in "abc"
        ])
        with patch("sys.argv", "sync --query python --query java --lifecycle apply".split()), \
             patch("app.sync_trudvsem._fetch_batch", side_effect=[batch, RuntimeError("timeout")]), \
             patch("app.sync_trudvsem.lookup") as check:
            self.assertEqual(main(), 1)
            check.assert_not_called()
        self.assertIsNone(self.job("d").first_missing_at)
        self.assertEqual(self.session.query(ImportRun).filter_by(search_query="java").one().status, "failed")

    def test_hidden_page_and_admin_filters(self):
        from fastapi import Request
        from app.main import app
        from app import admin, vacancies
        self.enterContext(patch.object(vacancies, "engine", self.engine))
        self.enterContext(patch.object(admin, "engine", self.engine))
        req = Request({"type": "http", "method": "GET", "scheme": "http",
                       "path": "/catalog", "headers": [], "query_string": b"",
                       "server": ("localhost", 8000), "router": app.router, "app": app})
        self.batch("a")
        v = self.job("a")
        v.hidden_at = datetime.now(timezone.utc)
        self.session.commit()
        detail = vacancies.vacancy_detail(req, v.id).body.decode()
        self.assertIn("Актуальность не подтверждена", detail)
        self.assertNotIn("https://example.org/a", detail)
        self.assertNotIn("Engineer", vacancies.vacancy_catalog(req).body.decode())
        self.assertIn("Engineer", admin.admin_vacancies(req, status="hidden").body.decode())
        self.assertIn("Скрыта", admin.admin_page(req).body.decode())
        self.assertIn("python", admin.admin_imports(req).body.decode())

    def test_incomplete_search_never_triggers_cleanup(self):
        from app.import_schema import SourceBatch
        from app.import_vacancies import import_source, start_run
        self.batch("abcd")
        batch = SourceBatch(source=SOURCE, vacancies=[
            {"external_id": "a", "title": "Engineer", "original_url": "https://example.org"},
        ])
        run = import_source(batch, started=start_run(batch, "python"), first_page=True)
        self.assertFalse(run.complete)
        self.assertEqual(run.status, "succeeded")
        check = Mock()
        self.reconcile([run], check, "apply", purge=True)
        check.assert_not_called()
        self.assertIsNone(self.job("d").first_missing_at)

    def test_live_card_clears_previous_miss(self):
        self.batch("abcd")
        self.reconcile([self.batch("abc")], lambda code, key: "missing" if key == "d" else "active", "apply")
        self.assertIsNotNone(self.job("d").first_missing_at)
        self.reconcile([self.batch("abc")], lambda code, key: "active", "apply")
        self.assertIsNone(self.job("d").first_missing_at)

    def test_removed_from_favorites_becomes_eligible_next_day(self):
        from app.auth_models import User
        from app.favorite_models import Favorite
        from app.models import ImportRun
        self.batch("abcd")
        job = self.job("d")
        job.status = "closed"
        job.closed_at = datetime.now(timezone.utc) - timedelta(days=46)
        job.close_reason = "missing"
        user = User(email="test@example.org", password_hash="x")
        self.session.add(user)
        self.session.flush()
        saved = Favorite(user_id=user.id, vacancy_id=job.id)
        self.session.add(saved)
        self.session.commit()
        run = self.batch("abc")
        self.reconcile([run], Mock(), "apply", purge=True)
        self.assertIsNone(self.job("d").description)
        self.session.delete(saved)
        self.session.get(ImportRun, run.id).started_at -= timedelta(days=2)
        self.session.commit()
        self.reconcile([self.batch("abc")], Mock(), "apply", purge=True)
        self.assertIsNone(self.job("d"))

    def test_duplicate_rows_are_accepted_once_without_closing_missing_jobs(self):
        from app.models import Vacancy
        self.batch("abcd")
        run = self.batch("abbc")
        self.assertEqual(run.status, "succeeded")
        self.assertFalse(run.complete)
        self.assertEqual((run.received_count, run.accepted_count, run.rejected_count), (4, 4, 0))
        self.assertEqual(run.lifecycle, {"import_unique": 3, "import_duplicates": 1})
        self.assertEqual(self.session.query(Vacancy).count(), 4)
        check = Mock()
        self.reconcile([run], check, "apply", purge=True)
        check.assert_not_called()
        self.assertIsNone(self.job("d").first_missing_at)

    def test_conflict_and_missing_id_still_fail(self):
        from app.import_schema import SourceBatch
        from app.import_vacancies import import_source, start_run
        row = {"external_id": "a", "title": "Engineer", "original_url": "https://example.org/a"}
        for bad in (dict(row, title="Other"), dict(row, external_id=None)):
            batch = SourceBatch(source=SOURCE, vacancies=[row, bad])
            run = import_source(batch, started=start_run(batch, "python"))
            self.assertEqual(run.status, "partial")
            self.assertEqual(run.rejected_count, 1)
            self.assertFalse(run.complete)
            self.assertEqual(self.job("a").title, "Engineer")
