from alembic import context

from app.db import engine
from app.models import Base
import app.favorite_models
import app.audit
import app.profile_models
import app.auth_models  # Register account tables in Base.metadata.


if context.is_offline_mode():
    context.configure(dialect_name=engine.dialect.name, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
