"""Authenticated vacancy comparison; selections are stored by the browser."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from app.auth import require_user
from app.comparison_pdf import build_report
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Vacancy
from app.vacancies import (
    EXPERIENCE_LEVELS,
    VACANCY_STATUSES,
    WORK_FORMATS,
    _original_link,
    _published_date,
    _salary,
    _vacancy_rows,
    templates,
)


router = APIRouter(include_in_schema=False)
MAX_COMPARE = 4
MAX_VACANCY_ID = 2**63 - 1


@router.get("/compare", response_class=HTMLResponse)
def vacancy_comparison(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="compare.html",
        context={"max_compare": MAX_COMPARE},
    )


@router.get("/api/compare", dependencies=[Depends(require_user)])
def comparison_data(
    request: Request,
    ids: Annotated[list[str], Query(max_length=MAX_COMPARE)] = [],
) -> dict:
    # IDs stay strings in JavaScript: PostgreSQL bigint can exceed JS's safe integer range.
    if any(
        not value.isascii()
        or not value.isdecimal()
        or len(value) > 19
        or not 0 < int(value) <= MAX_VACANCY_ID
        for value in ids
    ):
        raise HTTPException(status_code=422, detail="Invalid vacancy ID")

    vacancy_ids = list(dict.fromkeys(int(value) for value in ids))
    if not vacancy_ids:
        return {"vacancies": [], "missing_ids": []}

    with Session(engine) as session:
        rows = session.execute(
            _vacancy_rows().where(
                Vacancy.id.in_(vacancy_ids), Vacancy.visible()
            )
        ).all()
        by_id = {}
        for vacancy, source_name, company_name in rows:
            by_id[vacancy.id] = {
                "id": str(vacancy.id),
                "title": vacancy.title,
                "company": company_name or vacancy.employer_name or "Не указан",
                "salary": _salary(vacancy.salary_min, vacancy.salary_max, vacancy.salary_currency),
                "region": vacancy.region or "Не указан",
                "work_format": WORK_FORMATS.get(vacancy.work_format, vacancy.work_format) or "Не указан",
                "experience_level": EXPERIENCE_LEVELS.get(vacancy.experience_level, vacancy.experience_level) or "Не указан",
                "source": source_name,
                "published_at": _published_date(vacancy.published_at) if vacancy.published_at else "Не указана",
                "status": VACANCY_STATUSES.get(vacancy.status, vacancy.status),
                "detail_url": str(request.url_for("vacancy_detail", vacancy_id=vacancy.id)),
                "original_url": _original_link(vacancy.original_url),
            }

    # SQL IN does not guarantee order. Preserve the user's selection order.
    return {
        "vacancies": [by_id[value] for value in vacancy_ids if value in by_id],
        "missing_ids": [str(value) for value in vacancy_ids if value not in by_id],
    }


@router.get("/api/compare/pdf", dependencies=[Depends(require_user)], response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def comparison_pdf(
    request: Request,
    ids: Annotated[list[str], Query(min_length=2, max_length=MAX_COMPARE)],
    differences: bool = False,
) -> Response:
    result = comparison_data(request, ids)
    vacancies = result["vacancies"]
    if result["missing_ids"]:
        raise HTTPException(409, "Vacancies changed, reload comparison")
    if len(vacancies) != len(ids):
        raise HTTPException(422, "Select distinct vacancies")
    return Response(
        build_report(vacancies, differences),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="JobJab-comparison.pdf"',
                 "Cache-Control": "no-store"},
    )
