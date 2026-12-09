"""Regression tests for F-07 (duplicate save) and F-08 (ephemeral storage not reported).

Works with the public HTTP API. F-08 starts the app in a subprocess because the
storage mode is decided at import time.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_f07_same_save_key_twice_stores_one_transaction(client):
    # The frontend sends idempotency_key on every save (design: Key Flows).
    # Round 2 ignores the key and stores a second row.
    body = {
        "kind": "credit",
        "customer": "Ramesh",
        "amount": 250,
        "note": "dup-check",
        "idempotency_key": "dup-test-0001",
    }
    first = client.post("/api/transactions", json=body)
    second = client.post("/api/transactions", json=body)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    rows = client.get("/api/transactions", params={"limit": 100}).json()
    matching = [r for r in rows if r["note"] == "dup-check"]
    assert len(matching) == 1, f"expected one stored row, found {len(matching)}"


def test_f08_health_reports_ephemeral_storage_on_vercel():
    code = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from app import main\n"
        "print(json.dumps(TestClient(main.app).get('/health').json()))\n"
    )
    env = {**os.environ, "VERCEL": "1", "DATABASE_PATH": "/tmp/bolhisab-regression.db"}
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    body = json.loads(proc.stdout.strip().splitlines()[-1])
    assert body.get("storage_mode") == "ephemeral", body
