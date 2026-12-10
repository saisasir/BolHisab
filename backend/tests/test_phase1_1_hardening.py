"""Phase 1.1 security, session revocation, multi-store, financial, and migration hardening tests."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import main
from app.core.config import InsecureConfigurationError, allow_legacy_compat, jwt_secret
from app.core.database import session_scope
from app.core.security import create_access_token
from app.services import migration_service
from app.services.migration_service import (
    MigrationVerificationError,
    clear_migration_cache,
    ensure_database_ready,
)


def _auth(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


# ---------------------------------------------------------------------------
# 1. Production Security & Legacy API Fail-Closed Tests
# ---------------------------------------------------------------------------


def test_production_fails_startup_without_strong_jwt_secret(monkeypatch):
    monkeypatch.setenv("BOLHISAB_ENV", "production")
    monkeypatch.delenv("BOLHISAB_JWT_SECRET", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(InsecureConfigurationError):
        main.create_app()

    monkeypatch.setenv("BOLHISAB_JWT_SECRET", "short-secret")
    with pytest.raises(InsecureConfigurationError):
        main.create_app()

    monkeypatch.setenv("BOLHISAB_JWT_SECRET", "change-me-in-production")
    with pytest.raises(InsecureConfigurationError):
        main.create_app()


def test_production_rejects_legacy_compat_enabled(monkeypatch):
    monkeypatch.setenv("BOLHISAB_ENV", "production")
    monkeypatch.setenv("BOLHISAB_JWT_SECRET", "x" * 40)
    monkeypatch.setenv("ALLOW_LEGACY_COMPAT", "true")
    with pytest.raises(InsecureConfigurationError):
        main.create_app()


def test_production_blocks_all_unauthenticated_legacy_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "prod.db"))
    monkeypatch.setenv("BOLHISAB_ENV", "production")
    monkeypatch.setenv("BOLHISAB_JWT_SECRET", "prod-super-strong-jwt-secret-key-1234567890")
    monkeypatch.delenv("ALLOW_LEGACY_COMPAT", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)

    assert allow_legacy_compat() is False
    prod_app = main.create_app()
    with TestClient(prod_app) as prod_client:
        for method, path, body in (
            ("GET", "/api/customers", None),
            ("GET", "/api/transactions", None),
            ("GET", "/api/dashboard", None),
            ("GET", "/api/summary", None),
            ("POST", "/api/interpret", {"text": "Ramesh credit 500"}),
            ("POST", "/api/transactions", {"kind": "expense", "amount": "50"}),
            ("DELETE", "/api/transactions/1", None),
        ):
            resp = (
                prod_client.request(method, path, json=body)
                if body is not None
                else prod_client.request(method, path)
            )
            assert resp.status_code == 401, (method, path, resp.status_code)


# ---------------------------------------------------------------------------
# 2. JWT Logout Revocation, Expiry, Tampering & Secret Hygiene Tests
# ---------------------------------------------------------------------------


def test_logout_revokes_jwt_and_rejects_subsequent_requests(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Owner", "email": "logout@shop.in", "password": "password123"},
    ).json()
    token = reg["access_token"]
    assert "password_hash" not in str(reg)

    assert client.get("/api/v1/auth/me", headers=_auth(token)).status_code == 200

    out = client.post("/api/v1/auth/logout", headers=_auth(token))
    assert out.status_code == 200

    # Token must now be rejected everywhere.
    assert client.get("/api/v1/auth/me", headers=_auth(token)).status_code == 401
    assert client.get("/api/v1/stores", headers=_auth(token)).status_code == 401
    assert client.get("/api/v1/customers", headers=_auth(token)).status_code == 401


def test_expired_and_tampered_tokens_are_rejected(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Owner", "email": "expiry@shop.in", "password": "password123"},
    ).json()
    uid = reg["user"]["id"]

    expired_token, _, _ = create_access_token(
        uid, "expiry@shop.in", expires_delta=timedelta(seconds=-10)
    )
    assert client.get("/api/v1/auth/me", headers=_auth(expired_token)).status_code == 401

    tampered = reg["access_token"][:-4] + "ZZZZ"
    assert client.get("/api/v1/auth/me", headers=_auth(tampered)).status_code == 401

    # Direct token without a DB session record is also rejected.
    orphan_token, _, _ = create_access_token(uid, "expiry@shop.in")
    assert client.get("/api/v1/auth/me", headers=_auth(orphan_token)).status_code == 401


def test_jwt_secret_not_hardcoded_in_production_vercel(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("BOLHISAB_ENV", raising=False)
    monkeypatch.delenv("BOLHISAB_JWT_SECRET", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(InsecureConfigurationError):
        jwt_secret()


# ---------------------------------------------------------------------------
# 3. Multi-Store Membership Lifecycle & Privilege Escalation Tests
# ---------------------------------------------------------------------------


def test_store_member_association_switching_and_privilege_escalation_blocked(client):
    u1 = client.post(
        "/api/v1/auth/register",
        json={"name": "OwnerOne", "email": "o1@shop.in", "password": "password123"},
    ).json()
    t1 = u1["access_token"]
    s1 = u1["user"]["active_store_id"]

    # Create a second store for OwnerOne.
    branch = client.post(
        "/api/v1/stores",
        headers=_auth(t1),
        json={"name": "Branch Store"},
    )
    assert branch.status_code == 200
    s_branch = branch.json()["id"]

    # Register UserTwo (has own isolated store s_u2).
    u2 = client.post(
        "/api/v1/auth/register",
        json={"name": "StaffTwo", "email": "u2@shop.in", "password": "password123"},
    ).json()
    t2 = u2["access_token"]
    s_u2 = u2["user"]["active_store_id"]

    # UserTwo cannot add themselves to s_branch.
    assert (
        client.post(
            f"/api/v1/stores/{s_branch}/members",
            headers=_auth(t2),
            json={"email": "u2@shop.in", "role": "owner"},
        ).status_code
        == 403
    )

    # OwnerOne associates UserTwo as cashier in s_branch.
    added = client.post(
        f"/api/v1/stores/{s_branch}/members",
        headers=_auth(t1),
        json={"email": "u2@shop.in", "role": "cashier"},
    )
    assert added.status_code == 200
    assert added.json()["role"] == "cashier"

    # Duplicate association returns 409.
    assert (
        client.post(
            f"/api/v1/stores/{s_branch}/members",
            headers=_auth(t1),
            json={"email": "u2@shop.in", "role": "manager"},
        ).status_code
        == 409
    )

    # Cashier UserTwo cannot add members or escalate privileges in s_branch.
    assert (
        client.post(
            f"/api/v1/stores/{s_branch}/members",
            headers=_auth(t2),
            json={"email": "nobody@shop.in", "role": "owner"},
        ).status_code
        == 403
    )

    # UserTwo switches to s_branch and writes a customer transaction; isolated from s1 & s_u2.
    assert (
        client.patch(
            f"/api/v1/stores/{s_branch}",
            headers=_auth(t2),
            json={"switch_to": True},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/transactions",
            headers=_auth(t2, s_branch),
            json={"kind": "credit", "customer": "BranchBuyer", "amount": "150"},
        ).status_code
        == 200
    )
    assert "BranchBuyer" in [
        c["name"] for c in client.get("/api/v1/customers", headers=_auth(t1, s_branch)).json()
    ]
    assert "BranchBuyer" not in [
        c["name"] for c in client.get("/api/v1/customers", headers=_auth(t2, s_u2)).json()
    ]
    assert client.get("/api/v1/customers", headers=_auth(t2, s1)).status_code == 403


# ---------------------------------------------------------------------------
# 4. Financial Integrity: Reversal, Undo Mutual Exclusion, Ledger Reconciliation
# ---------------------------------------------------------------------------


def test_reversal_links_ledger_prevents_double_reversal_and_undo_conflict(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Owner", "email": "fin@shop.in", "password": "password123"},
    ).json()
    token = reg["access_token"]
    store_id = reg["user"]["active_store_id"]

    # Record credit +300.00 to Ramesh (seeded balance 750 -> 1050).
    tx = client.post(
        "/api/v1/transactions",
        headers=_auth(token, store_id),
        json={"kind": "credit", "customer": "Ramesh", "amount": "300.00"},
    ).json()
    tx_id = tx["id"]
    assert tx["balance"] == 1050.0

    # Reverse the credit -> balance returns to 750.0.
    rev = client.post(
        f"/api/v1/transactions/{tx_id}/reverse",
        headers=_auth(token, store_id),
        json={"reason": "Wrong entry"},
    )
    assert rev.status_code == 200
    rev_id = rev.json()["reversal_id"]
    assert rev.json()["balance"] == 750.0

    # Repeated reversal must be rejected (409).
    assert (
        client.post(
            f"/api/v1/transactions/{tx_id}/reverse",
            headers=_auth(token, store_id),
            json={"reason": "Again"},
        ).status_code
        == 409
    )

    # Reversing the reversal transaction itself must be rejected (409).
    assert (
        client.post(
            f"/api/v1/transactions/{rev_id}/reverse",
            headers=_auth(token, store_id),
            json={"reason": "Reverse reversal"},
        ).status_code
        == 409
    )

    # Undoing either the original reversed tx or the reversal tx within 30s must fail (409).
    assert (
        client.delete(
            f"/api/v1/transactions/{tx_id}",
            headers=_auth(token, store_id),
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/v1/transactions/{rev_id}",
            headers=_auth(token, store_id),
        ).status_code
        == 409
    )

    # Verify ledger_entries reconciliation and reverses_entry_id linkage.
    with session_scope() as db:
        entries = db.execute(
            text(
                "SELECT id, transaction_id, direction, amount_paise, reverses_entry_id "
                "FROM ledger_entries WHERE store_id = :sid AND transaction_id IN (:t1, :t2) "
                "ORDER BY id"
            ),
            {"sid": store_id, "t1": tx_id, "t2": rev_id},
        ).mappings().all()
        assert len(entries) == 2
        assert entries[1]["reverses_entry_id"] == entries[0]["id"]

        # Full customer balance reconciliation: transactions vs ledger_entries.
        cust_rows = {
            c["name"]: c["balance"]
            for c in client.get("/api/v1/customers", headers=_auth(token, store_id)).json()
        }
        ledger_rows = db.execute(
            text(
                "SELECT c.name, COALESCE(SUM(CASE WHEN l.direction='debit' THEN l.amount_paise "
                "WHEN l.direction='credit' THEN -l.amount_paise ELSE 0 END), 0) AS paise "
                "FROM customers c LEFT JOIN ledger_entries l ON l.customer_id = c.id "
                "WHERE c.store_id = :sid GROUP BY c.id"
            ),
            {"sid": store_id},
        ).mappings()
        for row in ledger_rows:
            assert Decimal(str(cust_rows[row["name"]])) == Decimal(row["paise"]) / Decimal(100)


def test_expense_reversal_updates_dashboard_and_failed_save_rolls_back(client, monkeypatch):
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Owner", "email": "exp@shop.in", "password": "password123"},
    ).json()
    token = reg["access_token"]
    store_id = reg["user"]["active_store_id"]

    before_exp = client.get("/api/v1/dashboard", headers=_auth(token, store_id)).json()[
        "expenses_today"
    ]
    exp_tx = client.post(
        "/api/v1/transactions",
        headers=_auth(token, store_id),
        json={"kind": "expense", "amount": "120.50", "note": "Milk crates"},
    ).json()
    during_exp = client.get("/api/v1/dashboard", headers=_auth(token, store_id)).json()[
        "expenses_today"
    ]
    assert during_exp == pytest.approx(before_exp + 120.50)

    rev = client.post(
        f"/api/v1/transactions/{exp_tx['id']}/reverse",
        headers=_auth(token, store_id),
        json={"reason": "Duplicate bill"},
    )
    assert rev.status_code == 200
    after_exp = client.get("/api/v1/dashboard", headers=_auth(token, store_id)).json()[
        "expenses_today"
    ]
    assert after_exp == pytest.approx(before_exp)

    # Simulate mid-transaction DB failure during idempotency key creation -> full rollback.
    from app.repositories import ledger_repo

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(ledger_repo, "create_idempotency_key", boom)
    safe_client = TestClient(main.app, raise_server_exceptions=False)
    failed = safe_client.post(
        "/api/v1/transactions",
        headers=_auth(token, store_id),
        json={
            "kind": "credit",
            "customer": "RollbackCustomer",
            "amount": "999",
            "idempotency_key": "rollback-key-01",
        },
    )
    assert failed.status_code == 500
    names = [
        c["name"] for c in client.get("/api/v1/customers", headers=_auth(token, store_id)).json()
    ]
    assert "RollbackCustomer" not in names


# ---------------------------------------------------------------------------
# 5. Migration Failure Rollback Safety Test
# ---------------------------------------------------------------------------


def test_failed_migration_rolls_back_leaving_legacy_db_intact(tmp_path, monkeypatch):
    db_file = tmp_path / "rollback_legacy.db"
    raw = sqlite3.connect(str(db_file))
    raw.executescript(
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            phone TEXT DEFAULT ''
        );
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER,
            kind TEXT NOT NULL,
            amount REAL NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        INSERT INTO customers (id, name, phone) VALUES (1, 'Meera', '999');
        INSERT INTO transactions (id, customer_id, kind, amount, note, created_at)
        VALUES (1, 1, 'credit', 250.0, 'Seed', '2026-11-30T10:00:00');
        """
    )
    raw.commit()
    raw.close()

    # Force a verification failure during migration.
    monkeypatch.setattr(migration_service, "to_paise", lambda _amt: 0)
    url = f"sqlite:///{db_file.resolve().as_posix()}"
    clear_migration_cache()

    with pytest.raises(MigrationVerificationError):
        ensure_database_ready(url)

    # Backup exists and legacy database was rolled back untouched.
    backups = list(tmp_path.glob("rollback_legacy.db.bak-*"))
    assert len(backups) == 1
    check = sqlite3.connect(str(db_file))
    tables = {
        r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "customers" in tables
    assert "stores" not in tables
    assert check.execute("SELECT amount FROM transactions WHERE id=1").fetchone()[0] == 250.0
    check.close()
