"""Shared pytest setup.

DATABASE_PATH must point at a temporary file before ``app.main`` is imported,
because ``app.main`` creates its database at import time. The real
``backend/data/`` folder is never opened by the test suite.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TEST_DIR = Path(tempfile.mkdtemp(prefix="bolhisab-test-"))
os.environ["DATABASE_PATH"] = str(_TEST_DIR / "session.db")
os.environ.pop("VERCEL", None)


@pytest.fixture(scope="session", autouse=True)
def _never_touch_real_data_folder():
    from app import main

    real_data = (BACKEND_DIR / "data").resolve()
    assert Path(main.DB_PATH).resolve().parent != real_data, (
        "Tests must not open backend/data/"
    )
    yield


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A TestClient backed by a fresh, seeded database file per test."""
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    with TestClient(main.app) as test_client:
        yield test_client
