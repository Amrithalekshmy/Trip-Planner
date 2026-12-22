"""
Database setup. SQLite is a single file on disk, so there's no server to install.
SQLModel lets us define tables as Python classes (see models.py).
"""
from collections.abc import Iterator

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


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    with Session(engine) as session:
        yield session
