from alembic import context
from sqlalchemy import create_engine, pool

from paperlark.core.config import Settings

url = Settings.from_env().database_url
if url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(76443921)")
            context.configure(connection=connection, target_metadata=None)
            with context.begin_transaction():
                context.run_migrations()
    engine.dispose()


run_migrations_online()
