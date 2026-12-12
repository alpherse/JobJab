import logging
from pathlib import Path

from fastapi import FastAPI, Response, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import engine
from app.vacancies import router as vacancy_router
from app.comparison import router as comparison_router

app = FastAPI(title="JobJab")
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")
app.include_router(vacancy_router)
app.include_router(comparison_router)
logger = logging.getLogger(__name__)


@app.get(
    "/health",
    responses={503: {"description": "PostgreSQL is unavailable"}},
)
def health(response: Response) -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        logger.warning("PostgreSQL health check failed (%s)", type(error).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "unreachable"}

    return {"status": "ok", "database": "ok"}
