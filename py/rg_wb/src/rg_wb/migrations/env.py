from alembic import context
from sqlalchemy import create_engine

from rg_common.inventory import Base

engine = create_engine(context.config.get_main_option("sqlalchemy.url") or "")
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()  # CREATE DATABASE ... TEMPLATE refuses while any session remains
