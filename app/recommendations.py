from datetime import datetime, timezone
from heapq import nlargest
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from app.auth import get_current_user
from app.db import engine
from app.models import Vacancy
from app.profile import profile_values
from app.profile_models import UserProfile
from app.recommendation_score import match
from app.vacancies import templates, _vacancy_rows

router = APIRouter(include_in_schema=False)
LIMIT = 30


@router.get('/recommendations')
def recommendations_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse('/login', status_code=303)
    rows = []
    with Session(engine) as db:
        profile = profile_values(db.get(UserProfile, user.id))
        configured = any(profile.values())
        if configured:
            def candidates():
                query = _vacancy_rows().where(Vacancy.status != 'closed').execution_options(yield_per=200)
                for vacancy, source, company in db.execute(query):
                    score, reasons, partial = match(profile, vacancy)
                    if score > 0:
                        date = vacancy.published_at or datetime.min.replace(tzinfo=timezone.utc)
                        yield (score, date, vacancy.id, vacancy, source, company, reasons, partial)
            for score, _, _, vacancy, source, company, reasons, partial in nlargest(LIMIT, candidates(), key=lambda row: row[:3]):
                rows.append({'vacancy': vacancy, 'source': source, 'company': company, 'score': max(1, round(score * 100)), 'reasons': reasons, 'partial': partial})
    return templates.TemplateResponse(request=request, name='recommendations.html', context={'rows': rows, 'configured': configured})
