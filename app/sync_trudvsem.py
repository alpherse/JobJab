"""Synchronize vacancies from the public Trudvsem API."""

import argparse
import json
import sys
from decimal import Decimal
from functools import partial
from http.client import HTTPException
from itertools import count
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.trudvsem import API_URL, SOURCE, lookup, parse_response


PAGE_SIZE = 100
RETRYABLE_STATUSES = {500, 502, 503, 504}


def _request_page(query: str, offset: int, page_size: int, timeout: int) -> dict:
    parameters = urlencode({"text": query, "offset": offset, "limit": page_size})
    request = Request(f"{API_URL}?{parameters}", headers={"Accept": "application/json"})
    for delay in (1, 2, None):
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response, parse_float=Decimal)
        except HTTPError as error:
            error.close()
            if delay is None or error.code not in RETRYABLE_STATUSES:
                raise
        except (URLError, OSError, HTTPException):
            if delay is None:
                raise
        print(f"Страница {offset + 1}: повтор через {delay} с", file=sys.stderr)
        sleep(delay)


def _page_rows(page):
    return {
        row["external_id"].strip(): row for row in page.vacancies
        if isinstance(row, dict) and isinstance(row.get("external_id"), str) and row["external_id"].strip()
    }


def _retry_overlap(query, offset, page_size, timeout, page, rows, seen, meta):
    # Keep the original data unless the retry fills the gap without losing any new ID.
    print(f"Страница {offset + 1}: повтор ID, перечитываю страницу", file=sys.stderr)
    try:
        payload = _request_page(query, offset, page_size, timeout)
        retry, = parse_response(payload).sources
    except (OSError, HTTPException, ValueError) as error:
        print(f"Повторный запрос не удался: {error}", file=sys.stderr)
        return page, rows
    fresh = _page_rows(retry)
    if (len(fresh) == len(retry.vacancies) == len(page.vacancies)
            and fresh.keys().isdisjoint(seen) and rows.keys() - seen.keys() <= fresh.keys()
            and payload.get("meta") == meta):
        return retry, fresh
    return page, rows


def _fetch_batch(query: str, *, page_size=PAGE_SIZE, timeout=60, first_page=False):
    batch = None
    seen_pages = set()
    seen_rows = {}
    expected = None
    for offset in count():
        try:
            payload = _request_page(query, offset, page_size, timeout)
            page, = parse_response(payload).sources
        except (OSError, HTTPException, ValueError) as error:
            raise RuntimeError(f"Страница {offset + 1}: {error}") from error

        # A repeated page usually means the API ignored the requested offset.
        rows = _page_rows(page)
        ids = frozenset(rows)
        if page.vacancies and not ids:
            raise RuntimeError(f"Страница {offset + 1}: нет идентификаторов вакансий")
        if ids and ids in seen_pages:
            raise RuntimeError(f"Страница {offset + 1}: API повторил набор вакансий")
        overlap = ids.intersection(seen_rows)
        # Never mask missing IDs or conflicting versions of the same vacancy.
        if (not first_page and overlap and len(ids) == len(page.vacancies)
                and all(rows[key] == seen_rows[key] for key in overlap)):
            page, rows = _retry_overlap(query, offset, page_size, timeout, page, rows, seen_rows, payload.get("meta"))
        seen_pages.add(frozenset(rows))
        seen_rows.update(rows)

        if batch is None:
            batch = page
        else:
            batch.vacancies.extend(page.vacancies)

        meta = payload.get("meta")
        reported_total = meta.get("total") if isinstance(meta, dict) else None
        total = None
        if isinstance(reported_total, int) or (
            isinstance(reported_total, str) and reported_total.isdecimal()
        ):
            total = int(reported_total)

        if not first_page and total is not None:
            if expected is not None and total != expected:
                raise RuntimeError("Объём выдачи изменился во время загрузки")
            expected = total
        if expected is not None and total is None:
            raise RuntimeError("API перестал передавать общий размер выдачи")
        print(f"Страница {offset + 1}: получено {len(batch.vacancies)} из {total if total is not None else '?'}",
              file=sys.stderr)
        if first_page and page.vacancies:
            if len(page.vacancies) > page_size:
                raise RuntimeError("API превысил запрошенный размер страницы")
            return batch
        if total is not None and len(batch.vacancies) > total:
            raise RuntimeError("API вернул больше вакансий, чем заявлено")
        if total is not None and len(batch.vacancies) == total:
            return batch
        if not page.vacancies:
            if total is not None:
                raise RuntimeError("API вернул пустую страницу до конца выдачи")
            return batch
        if total is None and len(page.vacancies) < page_size:
            return batch


