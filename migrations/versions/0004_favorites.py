"""Add user favorites."""
import sqlalchemy as sa
from alembic import op

revision = '0004_favorites'
down_revision = '0003_users_and_sessions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('favorites',
        sa.Column('user_id', sa.BigInteger(), primary_key=True),
        sa.Column('vacancy_id', sa.BigInteger(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_favorites_user', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['vacancy_id'], ['vacancies.id'], name='fk_favorites_vacancy', ondelete='CASCADE'))
    op.create_index('ix_favorites_vacancy_id', 'favorites', ['vacancy_id'])


def downgrade():
    op.drop_index('ix_favorites_vacancy_id', table_name='favorites')
    op.drop_table('favorites')
