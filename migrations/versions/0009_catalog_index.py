"""Index the default catalog order without indexing closed vacancies."""
from alembic import op

revision = '0009_catalog_index'
down_revision = '0008_audit_reports'
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE INDEX ix_catalog_recent ON vacancies (published_at DESC NULLS LAST, id DESC)
        WHERE status <> 'closed'
    """)


def downgrade():
    op.drop_index('ix_catalog_recent', table_name='vacancies')
