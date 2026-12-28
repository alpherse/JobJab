import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from statistics import median

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import trudvsem
from app.db import engine
from app.employers import link_vacancy_employer
from app.import_schema import ImportFile, SourceBatch, VacancyInput
from app.models import ImportRun, RemovedVacancy, Source, Vacancy, VacancyQuery
from app.vacancy_lifecycle import confirm, transition


def _validation_message(error: ValidationError) -> str:
    details = error.errors(include_url=False, include_context=False, include_input=False)[0]
    location = ".".join(map(str, details["loc"]))
    return f"{location}: {details['msg']}" if location else details["msg"]


def _save_vacancy(session: Session, run: ImportRun, record: VacancyInput, *,
                  live: bool, managed: bool, mode: str) -> str | None:
    source_id = run.source_id
    vacancy = session.scalar(select(Vacancy).where(
        Vacancy.source_id == source_id, Vacancy.external_id == record.external_id
    ).with_for_update())
    fields = record.model_dump(exclude={"employer", "external_id"}, exclude_unset=True)
    code = record.employer.external_id if record.employer else None
    action = None
    expired = record.valid_until and record.valid_until <= run.started_at
    if vacancy is None:
        if managed:
            removed = session.get(RemovedVacancy, (source_id, record.external_id))
            if removed:
                if not live or run.started_at <= removed.closed_at or record.status == "closed" or expired:
                    raise ValueError("Удалённая вакансия требует свежего подтверждения API")
                session.delete(removed)
        vacancy = Vacancy(source_id=source_id, external_id=record.external_id)
    elif managed:
        if code and vacancy.company_code and code != vacancy.company_code:
            raise ValueError(f"Вакансия {vacancy.id} сменила работодателя, нужна проверка")
        if live and vacancy.last_checked_at and vacancy.last_checked_at > run.started_at:
            raise ValueError("Устаревший ответ API")
        if vacancy.status == "closed" and vacancy.title.casefold() != record.title.casefold():
            raise ValueError(f"Название закрытой вакансии {vacancy.id} изменилось, нужна проверка")
        if not live and (vacancy.status == "closed" or vacancy.last_checked_at):
            return "ignored"
    if vacancy.close_reason == "manual" or managed:
        fields.pop("status", None)
    if managed and not live:
        fields.pop("valid_until", None)
    if managed:
        vacancy.company_code = code or vacancy.company_code
    if live and vacancy.close_reason != "manual":
        if expired or record.status == "closed":
            if vacancy.status == "closed":
                return "ignored"
            vacancy.valid_until = record.valid_until
            action = transition(vacancy, "closed", run.started_at, mode)
        else:
            if vacancy.status == "closed" or vacancy.hidden_at:
                action = "reopened"
            confirm(vacancy, run.started_at)
            vacancy.valid_until = record.valid_until
    for field, value in fields.items():
        setattr(vacancy, field, value)
    if record.employer is not None:
        link_vacancy_employer(session, vacancy, **record.employer.model_dump())
    vacancy.last_seen_at = func.clock_timestamp()
    session.add(vacancy)
    session.flush()
    if live:
        session.execute(insert(VacancyQuery).values(
            vacancy_id=vacancy.id, query=run.search_query, run_id=run.id
        ).on_conflict_do_update(index_elements=["vacancy_id", "query"], set_={"run_id": run.id}))
    return action


def start_run(batch: SourceBatch, query=None) -> tuple[int, int]:
    with Session(engine) as session, session.begin():
        session.execute(
            insert(Source)
            .values(**batch.source.model_dump())
            .on_conflict_do_nothing(constraint="uq_sources_code")
        )
        source_id = session.execute(
            select(Source.id).where(Source.code == batch.source.code)
        ).scalar_one()
        run = ImportRun(source_id=source_id, search_query=query, received_count=len(batch.vacancies))
        session.add(run)
        session.flush()
        return source_id, run.id


def fail_run(run_id, message):
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = session.get(ImportRun, run_id)
        run.status = "failed"
        run.finished_at = func.clock_timestamp()
        run.error_message = message
        return run


