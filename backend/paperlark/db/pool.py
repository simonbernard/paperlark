from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from paperlark.core.config import Settings
from paperlark.db import tenancy


def create_pool(settings: Settings) -> ConnectionPool:
    """Connections act as the application role, bound to no tenant (see `tenancy.TenantPool`)."""
    return ConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=4,
        kwargs={"row_factory": dict_row},
        configure=tenancy.configure,
        reset=tenancy.reset,
        open=False,
    )
