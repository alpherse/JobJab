"""Allow vacancies from different sources to share an employer.

Revision ID: 0002_shared_employers
Revises: 0001_create_catalog
"""

import sqlalchemy as sa
from alembic import op


revision = "0002_shared_employers"
down_revision = "0001_create_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("employers", sa.Column("official_domain", sa.Text()))
    op.create_unique_constraint("uq_employers_official_domain", "employers", ["official_domain"])
    op.create_table(
        "employer_sources",
        sa.Column("source_id", sa.BigInteger(), primary_key=True),
        sa.Column("external_id", sa.Text(), primary_key=True),
        sa.Column("employer_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], name="fk_employer_sources_source"),
        sa.ForeignKeyConstraint(
            ["employer_id"], ["employers.id"], name="fk_employer_sources_employer"
        ),
    )
    op.create_index("ix_employer_sources_employer", "employer_sources", ["employer_id"])
    op.execute(
        """
        INSERT INTO employer_sources (source_id, external_id, employer_id)
        SELECT source_id, external_id, id FROM employers
        """
    )
    op.drop_constraint("fk_vacancies_employer", "vacancies", type_="foreignkey")
    op.drop_index("ix_vacancies_source_employer", table_name="vacancies")
    op.drop_constraint("uq_employers_source_id", "employers", type_="unique")
    op.drop_constraint("uq_employers_source_external", "employers", type_="unique")
    op.drop_constraint("fk_employers_source", "employers", type_="foreignkey")
    op.drop_column("employers", "external_id")
    op.drop_column("employers", "source_id")
    op.create_foreign_key("fk_vacancies_employer", "vacancies", "employers", ["employer_id"], ["id"])
    op.create_index("ix_vacancies_employer", "vacancies", ["employer_id"])


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT e.id FROM employers AS e
                LEFT JOIN employer_sources AS es ON es.employer_id = e.id
                GROUP BY e.id
                HAVING count(es.employer_id) <> 1
            ) OR EXISTS (
                SELECT 1 FROM vacancies AS v
                JOIN employer_sources AS es ON es.employer_id = v.employer_id
                WHERE v.source_id <> es.source_id
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade while employers span multiple source identities';
            END IF;
        END;
        $$;
        """
    )
    op.add_column("employers", sa.Column("source_id", sa.BigInteger()))
    op.add_column("employers", sa.Column("external_id", sa.Text()))
    op.execute(
        """
        UPDATE employers AS e
        SET source_id = es.source_id, external_id = es.external_id
        FROM employer_sources AS es
        WHERE e.id = es.employer_id
        """
    )
    op.alter_column("employers", "source_id", nullable=False)
    op.alter_column("employers", "external_id", nullable=False)
    op.create_foreign_key("fk_employers_source", "employers", "sources", ["source_id"], ["id"])
    op.create_unique_constraint(
        "uq_employers_source_external", "employers", ["source_id", "external_id"]
    )
    op.create_unique_constraint("uq_employers_source_id", "employers", ["source_id", "id"])
    op.drop_constraint("fk_vacancies_employer", "vacancies", type_="foreignkey")
    op.create_foreign_key(
        "fk_vacancies_employer", "vacancies", "employers",
        ["source_id", "employer_id"], ["source_id", "id"],
    )
    op.drop_index("ix_vacancies_employer", table_name="vacancies")
    op.create_index("ix_vacancies_source_employer", "vacancies", ["source_id", "employer_id"])
    op.drop_table("employer_sources")
    op.drop_constraint("uq_employers_official_domain", "employers", type_="unique")
    op.drop_column("employers", "official_domain")
