from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Employer, Source, Vacancy


router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
PAGE_SIZE = 12

WORK_FORMATS = {
    "remote": "Удалённо",
    "hybrid": "Гибрид",
    "onsite": "В офисе",
}
EXPERIENCE_LEVELS = {
    "intern": "Стажировка",
    "junior": "Junior",
    "middle": "Middle",
    "senior": "Senior",
    "lead": "Lead",
}
VACANCY_STATUSES = {
    "active": "Открыта",
    "closed": "Закрыта",
    "unknown": "Статус не подтверждён",
}


def _money(value: Decimal) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".").replace(",", "\u00a0").replace(".", ",")


def _salary(minimum: Decimal | None, maximum: Decimal | None, currency: str | None) -> str:
    if minimum is not None and maximum is not None:
        amount = _money(minimum) if minimum == maximum else f"{_money(minimum)}–{_money(maximum)}"
    elif minimum is not None:
        amount = f"от {_money(minimum)}"
    elif maximum is not None:
        amount = f"до {_money(maximum)}"
    else:
        return "Не указана"
    return f"{amount} {currency}" if currency else f"{amount} (валюта не указана)"


def _published_date(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%d.%m.%Y")


def _original_link(value: str) -> str | None:
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    return value if url.scheme in {"http", "https"} and url.hostname else None


templates.env.filters["salary"] = _salary
templates.env.filters["published_date"] = _published_date
templates.env.globals.update(
    work_formats=WORK_FORMATS,
    experience_levels=EXPERIENCE_LEVELS,
    vacancy_statuses=VACANCY_STATUSES,
)


def _vacancy_rows():
    return (
        select(Vacancy, Source.name.label("source_name"), Employer.name.label("company_name"))
        .join(Source, Vacancy.source_id == Source.id)
        .outerjoin(Employer, Vacancy.employer_id == Employer.id)
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    visible = Vacancy.status != "closed"
    unavailable = False
    try:
        with Session(engine) as session:
            rows = session.execute(
                _vacancy_rows().where(visible)
                .order_by(Vacancy.published_at.desc().nulls_last(), Vacancy.id.desc())
                .limit(5)
            ).all()
            regions = session.scalars(
                select(Vacancy.region).where(visible, Vacancy.region != "")
                .distinct().order_by(Vacancy.region)
            ).all()
    except SQLAlchemyError:
        rows, regions = [], []
        unavailable = True
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={"rows": rows, "regions": regions, "unavailable": unavailable},
    )


@router.get("/account", response_class=HTMLResponse)
def account(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="account.html", context={})


@router.get("/catalog", response_class=HTMLResponse)
def vacancy_catalog(
    request: Request,
    q: Annotated[str, Query(max_length=150)] = "",
    region: Annotated[str, Query(max_length=150)] = "",
    work_format: Annotated[str, Query(max_length=32)] = "",
    published_from: Annotated[str, Query(max_length=10)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
) -> HTMLResponse:
    q, region, work_format = q.strip(), region.strip(), work_format.strip()
    visible = Vacancy.status != "closed"
    filters = [visible]
    if q:
        filters.append(Vacancy.title.icontains(q, autoescape=True))
    if region:
        filters.append(Vacancy.region == region)
    if work_format:
        filters.append(Vacancy.work_format == work_format)
    date_error = False
    if published_from:
        try:
            day = date.fromisoformat(published_from)
        except ValueError:
            date_error = True
        else:
            start = datetime.combine(day, time.min, tzinfo=timezone.utc)
            filters.append(Vacancy.published_at >= start)

    with Session(engine) as session:
        total = session.scalar(select(func.count()).select_from(Vacancy).where(*filters)) or 0
        last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, last_page)
        rows = session.execute(
            _vacancy_rows()
            .where(*filters)
            .order_by(Vacancy.published_at.desc().nulls_last(), Vacancy.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).all()
        regions = session.scalars(
            select(Vacancy.region)
            .where(visible, Vacancy.region.is_not(None), Vacancy.region != "")
            .distinct()
            .order_by(Vacancy.region)
        ).all()
        formats = session.scalars(
            select(Vacancy.work_format)
            .where(visible, Vacancy.work_format.is_not(None), Vacancy.work_format != "")
            .distinct()
            .order_by(Vacancy.work_format)
        ).all()

    return templates.TemplateResponse(
        request=request,
        name="vacancies.html",
        context={
            "rows": rows,
            "total": total,
            "page": page,
            "last_page": last_page,
            "regions": regions,
            "formats": formats,
            "q": q,
            "region": region,
            "work_format": work_format,
            "published_from": published_from,
            "date_error": date_error,
        },
        status_code=422 if date_error else 200,
    )


@router.get("/vacancies/{vacancy_id}", response_class=HTMLResponse)
def vacancy_detail(request: Request, vacancy_id: int) -> HTMLResponse:
    # Keep out-of-range path parameters out of PostgreSQL's bigint comparison.
    row = None
    if 0 < vacancy_id <= 2**63 - 1:
        with Session(engine) as session:
            row = session.execute(_vacancy_rows().where(Vacancy.id == vacancy_id)).one_or_none()

    back_url = request.url_for("vacancy_catalog").replace(query=request.url.query)
    if row is None:
        return templates.TemplateResponse(
            request=request,
            name="vacancy_not_found.html",
            context={"back_url": back_url},
            status_code=404,
        )
    vacancy, source_name, company_name = row
    return templates.TemplateResponse(
        request=request,
        name="vacancy.html",
        context={
            "vacancy": vacancy,
            "source_name": source_name,
            "company_name": company_name,
            "original_url": _original_link(vacancy.original_url),
            "back_url": back_url,
        },
    )
