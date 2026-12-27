"""SQLite engine and per-request session dependency."""
from collections.abc import Iterator

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

from backend import config

# check_same_thread=False: FastAPI may use the connection from different threads
engine = create_engine(config.DATABASE_URL, connect_args={"check_same_thread": False})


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
