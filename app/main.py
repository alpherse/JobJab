import logging
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request, Response, status
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import engine
from app.vacancies import router as vacancy_router
from app.comparison import router as comparison_router
from app.auth import require_admin, router as auth_router
from app.favorites import router as favorites_router
from app.profile import router as profile_router
from app.proxy import ForwardedOriginMiddleware
from app.recommendations import router as recommendations_router

from app.admin import router as admin_router

app = FastAPI(title="JobJab", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")
app.include_router(vacancy_router)
app.include_router(comparison_router)
app.include_router(auth_router)
app.include_router(favorites_router)
app.include_router(profile_router)
app.include_router(recommendations_router)
app.include_router(admin_router)
logger = logging.getLogger(__name__)
docs = APIRouter(dependencies=[Depends(require_admin)], include_in_schema=False)


@docs.get("/openapi.json")
def openapi_schema():
    return app.openapi()


@docs.get("/docs")
def swagger():
    return get_swagger_ui_html(
        openapi_url="/openapi.json", title="JobJab — Swagger UI",
        swagger_ui_parameters={"validatorUrl": None},
    )


@docs.get("/redoc")
def redoc():
    return get_redoc_html(openapi_url="/openapi.json", title="JobJab — ReDoc")


app.include_router(docs)


@app.middleware("http")
async def prevent_personal_page_caching(request: Request, call_next):
    response = await call_next(request)
    if (response.headers.get("content-type", "").startswith("text/html")
            or request.url.path.startswith("/api/")
            or request.url.path in {"/docs", "/redoc", "/openapi.json"}):
        response.headers["Cache-Control"] = "private, no-store"
    return response


app.add_middleware(ForwardedOriginMiddleware)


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
