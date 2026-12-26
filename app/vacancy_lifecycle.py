"""Reconcile one complete group of Trudvsem searches, then review retention."""
import logging
from collections import Counter
from datetime import timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.db import engine
from app.favorite_models import Favorite
from app.models import ImportRun, RemovedVacancy, Source, Vacancy, VacancyQuery

log = logging.getLogger(__name__)
DAY = timedelta(days=1)


def confirm(v, at):
    v.status = "active"
    v.confirmed_at = v.last_checked_at = at
    v.first_missing_at = v.hidden_at = v.closed_at = v.close_reason = None


def close(v, reason, at):
    v.status = "closed"
    v.hidden_at = None
    v.close_reason = reason
    v.closed_at = at


def transition(v, outcome, now, mode):
    """Record evidence even during the pilot. Only apply permitted transitions."""
    if v.close_reason == "manual":
        return None
    v.last_checked_at = now
    if outcome == "expired" or (v.valid_until and v.valid_until <= now):
        reason = "expired"
    elif outcome == "active":
        confirm(v, now)
        return "confirmed"
    elif outcome == "closed":
        reason = "source"
    else:
        if outcome == "missing":
            v.first_missing_at = v.first_missing_at or now
        age = now - (v.confirmed_at or v.tracking_since)
        if outcome == "missing" and now - v.first_missing_at >= DAY:
            reason = "missing"
        elif age >= 30 * DAY:
            reason = "unconfirmed"
        elif age >= 14 * DAY and not v.hidden_at:
            if mode != "report":
                v.hidden_at = now
            return "hide"
        else:
            return "pending" if outcome == "missing" else outcome
    if mode == "apply":
        close(v, reason, now)
    elif mode == "hide":
        v.hidden_at = v.hidden_at or now
    return reason


def expire_due(run, mode):
    """Known deadlines are independent of search and detail endpoint outages."""
    with Session(engine) as db, db.begin():
        source = db.get(Source, run.source_id, with_for_update=True)
        if source.code != "trudvsem":
            return
        now = db.scalar(select(func.clock_timestamp()))
        due = db.scalars(select(Vacancy).where(
            Vacancy.source_id == source.id, Vacancy.valid_until <= now,
            Vacancy.status != "closed", Vacancy.last_seen_at < run.started_at,
        ).with_for_update())
        for v in due:
            log.warning("trudvsem mode=%s action=expired id=%s", mode, v.id)
            transition(v, "closed", now, mode)


def _review_retention(db, source_id, now, purge, stats):
    # FOR UPDATE conflicts with the KEY SHARE lock used when adding a favorite.
    rows = db.scalars(select(Vacancy).where(
        Vacancy.source_id == source_id, Vacancy.status == "closed",
        Vacancy.close_reason.in_(("missing", "unconfirmed", "source", "expired")),
        Vacancy.closed_at <= now - 45 * DAY,
    ).order_by(Vacancy.id).with_for_update()).all()
    if not rows:
        return
    saved_ids = set(db.scalars(select(Favorite.vacancy_id).join(
        Vacancy, Vacancy.id == Favorite.vacancy_id
    ).where(Vacancy.source_id == source_id, Vacancy.status == "closed").distinct()))
    for v in rows:
        saved = v.id in saved_ids
        if saved and v.description is None:
            continue
        action = "shorten" if saved else "delete"
        stats[action] += 1
        log.warning("trudvsem retention action=%s id=%s apply=%s", action, v.id, purge)
        if not purge:
            continue
        if saved:
            v.description = None
        else:
            db.add(RemovedVacancy(source_id=source_id, external_id=v.external_id, closed_at=v.closed_at))
            db.delete(v)


def _targets(source_id, queries, started):
    # Legacy rows with no search history can only be checked by their own IDs.
    membership = select(VacancyQuery).where(VacancyQuery.vacancy_id == Vacancy.id)
    scoped = membership.where(VacancyQuery.query.in_(queries)).exists()
    legacy = ~membership.exists() & Vacancy.company_code.is_not(None)
    return select(Vacancy).where(
        Vacancy.source_id == source_id, Vacancy.status != "closed",
        scoped | legacy,
        (Vacancy.last_checked_at.is_(None) | (Vacancy.last_checked_at < started)),
        Vacancy.last_seen_at < started,
    )


def reconcile(runs, lookup, mode="report", purge=False):
    """Never hold database locks across network calls."""
    if not runs or not all(r.complete and r.status == "succeeded" for r in runs):
        return
    if mode not in ("report", "hide", "apply") or (purge and mode != "apply"):
        raise ValueError("Invalid lifecycle mode or purge setting")
    started = min(r.started_at for r in runs)
    queries = [r.search_query for r in runs]
    source_id = runs[0].source_id
    target = _targets(source_id, queries, started)
    with Session(engine) as db:
        if db.get(Source, source_id).code != "trudvsem":
            return
        candidates = db.execute(target.with_only_columns(
            Vacancy.id, Vacancy.company_code, Vacancy.external_id
        )).all()
        control = db.execute(select(Vacancy.company_code, Vacancy.external_id).where(
            Vacancy.source_id == source_id, Vacancy.confirmed_at >= started,
            Vacancy.company_code.is_not(None), Vacancy.status == "active"
        ).limit(1)).first()

    outcomes = {}
    failed = None
    try:
        # A broken detail endpoint can otherwise return 404 for every job.
        if any(code for _, code, _ in candidates):
            if not control or lookup(*control) != "active":
                raise ValueError("Не удалось подтвердить контрольную вакансию")
        for key, code, external_id in candidates:
            outcomes[key] = lookup(code, external_id) if code else "unknown"
    except (OSError, ValueError) as error:
        failed = f"Проверка актуальности приостановлена: {error}"
        log.warning(failed)

    with Session(engine) as db, db.begin():
        db.get(Source, source_id, with_for_update=True)
        run = db.get(ImportRun, runs[-1].id, with_for_update=True)
        previous = run.lifecycle or {}
        if "mode" in previous or "paused" in previous:
            return
        if failed:
            run.status = "partial"
            run.complete = False
            run.error_message = failed
            run.lifecycle = {**previous, "paused": True}
            return False
        now = db.scalar(select(func.clock_timestamp()))
        stats = Counter()
        for v in db.scalars(target.order_by(Vacancy.id).with_for_update()):
            if v.id not in outcomes:
                continue
            action = transition(v, outcomes[v.id], now, mode)
            if action:
                stats[action] += 1
                if action not in ("confirmed", "unknown"):
                    log.warning("trudvsem mode=%s action=%s id=%s", mode, action, v.id)
        reviewed = db.scalar(select(exists().where(
            ImportRun.source_id == source_id, ImportRun.started_at >= now - DAY,
            ImportRun.lifecycle["retention"].as_string() == ("apply" if purge else "report"),
        )))
        summary = {**previous, "mode": mode, **stats}
        if not reviewed:
            retention = Counter()
            _review_retention(db, source_id, now, purge, retention)
            summary.update(retention)
            summary["retention"] = "apply" if purge else "report"
        run.lifecycle = summary
        print(f"trudvsem lifecycle: {summary}")
    return True
