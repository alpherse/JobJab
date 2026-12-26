from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, query_expression

from app.db import Base


class Source(Base):
    __tablename__ = "sources"
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("code", name="uq_sources_code"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(Text)
    website_url: Mapped[str | None] = mapped_column(Text)


class Employer(Base):
    __tablename__ = "employers"
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("official_domain", name="uq_employers_official_domain"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    website_url: Mapped[str | None] = mapped_column(Text)
    official_domain: Mapped[str | None] = mapped_column(Text)


class EmployerSource(Base):
    __tablename__ = "employer_sources"
    __table_args__ = (Index("ix_employer_sources_employer", "employer_id"),)

    source_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sources.id", name="fk_employer_sources_source"), primary_key=True
    )
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    employer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("employers.id", name="fk_employer_sources_employer")
    )


class Vacancy(Base):
    __tablename__ = "vacancies"
    source_code: Mapped[str | None] = query_expression()
    employer_domain: Mapped[str | None] = query_expression()
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_vacancies_source_external"),
        CheckConstraint(
            "status IN ('unknown', 'active', 'closed')",
            name="ck_vacancies_status",
        ),
        CheckConstraint(
            "salary_min >= 0 AND salary_max >= 0 AND salary_min <= salary_max",
            name="ck_vacancies_salary_bounds",
        ),
        CheckConstraint("hours_per_day BETWEEN 1 AND 24", name="ck_vacancy_hours"),
        Index("ix_vacancies_employer", "employer_id"),
        Index("ix_catalog_recent", text("published_at DESC NULLS LAST"), text("id DESC"), postgresql_where=text("status <> 'closed' AND hidden_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sources.id", name="fk_vacancies_source")
    )
    external_id: Mapped[str] = mapped_column(Text)
    employer_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("employers.id", name="fk_vacancies_employer")
    )
    employer_name: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    schedule: Mapped[str | None] = mapped_column(Text)
    hours_per_day: Mapped[int | None] = mapped_column(SmallInteger)
    employment_type: Mapped[str | None] = mapped_column(Text)
    specialization: Mapped[str | None] = mapped_column(Text)
    education: Mapped[str | None] = mapped_column(Text)
    work_format: Mapped[str | None] = mapped_column(String(32))
    experience_level: Mapped[str | None] = mapped_column(String(32))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    original_url: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status: Mapped[str] = mapped_column(String(16), server_default="unknown")

    company_code: Mapped[str | None] = mapped_column(Text)
    tracking_since: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_missing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_reason: Mapped[str | None] = mapped_column(Text)

    @classmethod
    def visible(cls):
        return (cls.status != "closed") & cls.hidden_at.is_(None)


class ImportRun(Base):
    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_import_runs_status",
        ),
        CheckConstraint(
            "(status = 'running' AND finished_at IS NULL) OR "
            "(status <> 'running' AND finished_at IS NOT NULL AND finished_at >= started_at)",
            name="ck_import_runs_finished_at",
        ),
        CheckConstraint(
            "received_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0",
            name="ck_import_runs_counts",
        ),
        Index("ix_import_runs_source_started", "source_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sources.id", name="fk_import_runs_source")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), server_default="running")
    received_count: Mapped[int] = mapped_column(server_default=text("0"))
    accepted_count: Mapped[int] = mapped_column(server_default=text("0"))
    rejected_count: Mapped[int] = mapped_column(server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)

    search_query: Mapped[str | None] = mapped_column(Text)
    complete: Mapped[bool] = mapped_column(server_default=text("false"))
    lifecycle: Mapped[dict | None] = mapped_column(JSONB)


class VacancyQuery(Base):
    __tablename__ = "vacancy_queries"
    vacancy_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True)
    query: Mapped[str] = mapped_column(Text, primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("import_runs.id"))


class RemovedVacancy(Base):
    __tablename__ = "removed_vacancies"
    source_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sources.id"), primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