def main() -> int:
    parser = argparse.ArgumentParser(description="Синхронизация вакансий «Работы России»")
    parser.add_argument("--query", required=True, action="append", help="Поисковая фраза")
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE, help="Вакансий на страницу (1–100)")
    parser.add_argument("--timeout", type=int, default=60, help="Сетевой тайм-аут в секундах")
    parser.add_argument("--first-page", action="store_true", help="Импортировать только первую страницу")
    parser.add_argument("--dry-run", action="store_true", help="Получить ответ без записи в базу")
    parser.add_argument("--lifecycle", choices=("report", "hide", "apply"), default="report")
    parser.add_argument("--purge", action="store_true", help="Очистка после 45 дней архива")
    args = parser.parse_args()
    if args.purge and (args.lifecycle != "apply" or args.first_page or args.dry_run):
        parser.error("Очистка требует полного импорта с --lifecycle apply")
    if not 1 <= args.page_size <= PAGE_SIZE or args.timeout < 1:
        parser.error("Размер страницы 1–100, тайм-аут от 1 секунды")
    queries = list(dict.fromkeys(q.strip() for q in args.query))
    if not all(queries):
        parser.error("Нужна непустая поисковая фраза")
    if args.dry_run:
        try:
            for query in queries:
                batch = _fetch_batch(query, page_size=args.page_size,
                                     timeout=args.timeout, first_page=args.first_page)
                print(f"Получено вакансий: {len(batch.vacancies)}. База не изменена.")
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 2
        return 0

    from sqlalchemy.exc import SQLAlchemyError
    from app.import_schema import SourceBatch
    from app.import_vacancies import fail_run, import_source, start_run
    from app.vacancy_lifecycle import expire_due, reconcile

    runs = []
    for query in queries:
        print(f"Запрос: {query}", file=sys.stderr)
        try:
            started = start_run(SourceBatch(source=SOURCE, vacancies=[]), query)
            try:
                batch = _fetch_batch(query, page_size=args.page_size,
                                     timeout=args.timeout, first_page=args.first_page)
            except RuntimeError as error:
                run = fail_run(started[1], str(error))
            else:
                run = import_source(batch, started=started, mode=args.lifecycle, first_page=args.first_page)
        except SQLAlchemyError as error:
            print(f"Ошибка базы данных ({type(error).__name__})", file=sys.stderr)
            continue
        runs.append(run)
        print(f"trudvsem: {run.status}, run={run.id}, received={run.received_count}, "
              f"accepted={run.accepted_count}, rejected={run.rejected_count}")
        if run.lifecycle and "import_duplicates" in run.lifecycle:
            print(f"trudvsem: unique={run.lifecycle['import_unique']}, "
                  f"duplicates={run.lifecycle['import_duplicates']}. Сверка пропусков за цикл пропущена.",
                  file=sys.stderr)
        if run.error_message:
            print(run.error_message, file=sys.stderr)

    if runs and not args.first_page:
        expire_due(runs[-1], args.lifecycle)
    if len(runs) != len(queries) or any(r.status != "succeeded" for r in runs):
        return 1
    if not args.first_page and all(run.complete for run in runs):
        result = reconcile(runs, partial(lookup, timeout=args.timeout), args.lifecycle, args.purge)
        if result is False:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
