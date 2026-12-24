"""Synchronize vacancies from the public Trudvsem API."""

import argparse
import json
import sys
from decimal import Decimal
from http.client import HTTPException
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.trudvsem import parse_response


API_URL = "http://opendata.trudvsem.ru/api/v1/vacancies"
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


def _fetch_batch(query: str, max_pages: int, *, page_size=PAGE_SIZE, timeout=60, first_page=False):
    batch = None
    seen_pages = set()
    for offset in range(max_pages):
        try:
            payload = _request_page(query, offset, page_size, timeout)
            page, = parse_response(payload).sources
        except (OSError, HTTPException, ValueError) as error:
            raise RuntimeError(f"Страница {offset + 1}: {error}") from error

        # A repeated page usually means the API ignored the requested offset.
        ids = frozenset(
            record["external_id"] for record in page.vacancies
            if isinstance(record, dict) and isinstance(record.get("external_id"), str)
        )
        if ids and ids in seen_pages:
            raise RuntimeError(f"Страница {offset + 1}: API повторил набор вакансий")
        seen_pages.add(ids)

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

        print(f"Страница {offset + 1}: получено {len(batch.vacancies)} из {total if total is not None else '?'}",
              file=sys.stderr)
        if first_page and page.vacancies:
            if len(page.vacancies) > page_size:
                raise RuntimeError("API превысил запрошенный размер страницы")
            return batch
        if total is not None and len(batch.vacancies) >= total:
            return batch
        if not page.vacancies:
            if total is not None:
                raise RuntimeError("API вернул пустую страницу до конца выдачи")
            return batch
        if total is None and len(page.vacancies) < page_size:
            return batch

    raise RuntimeError(f"Достигнут лимит страниц ({max_pages}). Уточни запрос или увеличь --max-pages.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Синхронизация вакансий «Работы России»")
    parser.add_argument("--query", required=True, help="Поисковая фраза")
    parser.add_argument("--max-pages", type=int, default=20, help="Лимит страниц (по умолчанию 20)")
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE, help="Вакансий на страницу (1–100)")
    parser.add_argument("--timeout", type=int, default=60, help="Сетевой тайм-аут в секундах")
    parser.add_argument("--first-page", action="store_true", help="Импортировать только первую страницу")
    parser.add_argument("--dry-run", action="store_true", help="Получить ответ без записи в базу")
    args = parser.parse_args()
    if not 1 <= args.page_size <= PAGE_SIZE or args.timeout < 1:
        parser.error("Размер страницы 1–100, тайм-аут от 1 секунды")
    query = args.query.strip()
    if not query or args.max_pages < 1:
        parser.error("Нужны непустая поисковая фраза и положительное число страниц")

    try:
        batch = _fetch_batch(query, args.max_pages, page_size=args.page_size,
                             timeout=args.timeout, first_page=args.first_page)
    except RuntimeError as error:
        print(f"Синхронизация прервана до записи в базу. {error}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"Получено вакансий: {len(batch.vacancies)}. База не изменена.")
        return 0

    from sqlalchemy.exc import SQLAlchemyError

    from app.import_vacancies import import_source


    try:
        run = import_source(batch)
    except SQLAlchemyError as error:
        print(f"Ошибка базы данных ({type(error).__name__})", file=sys.stderr)
        return 1

    print(
        f"trudvsem: {run.status}, run={run.id}, "
        f"received={run.received_count}, accepted={run.accepted_count}, rejected={run.rejected_count}"
    )
    if run.error_message:
        print(run.error_message, file=sys.stderr)
    return 0 if run.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
