from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.auth import get_current_user, require_user, verify_csrf
from app.auth_models import User
from app.audit import record
from app.db import engine
from app.favorite_models import Favorite
from app.models import Vacancy, Employer
from app.vacancies import templates

router = APIRouter()
CurrentUser = Annotated[User, Depends(require_user)]


def private(data):
    return JSONResponse(data, headers={'Cache-Control': 'private, no-store'})


@router.get('/favorites')
def favorites_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse('/login', status_code=303)
    with Session(engine) as db:
        rows = db.execute(select(Vacancy, Employer.name).join(Favorite, Favorite.vacancy_id == Vacancy.id).outerjoin(Employer, Employer.id == Vacancy.employer_id).where(Favorite.user_id == user.id).order_by(Favorite.created_at.desc(), Vacancy.id.desc())).all()
    return templates.TemplateResponse(request=request, name='favorites.html', context={'rows': rows})


@router.get('/api/favorites')
def favorite_ids(user: CurrentUser):
    with Session(engine) as db:
        ids = list(db.scalars(select(Favorite.vacancy_id).where(Favorite.user_id == user.id)))
    return private({'ids': [str(i) for i in ids]})


def check_id(vacancy_id: int):
    if not 0 < vacancy_id <= 9223372036854775807:
        raise HTTPException(404, 'Vacancy not found')


@router.post('/api/favorites/{vacancy_id}')
def add_favorite(vacancy_id: int, request: Request, user: CurrentUser):
    verify_csrf(request, request.headers.get('x-csrf-token', ''), authenticated=True)
    check_id(vacancy_id)
    with Session(engine) as db:
        if db.scalar(select(Vacancy.id).where(Vacancy.id == vacancy_id).with_for_update(read=True, key_share=True)) is None:
            raise HTTPException(404, 'Vacancy not found')
        changed = db.scalar(insert(Favorite).values(user_id=user.id, vacancy_id=vacancy_id).on_conflict_do_nothing(index_elements=['user_id', 'vacancy_id']).returning(Favorite.vacancy_id))
        if changed is not None:
            record(db, user.id, "favorite.added", vacancy_id)
        db.commit()
    return private({'saved': True})


@router.delete('/api/favorites/{vacancy_id}')
def remove_favorite(vacancy_id: int, request: Request, user: CurrentUser):
    verify_csrf(request, request.headers.get('x-csrf-token', ''), authenticated=True)
    check_id(vacancy_id)
    with Session(engine) as db:
        changed = db.scalar(delete(Favorite).where(Favorite.user_id == user.id, Favorite.vacancy_id == vacancy_id).returning(Favorite.vacancy_id))
        if changed is not None:
            record(db, user.id, "favorite.removed", vacancy_id)
        db.commit()
    return private({'saved': False})
