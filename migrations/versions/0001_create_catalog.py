"""Create catalog and import history.

Revision ID: 0001_create_catalog
Revises:
"""

import sqlalchemy as sa
from alembic import op


revision = "0001_create_catalog"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("website_url", sa.Text()),
        sa.UniqueConstraint("code", name="uq_sources_code"),
    )
    op.create_table(
        "employers",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source_id", sa.BigInteger(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("website_url", sa.Text()),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], name="fk_employers_source"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_employers_source_external"),
        sa.UniqueConstraint("source_id", "id", name="uq_employers_source_id"),
    )
    op.create_table(
        "vacancies",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source_id", sa.BigInteger(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("employer_id", sa.BigInteger()),
        sa.Column("employer_name", sa.Text()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("region", sa.Text()),
        sa.Column("work_format", sa.String(32)),
        sa.Column("experience_level", sa.String(32)),
        sa.Column("salary_min", sa.Numeric(14, 2)),
        sa.Column("salary_max", sa.Numeric(14, 2)),
        sa.Column("salary_currency", sa.String(3)),
        sa.Column("original_url", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("status", sa.String(16), server_default="unknown", nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], name="fk_vacancies_source"),
        sa.ForeignKeyConstraint(
            ["source_id", "employer_id"],
            ["employers.source_id", "employers.id"],
            name="fk_vacancies_employer",
        ),
        sa.UniqueConstraint("source_id", "external_id", name="uq_vacancies_source_external"),
        sa.CheckConstraint(
            "status IN ('unknown', 'active', 'closed')",
            name="ck_vacancies_status",
        ),
        sa.CheckConstraint(
            "salary_min >= 0 AND salary_max >= 0 AND salary_min <= salary_max",
            name="ck_vacancies_salary_bounds",
        ),
    )
    op.create_index("ix_vacancies_source_employer", "vacancies", ["source_id", "employer_id"])
    op.create_table(
        "import_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), server_default="running", nullable=False),
        sa.Column("received_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("accepted_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rejected_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], name="fk_import_runs_source"),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_import_runs_status",
        ),
        sa.CheckConstraint(
            "(status = 'running' AND finished_at IS NULL) OR "
            "(status <> 'running' AND finished_at IS NOT NULL AND finished_at >= started_at)",
            name="ck_import_runs_finished_at",
        ),
        sa.CheckConstraint(
            "received_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0",
            name="ck_import_runs_counts",
        ),
    )
    op.create_index("ix_import_runs_source_started", "import_runs", ["source_id", "started_at"])


def downgrade() -> None:
    op.drop_table("import_runs")
    op.drop_table("vacancies")
    op.drop_table("employers")
    op.drop_table("sources")
