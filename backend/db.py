"""Database engine (SQLite locally, PostgreSQL in production) and per-request sessions."""
from collections.abc import Iterator

from sqlalchemy import event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

from backend import config

IS_SQLITE = config.DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    # check_same_thread=False: FastAPI may use the connection from different threads
    engine = create_engine(config.DATABASE_URL, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enforce_foreign_keys(conn, _record):
        # SQLite ignores foreign keys unless asked; enforce them like PostgreSQL does
        conn.execute("PRAGMA foreign_keys=ON")
else:
    # pre_ping drops connections the server closed while idle (common on free hosted databases)
    engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_recycle=300)


def create_db() -> None:
    from backend import models  # noqa: F401  (import registers the tables)
    if config.DATABASE_URL.startswith("sqlite:///"):
        db_file = config.ROOT / config.DATABASE_URL.removeprefix("sqlite:///")
        db_file.parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    add_missing_columns()


def add_missing_columns() -> None:
    """Add columns introduced after a table was created (create_all only makes new tables).

    New columns must be nullable so existing rows stay valid.
    """
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing:
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" '
                                      f"{col.type.compile(engine.dialect)}"))


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    with Session(engine) as session:
        yield session
