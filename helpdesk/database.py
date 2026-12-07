import os

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from .models import Base


def build_engine(database_url: str | None = None, *, production: bool = False) -> Engine:
    configured = database_url or os.getenv("DATABASE_URL")
    if production and not configured:
        raise RuntimeError("DATABASE_URL debe apuntar a PostgreSQL en producción.")
    value = configured or os.getenv("HELPDESK_DB_URL") or "sqlite:///helpdesk.sqlite3"
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError("La URL de base de datos tiene un formato inválido.") from None

    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"} and url.host and url.database:
        return postgres_engine(url, production=production)

    if not production and url.drivername in {"sqlite", "sqlite+pysqlite"}:
        engine = create_engine(url, hide_parameters=True)

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        return engine

    raise RuntimeError("Configura una URL válida de PostgreSQL o SQLite local.")


def postgres_engine(url: URL, *, production: bool) -> Engine:
    query = dict(url.query)
    # Avoid libpq query overrides for credentials, host and other connection parameters.
    if set(query) - {"sslmode", "channel_binding", "sslrootcert"}:
        raise RuntimeError("La URL de PostgreSQL contiene parámetros no admitidos.")
    if any(not isinstance(parameter, str) for parameter in query.values()):
        raise RuntimeError("La URL de PostgreSQL contiene parámetros repetidos.")

    sslmode = query.get("sslmode", "require")
    local_postgres = not production and url.host in {"127.0.0.1", "localhost", "::1"}
    if sslmode not in {"require", "verify-ca", "verify-full"} and not (local_postgres and sslmode == "disable"):
        raise RuntimeError("PostgreSQL requiere TLS fuera del entorno local.")
    if sslmode == "verify-full":
        query.setdefault("sslrootcert", "system")

    return create_engine(
        url.set(drivername="postgresql+psycopg", query=query | {"sslmode": sslmode}),
        pool_pre_ping=True, pool_size=3, max_overflow=2, pool_recycle=300, pool_timeout=3,
        connect_args={"prepare_threshold": None, "connect_timeout": 3},
        hide_parameters=True,
    )


def initialize_schema(engine: Engine) -> None:
    try:
        with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                # The lock ends with this transaction and also works through a pooled endpoint.
                connection.execute(text("SELECT pg_advisory_xact_lock(1914931552)"))
            Base.metadata.create_all(connection)
    except SQLAlchemyError:
        raise RuntimeError("No se pudo inicializar la base de datos. Revisa conexión y permisos.") from None