def import_source(batch: SourceBatch, *, started=None, mode="report", first_page=False, collection_errors=()) -> ImportRun:
    source_id, run_id = started or start_run(batch)
    try:
        with Session(engine, expire_on_commit=False) as session, session.begin():
            return _import_rows(session, batch, source_id, run_id, mode, first_page, collection_errors)
    except SQLAlchemyError as error:
        return fail_run(run_id, f"Database error ({type(error).__name__}); source changes rolled back")


def _import_rows(session: Session, batch: SourceBatch, source_id: int, run_id: int, mode, first_page, collection_errors=()) -> ImportRun:
    # Imports for the same source must not race between looking up and inserting a vacancy.
    session.execute(select(Source.id).where(Source.id == source_id).with_for_update()).scalar_one()
    run = session.execute(select(ImportRun).where(ImportRun.id == run_id)).scalar_one()
    managed = batch.source.code == "trudvsem"
    live = managed and run.search_query is not None
    run.received_count = len(batch.vacancies) + len(collection_errors)
    run.rejected_count = len(collection_errors)
    first_error = next(iter(collection_errors), None)
    changes = {}
    seen = {}
    if live and not first_page:
        history = session.scalars(select(ImportRun.received_count).where(
            ImportRun.source_id == source_id, ImportRun.search_query == run.search_query,
            ImportRun.complete, ImportRun.id < run.id,
        ).order_by(ImportRun.id.desc()).limit(7)).all()

    for index, raw in enumerate(batch.vacancies, 1):
        try:
            record = VacancyInput.model_validate(raw)
            if live and record.external_id in seen:
                if raw != seen[record.external_id]:
                    raise ValueError(f"Разные данные для одного ID {record.external_id}")
                action = "duplicates"
            else:
                with session.begin_nested():
                    action = _save_vacancy(session, run, record, live=live, managed=managed, mode=mode)
                if live:
                    seen[record.external_id] = raw
        except ValidationError as error:
            reason = _validation_message(error)
        except ValueError as error:
            reason = str(error)
        except (DataError, IntegrityError) as error:
            reason = f"Cannot save vacancy ({type(error).__name__})"
        else:
            if action:
                changes[action] = changes.get(action, 0) + 1
            run.accepted_count += 1
            continue
        run.rejected_count += 1
        if first_error is None:
            first_error = f"Vacancy #{index}: {reason}"

    if live and not first_page and not first_error:
        if not seen or (history and len(seen) < median(history) * 0.7):
            first_error = "Пустая выдача или падение объёма более чем на 30%"
    run.status = "succeeded"
    if first_error:
        run.status = "partial" if run.accepted_count else "failed"
    run.finished_at = func.clock_timestamp()
    # All rows can be valid even when pagination skipped an unknown vacancy.
    run.complete = live and not first_page and run.status == "succeeded" and "duplicates" not in changes
    if live and "duplicates" in changes:
        changes["unique"] = len(seen)
    if changes:
        run.lifecycle = {"import_" + key: value for key, value in changes.items()}
    run.error_message = first_error
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description="Import vacancies from a local JSON file.")
    parser.add_argument("--format", choices=("jobjab", "trudvsem"), default="jobjab")
    parser.add_argument("input", help="Path to the JSON file, or - to read from stdin")
    args = parser.parse_args()
    try:
        content = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        payload = json.loads(content, parse_float=Decimal)
        if args.format == "trudvsem":
            import_file = trudvsem.parse_response(payload)
        else:
            import_file = ImportFile.model_validate(payload)
    except ValidationError as error:
        print(_validation_message(error), file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"Cannot read import file: {error}", file=sys.stderr)
        return 2

    exit_code = 0
    for batch in import_file.sources:
        try:
            run = import_source(batch)
        except SQLAlchemyError as error:
            print(f"{batch.source.code}: database error ({type(error).__name__})", file=sys.stderr)
            exit_code = 1
            continue
        print(
            f"{batch.source.code}: {run.status}, run={run.id}, "
            f"received={run.received_count}, accepted={run.accepted_count}, rejected={run.rejected_count}"
        )
        if run.error_message:
            print(run.error_message, file=sys.stderr)
        if run.status != "succeeded":
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
