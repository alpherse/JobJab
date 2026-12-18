"""Store optional vacancy attributes for catalog filters."""
import sqlalchemy as sa
from alembic import op

revision = "0006_vacancy_filters"
down_revision = "0005_user_profiles"
branch_labels = None
depends_on = None

TEXT_FIELDS = ("schedule", "employment_type", "specialization", "education")


def upgrade():
    for name in TEXT_FIELDS:
        op.add_column("vacancies", sa.Column(name, sa.Text()))
    op.add_column("vacancies", sa.Column("hours_per_day", sa.SmallInteger()))


def downgrade():
    for name in (*TEXT_FIELDS, "hours_per_day"):
        op.drop_column("vacancies", name)
