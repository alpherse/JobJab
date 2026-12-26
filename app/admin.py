"""Administrator-only statistics, vacancy status management and import history."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.auth import read_form, require_admin, verify_csrf
from app.auth_models import User
from app.audit import record
from app.db import engine
from app.models import Employer, ImportRun, Source, Vacancy
from app.vacancies import VACANCY_STATUSES, _vacancy_rows, templates

router = APIRouter(prefix='/admin', dependencies=[Depends(require_admin)], include_in_schema=False)
PAGE_SIZE = 25
FILTER_STATUSES = {**VACANCY_STATUSES, 'hidden': 'Скрыта'}
ACTION_LABELS = {
    'import_duplicates': 'Повторных строк', 'import_unique': 'Уникальных принятых ID',
    'pending': 'Ждут повторной проверки', 'import_reopened': 'Восстановлено',
    'import_ignored': 'Пропущено', 'import_expired': 'Истёк срок по данным импорта',
    'import_source': 'Закрыто по данным импорта', 'mode': 'Режим',
    'confirmed': 'Подтверждено', 'missing': 'Повторный 404', 'unknown': 'Нет подтверждения',
    'hide': 'Скрытие', 'unconfirmed': 'Архив по возрасту', 'source': 'Закрыто источником',
    'expired': 'Срок истёк', 'delete': 'Удаление', 'shorten': 'Сокращение карточки',
    'retention': 'Очистка', 'paused': 'Проверка приостановлена',
}
IMPORT_STATUSES = {'running': 'В процессе', 'succeeded': 'Успешно', 'partial': 'Частично', 'failed': 'Ошибка'}


def count(db, model):
    return db.scalar(select(func.count()).select_from(model)) or 0


@router.get('')
def admin_page(request: Request):
    with Session(engine) as db:
        stats = [('Пользователи', count(db, User)), ('Вакансии', count(db, Vacancy)),
                 ('Работодатели', count(db, Employer)), ('Источники', count(db, Source)),
                 ('Запуски импорта', count(db, ImportRun))]
        display_status = case((Vacancy.hidden_at.is_not(None), 'hidden'), else_=Vacancy.status)
        counts = dict(db.execute(select(display_status, func.count()).group_by(display_status)).all())
    return templates.TemplateResponse(request=request, name='admin.html', context={'stats': stats, 'counts': counts, 'filter_statuses': FILTER_STATUSES})


@router.get('/vacancies')
def admin_vacancies(request: Request, q: Annotated[str, Query(max_length=150)] = '',
                    status: Annotated[str, Query(max_length=16)] = '',
                    page: Annotated[int, Query(ge=1)] = 1):
    if status and status not in FILTER_STATUSES:
        raise HTTPException(422, 'Invalid vacancy status')
    filters = []
    q = q.strip()
    if q:
        filters.append(Vacancy.title.icontains(q, autoescape=True))
    if status == 'hidden':
        filters.append(Vacancy.hidden_at.is_not(None))
    elif status:
        filters.extend([Vacancy.status == status, Vacancy.hidden_at.is_(None)])
    with Session(engine) as db:
        total = db.scalar(select(func.count()).select_from(Vacancy).where(*filters)) or 0
        last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, last_page)
        rows = db.execute(_vacancy_rows().where(*filters).order_by(Vacancy.id.desc())
                          .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    return templates.TemplateResponse(request=request, name='admin_vacancies.html', context={
        'rows': rows, 'q': q, 'filter_statuses': FILTER_STATUSES, 'status': status, 'page': page, 'last_page': last_page, 'total': total})


@router.post('/vacancies/{vacancy_id}/status')
def admin_vacancy_status(admin: Annotated[User, Depends(require_admin)], request: Request, vacancy_id: int, form: Annotated[dict, Depends(read_form)]):
    verify_csrf(request, form.get('csrf_token', ''), authenticated=True)
    status = form.get('status')
    if status not in VACANCY_STATUSES:
        raise HTTPException(422, 'Invalid vacancy status')
    if not 0 < vacancy_id <= 2**63 - 1:
        raise HTTPException(404, 'Vacancy not found')
    with Session(engine) as db:
        vacancy = db.get(Vacancy, vacancy_id, with_for_update=True)
        if vacancy is None:
            raise HTTPException(404, 'Vacancy not found')
        if vacancy.status != status or vacancy.hidden_at or (status == "closed" and vacancy.close_reason != "manual"):
            record(db, admin.id, f"vacancy.{vacancy.status}.{status}", vacancy_id)
            vacancy.status = status
            vacancy.close_reason = "manual" if status == "closed" else None
            vacancy.closed_at = func.clock_timestamp() if status == "closed" else None
            vacancy.hidden_at = vacancy.first_missing_at = None
            vacancy.last_checked_at = vacancy.tracking_since = func.clock_timestamp()
            vacancy.confirmed_at = None
        db.commit()
    return RedirectResponse('/admin/vacancies', status_code=303)


@router.get('/imports')
def admin_imports(request: Request, status: Annotated[str, Query(max_length=16)] = '',
                  page: Annotated[int, Query(ge=1)] = 1):
    if status and status not in IMPORT_STATUSES:
        raise HTTPException(422, 'Invalid import status')
    filters = [ImportRun.status == status] if status else []
    with Session(engine) as db:
        total = db.scalar(select(func.count()).select_from(ImportRun).where(*filters)) or 0
        last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, last_page)
        rows = db.execute(select(ImportRun, Source.name).join(Source, ImportRun.source_id == Source.id)
                          .where(*filters).order_by(ImportRun.started_at.desc(), ImportRun.id.desc())
                          .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    return templates.TemplateResponse(request=request, name='admin_imports.html', context={
        'rows': rows, 'statuses': IMPORT_STATUSES, 'action_labels': ACTION_LABELS, 'status': status, 'page': page, 'last_page': last_page, 'total': total})
