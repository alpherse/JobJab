import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import trudvsem
from app.db import engine
from app.employers import link_vacancy_employer
from app.import_schema import ImportFile, SourceBatch, VacancyInput
from app.models import ImportRun, Source, Vacancy


def _validation_message(error: ValidationError) -> str:
    details = error.errors(include_url=False, include_context=False, include_input=False)[0]
    location = ".".join(map(str, details["loc"]))
    return f"{location}: {details['msg']}" if location else details["msg"]


def _save_vacancy(session: Session, source_id: int, record: VacancyInput) -> None:
    vacancy = session.scalar(
        select(Vacancy).where(Vacancy.source_id == source_id, Vacancy.external_id == record.external_id)
    )
    fields = record.model_dump(exclude={"employer", "external_id"}, exclude_unset=True)
    if vacancy is None:
        vacancy = Vacancy(source_id=source_id, external_id=record.external_id)
    for field, value in fields.items():
        setattr(vacancy, field, value)
    if record.employer is not None:
        link_vacancy_employer(session, vacancy, **record.employer.model_dump())
    vacancy.last_seen_at = func.clock_timestamp()
    session.add(vacancy)
    session.flush()


def _start_run(batch: SourceBatch) -> tuple[int, int]:
    with Session(engine) as session, session.begin():
        session.execute(
            insert(Source)
            .values(**batch.source.model_dump())
            .on_conflict_do_nothing(constraint="uq_sources_code")
        )
        source_id = session.execute(
            select(Source.id).where(Source.code == batch.source.code)
        ).scalar_one()
        run = ImportRun(source_id=source_id, received_count=len(batch.vacancies))
        session.add(run)
        session.flush()
        return source_id, run.id


def import_source(batch: SourceBatch) -> ImportRun:
    source_id, run_id = _start_run(batch)
    try:
        with Session(engine, expire_on_commit=False) as session, session.begin():
            return _import_rows(session, batch, source_id, run_id)
    except SQLAlchemyError as error:
        with Session(engine, expire_on_commit=False) as session, session.begin():
            run = session.execute(select(ImportRun).where(ImportRun.id == run_id)).scalar_one()
            run.status = "failed"
            run.finished_at = func.clock_timestamp()
            run.error_message = f"Database error ({type(error).__name__}); source changes rolled back"
            return run


def _import_rows(session: Session, batch: SourceBatch, source_id: int, run_id: int) -> ImportRun:
    # Imports for the same source must not race between looking up and inserting a vacancy.
    session.execute(select(Source.id).where(Source.id == source_id).with_for_update()).scalar_one()
    run = session.execute(select(ImportRun).where(ImportRun.id == run_id)).scalar_one()
    first_error = None
    for index, raw in enumerate(batch.vacancies, 1):
        try:
            record = VacancyInput.model_validate(raw)
            with session.begin_nested():
                _save_vacancy(session, source_id, record)
        except ValidationError as error:
            reason = _validation_message(error)
        except (ValueError, DataError, IntegrityError) as error:
            reason = f"Cannot save vacancy ({type(error).__name__})"
        else:
            run.accepted_count += 1
            continue
        run.rejected_count += 1
        if first_error is None:
            first_error = f"Vacancy #{index}: {reason}"

    run.status = "succeeded"
    if run.rejected_count:
        run.status = "partial" if run.accepted_count else "failed"
    run.finished_at = func.clock_timestamp()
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
