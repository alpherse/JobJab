"""Import Yandex Jobs into JobJab via the standard source importer."""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from app.import_schema import ImportFile, SourceBatch
from app.yandex import Client, LIST, SOURCE, catalog, parse, progress, vacancy


def snapshot_rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for raw, url, text, tags, posted, error in db.execute(
            "SELECT catalog_json, final_url, description, tags, date_posted, error "
            "FROM vacancies WHERE current=1 ORDER BY id"
        ):
            item = json.loads(raw)
            if error or not text:
                yield item["id"], None, error or "Нет описания"
            else:
                yield item["id"], vacancy(item, url, text, tags, posted, snapshot=True), None


def live_rows(client):
    progress("загружаю каталог")
    items = catalog(client)
    shared = {}
    progress(f"обход карточек — 0/{len(items)}")
    for index, item in enumerate(items, 1):
        url = item.get("redirect_url") or LIST + "/" + item["publication_slug_url"]
        try:
            if url not in shared:
                shared[url] = parse(item, *client(url), client)
            row = vacancy(item, *shared[url])
        except HTTPError as exc:
            if exc.code in (403, 429, 503):
                raise
            yield item["id"], None, f"HTTP {exc.code}"
        except (ValueError, KeyError, OSError, HTTPException) as exc:
            yield item["id"], None, str(exc)
        else:
            yield item["id"], row, None
        if index % 5 == 0 or index == len(items):
            progress(f"обработано карточек — {index}/{len(items)}")


def collect(rows):
    batch = SourceBatch(source=SOURCE, vacancies=[])
    errors = []
    for ident, row, error in rows:
        if error:
            message = f"Яндекс #{ident}: {error}"
            print(message, file=sys.stderr)
            errors.append(message)
        else:
            batch.vacancies.append(row)
    if not batch.vacancies:
        raise ValueError("Нет пригодных карточек")
    return batch, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, help="Снимок jobs.sqlite вместо запроса к сайту")
    parser.add_argument("--dry-run", action="store_true", help="Проверка без записи в PostgreSQL")
    parser.add_argument("--export", type=Path, help="Сохранить JSON вместо записи в PostgreSQL")
    args = parser.parse_args()
    started = None
    if not args.dry_run and not args.export:
        progress("подключаюсь к PostgreSQL")
        from app.import_vacancies import fail_run, import_source, start_run
        started = start_run(SourceBatch(source=SOURCE, vacancies=[]))
        progress(f"запуск №{started[1]}")
    try:
        rows = snapshot_rows(args.sqlite) if args.sqlite else live_rows(Client())
        batch, errors = collect(rows)
    except (OSError, HTTPException, sqlite3.Error, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
        if started:
            fail_run(started[1], str(exc))
        print(f"Яндекс: {exc}", file=sys.stderr)
        return 2
    print(f"Яндекс: собрано {len(batch.vacancies)}, ошибок {len(errors)}", flush=True)
    if args.export:
        with args.export.open("x", encoding="utf-8") as file:
            file.write(ImportFile(sources=[batch]).model_dump_json())
    if started:
        progress("сохраняю вакансии в PostgreSQL")
        run = import_source(batch, started=started, collection_errors=errors)
        print(f"run={run.id}, {run.status}, accepted={run.accepted_count}, rejected={run.rejected_count}")
        return int(run.status != "succeeded")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
