"""Add professional profiles."""
import sqlalchemy as sa
from alembic import op

revision = '0005_user_profiles'
down_revision = '0004_favorites'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('user_profiles',
        sa.Column('user_id', sa.BigInteger(), primary_key=True),
        sa.Column('title', sa.String(150)),
        sa.Column('skills', sa.String(500)),
        sa.Column('experience_level', sa.String(32)),
        sa.Column('region', sa.String(150)),
        sa.Column('work_format', sa.String(32)),
        sa.Column('salary_min', sa.BigInteger()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE', name='fk_profiles_user'),
        sa.CheckConstraint('salary_min BETWEEN 1 AND 1000000000', name='ck_profiles_salary'),
        sa.CheckConstraint("work_format IN ('remote', 'hybrid', 'onsite')", name='ck_profiles_format'),
        sa.CheckConstraint("experience_level IN ('intern', 'junior', 'middle', 'senior', 'lead')", name='ck_profiles_experience'))


def downgrade():
    op.drop_table('user_profiles')
