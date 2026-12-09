"""Shared pytest setup.

DATABASE_PATH is set to a temporary file before any test imports the app. Each
test gets its own database file and its own rate limiter, so writes from one
test never count against another. The real ``backend/data/`` folder is never
opened by the test suite.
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
    from app import store

    real_data = (BACKEND_DIR / "data").resolve()
    assert Path(store.resolve_db_path()).resolve().parent != real_data, (
        "Tests must not open backend/data/"
    )
    yield


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A TestClient backed by a fresh database file and a fresh rate limiter."""
    from fastapi.testclient import TestClient

    from app import main
    from app.security import WriteRateLimiter

    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    main.app.state.rate_limiter = WriteRateLimiter()
    with TestClient(main.app) as test_client:
        yield test_client
