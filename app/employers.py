from urllib.parse import urlsplit

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.models import Employer, EmployerSource, Vacancy


def _official_domain(website: str | None) -> str | None:
    if not website:
        return None

    url = urlsplit(website)
    if url.scheme not in {"http", "https"} or not url.hostname:
        raise ValueError("The confirmed company website must be an HTTP(S) URL")
    return url.hostname.rstrip(".").encode("idna").decode("ascii").removeprefix("www.")


def link_vacancy_employer(
    session: Session,
    vacancy: Vacancy,
    *,
    external_id: str | None = None,
    name: str | None = None,
    confirmed_website: str | None = None,
) -> None:
    """Link a vacancy in the caller's transaction.

    Supply confirmed_website only if its domain identifies this exact company.
    """
    domain = _official_domain(confirmed_website)
    if name:
        vacancy.employer_name = name
    if not external_id and not domain:
        return

    with session.no_autoflush:
        # Serialize resolution and merging so both sources can use the same card.
        session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('jobjab.employers', 0))"))
        employer = _resolve_employer(
            session, vacancy.source_id, external_id, name, domain, confirmed_website
        )
    if employer is not None:
        vacancy.employer_id = employer.id
        session.flush()


def _resolve_employer(
    session: Session,
    source_id: int,
    external_id: str | None,
    name: str | None,
    domain: str | None,
    website: str | None,
) -> Employer | None:
    identity = session.get(EmployerSource, (source_id, external_id)) if external_id else None
    existing = session.get(Employer, identity.employer_id) if identity else None
    if existing is not None and (not domain or existing.official_domain):
        return existing

    matched = (
        session.scalar(select(Employer).where(Employer.official_domain == domain))
        if domain else None
    )
    if existing is not None:
        if matched is None:
            existing.official_domain = domain
            existing.website_url = website
            return existing
        _merge_employers(session, existing, matched)
        return matched

    if matched is None:
        if not external_id or not name:
            return None
        matched = Employer(name=name, official_domain=domain, website_url=website)
        session.add(matched)
        session.flush([matched])

    if external_id:
        session.add(
            EmployerSource(source_id=source_id, external_id=external_id, employer_id=matched.id)
        )
    return matched


def _merge_employers(session: Session, duplicate: Employer, employer: Employer) -> None:
    if employer.description is None:
        employer.description = duplicate.description
    for model in (EmployerSource, Vacancy):
        session.execute(
            update(model)
            .where(model.employer_id == duplicate.id)
            .values(employer_id=employer.id)
        )
    session.delete(duplicate)
