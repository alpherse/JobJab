"""Track Trudvsem search coverage and protect saved vacancies."""
from alembic import op

revision = "0010_vacancy_lifecycle"
down_revision = "0009_catalog_index"
branch_labels = depends_on = None


def catalog(up):
    visible = "status <> 'closed'" + (" AND hidden_at IS NULL" if up else "")
    op.execute(f"""
        CREATE OR REPLACE VIEW region_stats AS
        SELECT region, count(*) AS vacancy_count,
               count(salary_min) FILTER (WHERE salary_currency = 'RUB') AS salary_count,
               round(avg(salary_min) FILTER (WHERE salary_currency = 'RUB'), 2) AS avg_min_rub
        FROM vacancies WHERE {visible} GROUP BY region
    """)
    op.execute(f"""
        CREATE OR REPLACE VIEW vacancy_ranking AS
        WITH counts AS (
            SELECT v.id, v.title, v.region, count(f.user_id) AS saves
            FROM vacancies v LEFT JOIN favorites f ON f.vacancy_id = v.id
            WHERE {visible} GROUP BY v.id
        )
        SELECT *, dense_rank() OVER (PARTITION BY region ORDER BY saves DESC) AS region_rank
        FROM counts
    """)
    op.drop_index("ix_catalog_recent", table_name="vacancies")
    op.execute(f"""CREATE INDEX ix_catalog_recent ON vacancies
        (published_at DESC NULLS LAST, id DESC) WHERE {visible}""")
    op.drop_constraint("fk_favorites_vacancy", "favorites", type_="foreignkey")
    op.create_foreign_key("fk_favorites_vacancy", "favorites", "vacancies",
                          ["vacancy_id"], ["id"], ondelete="RESTRICT" if up else "CASCADE")


def upgrade():
    op.execute("""
        ALTER TABLE vacancies ADD COLUMN company_code text,
            ADD COLUMN tracking_since timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN confirmed_at timestamptz,
            ADD COLUMN last_checked_at timestamptz,
            ADD COLUMN first_missing_at timestamptz,
            ADD COLUMN valid_until timestamptz,
            ADD COLUMN hidden_at timestamptz,
            ADD COLUMN closed_at timestamptz,
            ADD COLUMN close_reason text
    """)
    op.execute("UPDATE vacancies SET close_reason='manual' WHERE status='closed'")
    op.execute("""
        UPDATE vacancies v SET company_code = e.code
        FROM (SELECT es.source_id, es.employer_id, min(es.external_id) AS code
              FROM employer_sources es JOIN sources s ON s.id=es.source_id
              WHERE s.code='trudvsem' GROUP BY es.source_id, es.employer_id
              HAVING count(*)=1) e
        WHERE v.source_id=e.source_id AND v.employer_id=e.employer_id
    """)
    op.execute("""
        ALTER TABLE import_runs ADD COLUMN search_query text,
            ADD COLUMN complete boolean NOT NULL DEFAULT false,
            ADD COLUMN lifecycle jsonb
    """)
    op.execute("""
        CREATE TABLE vacancy_queries (
            vacancy_id bigint REFERENCES vacancies(id) ON DELETE CASCADE,
            query text NOT NULL,
            run_id bigint NOT NULL REFERENCES import_runs(id),
            PRIMARY KEY (vacancy_id, query)
        )
    """)
    op.execute("""
        CREATE TABLE removed_vacancies (
            source_id bigint REFERENCES sources(id),
            external_id text NOT NULL,
            closed_at timestamptz NOT NULL,
            PRIMARY KEY (source_id, external_id)
        )
    """)
    catalog(True)


def downgrade():
    catalog(False)
    op.drop_table("removed_vacancies")
    op.drop_table("vacancy_queries")
    for col in ("search_query", "complete", "lifecycle"):
        op.drop_column("import_runs", col)
    for col in ("company_code", "tracking_since", "confirmed_at", "last_checked_at",
                "first_missing_at", "valid_until", "hidden_at", "closed_at", "close_reason"):
        op.drop_column("vacancies", col)
