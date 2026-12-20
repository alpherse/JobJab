"""Email/password authentication for the server-rendered site."""
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth_models import User, UserSession
from app.audit import record
from app.db import engine
from app.mail_domain import MailLookupUnavailable, accepts_mail
from app.vacancies import templates

router = APIRouter(include_in_schema=False)
SECURE_COOKIES = os.getenv("AUTH_COOKIE_SECURE", "false").lower() in {"true", "1"}
SESSION_COOKIE = "__Host-jobjab_session" if SECURE_COOKIES else "jobjab_session"
CSRF_COOKIE = "__Host-jobjab_csrf" if SECURE_COOKIES else "jobjab_csrf"
SESSION_SECONDS = 7 * 24 * 60 * 60
CSRF_SECONDS = 60 * 60
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
# Argon2id defaults, including a random salt for each password.
password_hasher = PasswordHasher()
DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(32))


def _valid_token(value: str | None) -> bool:
    return isinstance(value, str) and TOKEN_PATTERN.fullmatch(value) is not None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _session_csrf(token: str) -> str:
    return hashlib.sha256(("csrf:" + token).encode("ascii")).hexdigest()


def _cookie(response, key: str, value: str, seconds: int) -> None:
    response.set_cookie(key, value, max_age=seconds, path="/", httponly=True,
                        secure=SECURE_COOKIES, samesite="lax")


def _clear_cookie(response, key: str) -> None:
    response.delete_cookie(key, path="/", httponly=True,
                           secure=SECURE_COOKIES, samesite="lax")


def get_current_user(request: Request) -> User | None:
    """Optional identity. Always read the current role from the database."""
    if hasattr(request.state, "auth_user"):
        return request.state.auth_user
    user = None
    token = request.cookies.get(SESSION_COOKIE)
    if _valid_token(token):
        with Session(engine) as db:
            user = db.scalar(select(User).join(UserSession, UserSession.user_id == User.id).where(
                UserSession.token_hash == _hash_token(token),
                UserSession.expires_at > func.now(),
            ))
    request.state.auth_user = user
    return user


