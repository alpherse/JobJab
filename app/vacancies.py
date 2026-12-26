from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, with_expression

from app.db import engine
from app.employer_logos import SOURCE_LOGOS, employer_logo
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
FILTER_COLUMNS = {
    "region": Vacancy.region,
    "schedule": Vacancy.schedule,
    "hours_per_day": Vacancy.hours_per_day,
    "experience_level": Vacancy.experience_level,
    "work_format": Vacancy.work_format,
    "employment_type": Vacancy.employment_type,
    "specialization": Vacancy.specialization,
    "education": Vacancy.education,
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
    employer_logo=employer_logo,
    source_logos=SOURCE_LOGOS,
    work_formats=WORK_FORMATS,
    experience_levels=EXPERIENCE_LEVELS,
    vacancy_statuses=VACANCY_STATUSES,
)


def _vacancy_rows():
    return (
        select(Vacancy, Source.name.label("source_name"), Employer.name.label("company_name"))
        .options(
            with_expression(Vacancy.source_code, Source.code),
            with_expression(Vacancy.employer_domain, Employer.official_domain),
        )
        .join(Source, Vacancy.source_id == Source.id)
        .outerjoin(Employer, Vacancy.employer_id == Employer.id)
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="home.html", context={})


@router.get("/catalog", response_class=HTMLResponse)
def vacancy_catalog(
    request: Request,
    q: Annotated[str, Query(max_length=150)] = "",
    region: Annotated[str, Query(max_length=150)] = "",
    work_format: Annotated[str, Query(max_length=32)] = "",
    schedule: Annotated[str, Query(max_length=255)] = "",
    hours_per_day: Annotated[int | None, Query(ge=1, le=24)] = None,
    experience_level: Annotated[str, Query(max_length=32)] = "",
    salary_min: Annotated[int | None, Query(ge=0, le=999999999999)] = None,
    salary_max: Annotated[int | None, Query(ge=0, le=999999999999)] = None,
    employment_type: Annotated[str, Query(max_length=255)] = "",
    specialization: Annotated[str, Query(max_length=255)] = "",
    exclude: Annotated[str, Query(max_length=300)] = "",
    education: Annotated[str, Query(max_length=255)] = "",
    published_from: Annotated[str, Query(max_length=10)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    sort: str = "newest",
) -> HTMLResponse:
    q, region, work_format = q.strip(), region.strip(), work_format.strip()
    visible = Vacancy.visible()
    filters = [visible]
    if q:
        filters.append(Vacancy.title.icontains(q, autoescape=True))
    selected = {
        "region": region, "schedule": schedule, "hours_per_day": hours_per_day,
        "experience_level": experience_level, "work_format": work_format,
        "employment_type": employment_type, "specialization": specialization,
        "education": education,
    }
    for key, value in selected.items():
        if value:
            filters.append(FILTER_COLUMNS[key] == value)

    # Include advertised RUB ranges that overlap the requested range.
    if salary_min is not None or salary_max is not None:
        filters.append(Vacancy.salary_currency == "RUB")
    if salary_min is not None:
        filters.append(func.coalesce(Vacancy.salary_max, Vacancy.salary_min) >= salary_min)
    if salary_max is not None:
        filters.append(func.coalesce(Vacancy.salary_min, Vacancy.salary_max) <= salary_max)
    for term in {word.strip() for word in exclude.split(",") if word.strip()}:
        filters.append(~Vacancy.title.icontains(term, autoescape=True))
        filters.append(~func.coalesce(Vacancy.description, "").icontains(term, autoescape=True))

    selected.update(salary_min=salary_min, salary_max=salary_max, exclude=exclude.strip())
    extra_filters = {
        key: value for key, value in selected.items()
        if key not in ("region", "work_format") and value not in (None, "")
    }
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
        ordering = {
            "newest": Vacancy.published_at.desc().nulls_last(),
            "oldest": Vacancy.published_at.asc().nulls_last(),
            "title": func.lower(Vacancy.title),
        }
        rows = session.execute(
            _vacancy_rows()
            .where(*filters)
            .order_by(ordering.get(sort, ordering["newest"]), Vacancy.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).all()
        # Collect options from all open vacancies, independent of the current search.
        values = session.execute(select(*(
            func.array_agg(column.distinct()).label(key)
            for key, column in FILTER_COLUMNS.items()
        )).where(visible)).mappings().one()
        options = {
            key: sorted(value for value in items or [] if value)
            for key, items in values.items()
        }
        for key in FILTER_COLUMNS:
            if selected[key] and selected[key] not in options[key]:
                options[key].append(selected[key])

    return templates.TemplateResponse(
        request=request,
        name="vacancies.html",
        context={
            "rows": rows,
            "total": total,
            "page": page,
            "sort": sort,
            "last_page": last_page,
            "options": options,
            "selected": selected,
            "extra_filters": extra_filters,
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
