"""
Test setup: runs before any test imports the app.
Uses a throwaway SQLite database and turns the AI off, so tests need no keys or internet.
"""
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = "sqlite:///" + _tmp.as_posix()
os.environ["AI_ENABLED"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key"

from backend.db import create_db  # noqa: E402

create_db()
