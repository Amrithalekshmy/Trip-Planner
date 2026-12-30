"""Use a temporary database and disable the LLM before the app is imported.

Set TEST_DATABASE_URL to run the suite against another database (CI uses PostgreSQL).
"""
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or "sqlite:///" + _tmp.as_posix()
os.environ["AI_ENABLED"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key"

from backend.db import create_db  # noqa: E402

create_db()
