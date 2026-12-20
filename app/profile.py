from typing import Annotated
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.auth import get_current_user, require_user, read_form, verify_csrf
from app.auth_models import User
from app.audit import record
from app.db import engine
from app.profile_models import ProfileSkill, Skill, UserProfile
from app.vacancies import templates, WORK_FORMATS, EXPERIENCE_LEVELS

router = APIRouter(include_in_schema=False)
FIELDS = ('title', 'skills', 'experience_level', 'region', 'work_format', 'salary_min')


def profile_values(profile):
    return {field: getattr(profile, field) if profile else None for field in FIELDS}


def validate_profile(form):
    values = {field: form.get(field, '').strip() or None for field in FIELDS}
    for field, limit in [('title', 150), ('skills', 500), ('region', 150)]:
        if values[field] and (len(values[field]) > limit or '\x00' in values[field]):
            raise ValueError('Некорректный текст или превышена допустимая длина поля')
    if values['work_format'] and values['work_format'] not in WORK_FORMATS:
        raise ValueError('Некорректный формат работы')
    if values['experience_level'] and values['experience_level'] not in EXPERIENCE_LEVELS:
        raise ValueError('Некорректный уровень опыта')
    if values['salary_min']:
        salary = values['salary_min']
        if not salary.isascii() or not salary.isdecimal() or len(salary) > 10 or not 1 <= int(salary) <= 1000000000:
            raise ValueError('Укажите зарплату от 1 до 1 000 000 000 рублей')
        values['salary_min'] = int(salary)
    return values


def load_profile(user_id):
    with Session(engine) as db:
        return profile_values(db.get(UserProfile, user_id))


@router.get('/account', response_class=HTMLResponse)
def account_page(request: Request, saved: bool = False):
    user = get_current_user(request)
    if not user:
        return RedirectResponse('/login', status_code=303)
    values = load_profile(user.id)
    return templates.TemplateResponse(
        request=request, name='account.html',
        context={'profile': values, 'configured': any(values.values()), 'saved': saved},
        headers={'Cache-Control': 'no-store'},
    )


def render(request, values, error='', status=200):
    return templates.TemplateResponse(
        request=request, name='profile.html', context={'profile': values, 'error': error},
        status_code=status, headers={'Cache-Control': 'no-store'},
    )


@router.get('/profile', response_class=HTMLResponse)
def profile_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse('/login', status_code=303)
    return render(request, load_profile(user.id))


def replace_skills(db, user_id, raw):
    # The profile upsert holds the row lock until this transaction commits.
    names = list(dict.fromkeys(part.strip() for part in (raw or '').split(',') if part.strip()))
    db.execute(delete(ProfileSkill).where(ProfileSkill.user_id == user_id))
    if not names:
        return
    # Acquire shared dictionary keys in a consistent order across concurrent saves.
    db.execute(insert(Skill).values([{'name': n} for n in sorted(names)]).on_conflict_do_nothing())
    ids = dict(db.execute(select(Skill.name, Skill.id).where(Skill.name.in_(names))).all())
    db.execute(insert(ProfileSkill), [
        {'user_id': user_id, 'skill_id': ids[name], 'position': i}
        for i, name in enumerate(names)
    ])


@router.post('/profile')
def save_profile(request: Request, user: Annotated[User, Depends(require_user)], form: Annotated[dict, Depends(read_form)]):
    verify_csrf(request, form.get('csrf_token', ''), authenticated=True)
    try:
        values = validate_profile(form)
    except ValueError as exc:
        return render(request, {field: form.get(field, '')[:500] for field in FIELDS}, str(exc), 422)
    with Session(engine) as db:
        skills = values.pop("skills")
        statement = insert(UserProfile).values(user_id=user.id, **values)
        db.execute(statement.on_conflict_do_update(index_elements=['user_id'], set_={**values, 'updated_at': func.now()}))
        replace_skills(db, user.id, skills)
        record(db, user.id, "profile.saved")
        db.commit()
    return RedirectResponse('/account?saved=true', status_code=303, headers={'Cache-Control': 'no-store'})