def require_user(request: Request) -> User:
    user = get_current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_admin(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def _template_auth(request: Request) -> dict:
    user = get_current_user(request)
    token = request.cookies.get(SESSION_COOKIE)
    return {"current_user": user, "logout_csrf": _session_csrf(token) if user else ""}


# The catalog, comparison and account pages all share this Jinja environment.
templates.context_processors.append(_template_auth)


def _origin(url: str) -> tuple:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Invalid origin")
    return (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def verify_csrf(request: Request, supplied: str, *, authenticated: bool = False) -> None:
    # Reject browser cross-origin POSTs in addition to the token check.
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status_code=403, detail="Invalid request origin")
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin:
        try:
            matches = _origin(origin) == _origin(str(request.url))
        except ValueError:
            matches = False
        if not matches:
            raise HTTPException(status_code=403, detail="Invalid request origin")
    if authenticated:
        raw = request.cookies.get(SESSION_COOKIE)
        expected = _session_csrf(raw) if _valid_token(raw) else ""
    else:
        raw = request.cookies.get(CSRF_COOKIE)
        expected = raw if _valid_token(raw) else ""
    if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


async def read_form(request: Request) -> dict[str, str]:
    """Only accept bounded URL-encoded forms; never echo passwords in errors."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Expected URL-encoded form")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise HTTPException(status_code=413, detail="Form too large")
        body.extend(chunk)
    try:
        values = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=12, errors="strict")
        if any(len(v) != 1 for v in values.values()):
            raise ValueError("Duplicate field")
    except (ValueError, UnicodeError):
        raise HTTPException(status_code=400, detail="Invalid form") from None
    return {key: value[0] for key, value in values.items()}


def _email(value: str) -> str:
    # Case-insensitive login; syntax validation only, not ownership verification.
    result = validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False)
    normalized = (result.ascii_email or result.normalized).lower()
    if len(normalized) > 254:
        raise EmailNotValidError("Email too long")
    return normalized


def _form_page(request: Request, mode: str, *, email: str = "", error: str = "", status_code: int = 200):
    token = request.cookies.get(CSRF_COOKIE)
    if not _valid_token(token):
        token = secrets.token_urlsafe(32)
    response = templates.TemplateResponse(request=request, name="auth.html", context={
        "mode": mode, "email": email[:254], "error": error, "csrf_token": token,
    }, status_code=status_code, headers={"Cache-Control": "no-store"})
    _cookie(response, CSRF_COOKIE, token, CSRF_SECONDS)
    return response


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers={"Cache-Control": "no-store"})


def _verify_password(stored_hash: str, password: str) -> bool:
    if not 0 < len(password) <= 128:
        return False
    try:
        return password_hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _new_session(db: Session, user_id: int, *, cleanup_expired: bool = True) -> str:
    token = secrets.token_urlsafe(32)
    if cleanup_expired:
        db.execute(delete(UserSession).where(UserSession.expires_at <= func.now()))
    now = datetime.now(timezone.utc)
    db.add(UserSession(token_hash=_hash_token(token), user_id=user_id,
                       created_at=now, expires_at=now + timedelta(seconds=SESSION_SECONDS)))
    return token


def _signed_in(token: str, path: str = "/account") -> RedirectResponse:
    response = _redirect(path)
    _cookie(response, SESSION_COOKIE, token, SESSION_SECONDS)
    _clear_cookie(response, CSRF_COOKIE)
    return response


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return _redirect("/account") if get_current_user(request) else _form_page(request, "register")


@router.post("/register", response_class=HTMLResponse)
def register(request: Request, form: Annotated[dict, Depends(read_form)]):
    verify_csrf(request, form.get("csrf_token", ""))
    if get_current_user(request):
        return _redirect("/account")
    raw_email, password = form.get("email", ""), form.get("password", "")
    try:
        email = _email(raw_email)
    except EmailNotValidError:
        return _form_page(request, "register", email=raw_email, error="Некорректный адрес почты", status_code=422)
    if not 10 <= len(password) <= 128:
        return _form_page(request, "register", email=email, error="Пароль должен содержать от 10 до 128 символов", status_code=422)
    if password != form.get("password_confirm"):
        return _form_page(request, "register", email=email, error="Пароли не совпадают", status_code=422)
    try:
        valid_domain = accepts_mail(email.rsplit("@", 1)[1])
    except MailLookupUnavailable:
        return _form_page(request, "register", email=email, status_code=503,
                          error="Не удалось проверить почтовый домен. Попробуйте позже")
    if not valid_domain:
        return _form_page(request, "register", email=email, status_code=422,
                          error="Некорректный адрес почты")
    with Session(engine) as db:
        user = User(email=email, password_hash=password_hasher.hash(password), role="user")
        db.add(user)
        try:
            db.flush()
            token = _new_session(db, user.id)
            record(db, user.id, "register")
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.scalar(select(User.id).where(User.email == email)) is not None:
                return _form_page(request, "register", email=email, error="Аккаунт с таким email уже существует", status_code=409)
            raise
    return _signed_in(token)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return _redirect("/account") if get_current_user(request) else _form_page(request, "login")


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, form: Annotated[dict, Depends(read_form)]):
    verify_csrf(request, form.get("csrf_token", ""))
    if get_current_user(request):
        return _redirect("/account")
    raw_email, password = form.get("email", ""), form.get("password", "")
    try:
        email = _email(raw_email)
    except EmailNotValidError:
        email = None
    with Session(engine) as db:
        # Serialize login with password changes so an old password cannot
        # create a fresh session after the password change commits.
        user = db.scalar(select(User).where(User.email == email).with_for_update()) if email else None
        valid = _verify_password(user.password_hash if user else DUMMY_HASH, password)
        if not user or not valid:
            return _form_page(request, "login", email=raw_email, error="Неверный email или пароль", status_code=401)
        if password_hasher.check_needs_rehash(user.password_hash):
            user.password_hash = password_hasher.hash(password)
        token = _new_session(db, user.id)
        record(db, user.id, "login")
        db.commit()
    return _signed_in(token)


@router.post("/logout")
def logout(request: Request, form: Annotated[dict, Depends(read_form)], user: Annotated[User, Depends(require_user)]):
    verify_csrf(request, form.get("csrf_token", ""), authenticated=True)
    with Session(engine) as db:
        db.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(request.cookies[SESSION_COOKIE])))
        record(db, user.id, "logout")
        db.commit()
    response = _redirect("/")
    _clear_cookie(response, SESSION_COOKIE)
    _clear_cookie(response, CSRF_COOKIE)
    return response


def _settings_page(request: Request, *, error: str = "", saved: bool = False, status_code: int = 200):
    return templates.TemplateResponse(
        request=request, name="settings.html",
        context={"error": error, "saved": saved},
        status_code=status_code, headers={"Cache-Control": "no-store"},
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: bool = False):
    if not get_current_user(request):
        return _redirect("/login")
    return _settings_page(request, saved=saved)


@router.post("/settings/password", response_class=HTMLResponse)
def change_password(
    request: Request,
    user: Annotated[User, Depends(require_user)],
    form: Annotated[dict, Depends(read_form)],
):
    verify_csrf(request, form.get("csrf_token", ""), authenticated=True)
    current = form.get("current_password", "")
    new = form.get("new_password", "")
    if not 10 <= len(new) <= 128:
        return _settings_page(request, error="Пароль должен содержать от 10 до 128 символов", status_code=422)
    if new != form.get("password_confirm"):
        return _settings_page(request, error="Пароли не совпадают", status_code=422)

    with Session(engine) as db:
        account = db.scalar(select(User).where(User.id == user.id).with_for_update())
        if account is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        if not _verify_password(account.password_hash, current):
            return _settings_page(request, error="Неверный текущий пароль", status_code=422)
        if current == new:
            return _settings_page(request, error="Новый пароль должен отличаться от текущего", status_code=422)

        account.password_hash = password_hasher.hash(new)
        db.execute(delete(UserSession).where(UserSession.user_id == account.id))
        token = _new_session(db, account.id, cleanup_expired=False)
        record(db, account.id, "password.changed")
        db.commit()

    return _signed_in(token, "/settings?saved=true")
