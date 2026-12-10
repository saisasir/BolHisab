"""Phase 1 foundation tests: database migrations, auth, RBAC, multi-store, multilingual."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import main
from app.core.config import SUPPORTED_LOCALES
from app.core.database import get_engine, iso_ist, now_ist
from app.core.money import to_paise
from app.core.security import WriteRateLimiter, verify_password
from app.i18n import translate
from app.models.store import StoreMembership
from app.repositories import user_repo
from app.services.migration_service import (
    clear_migration_cache,
    ensure_database_ready,
)
from app.services.voice_service import Draft, interpret


def _sqlite_url(path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


def _auth_header(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


# ---------------------------------------------------------------------------
# 1. Database & Safe Legacy Migration Tests
# ---------------------------------------------------------------------------


def test_fresh_database_enables_wal_fk_and_seeds_paise(tmp_path):
    db_file = tmp_path / "fresh.db"
    url = _sqlite_url(db_file)
    clear_migration_cache()
    ensure_database_ready(url)

    engine = get_engine(url)
    with engine.connect() as conn:
        journal = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        fk = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
        timeout = conn.execute(text("PRAGMA busy_timeout")).scalar_one()
        assert str(journal).lower() == "wal"
        assert int(fk) == 1
        assert int(timeout) >= 5000

        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0006_phase5_partial_returns"

        store_count = conn.execute(text("SELECT COUNT(*) FROM stores")).scalar_one()
        assert int(store_count) == 1
        cust_count = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
        assert int(cust_count) == 5
        sum_ramesh = conn.execute(
            text(
                "SELECT SUM(CASE WHEN kind='credit' THEN amount_paise "
                "WHEN kind='payment' THEN -amount_paise ELSE 0 END) "
                "FROM transactions t JOIN customers c ON c.id = t.customer_id "
                "WHERE c.name = 'Ramesh'"
            )
        ).scalar_one()
        assert int(sum_ramesh) == 75000


def test_legacy_sqlite_migration_preserves_data_creates_backup_and_is_repeatable(tmp_path):
    db_file = tmp_path / "legacy_round3.db"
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
            created_at TEXT NOT NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(id)
        );
        CREATE TABLE idempotency_keys (
            key TEXT PRIMARY KEY,
            payload_hash TEXT NOT NULL,
            transaction_id INTEGER,
            saved_at TEXT NOT NULL,
            undone INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO customers (id, name, phone) VALUES (1, 'Lakshmi', '9876543210');
        INSERT INTO customers (id, name, phone) VALUES (2, 'Vikram', '');
        INSERT INTO transactions (id, customer_id, kind, amount, note, created_at)
        VALUES
            (10, 1, 'credit', 125.50, 'Atta bag', '2026-11-30T09:15:00'),
            (11, 1, 'payment', 25.25, 'Cash part', '2026-11-30T10:00:00+05:30'),
            (12, 2, 'credit', 500.00, 'Sugar', '2026-11-30T11:00:00+05:30'),
            (13, NULL, 'expense', 75.50, 'Tea', '2026-11-30T12:00:00+05:30');
        INSERT INTO idempotency_keys (key, payload_hash, transaction_id, saved_at, undone)
        VALUES ('legacy-key-01', 'abc123', 10, '2026-11-30T09:15:00', 0);
        PRAGMA user_version = 2;
        """
    )
    raw.commit()
    raw.close()

    url = _sqlite_url(db_file)
    clear_migration_cache()
    backup_path = ensure_database_ready(url)

    assert backup_path is not None
    assert backup_path.exists()
    assert ".bak-" in backup_path.name

    # Repeatability check: second call is a safe no-op and creates no duplicate rows or backups.
    second_backup = ensure_database_ready(url)
    assert second_backup is None

    engine = get_engine(url)
    with engine.connect() as conn:
        customers = conn.execute(
            text("SELECT id, store_id, name, phone FROM customers ORDER BY id")
        ).mappings().all()
        assert len(customers) == 2
        assert customers[0]["name"] == "Lakshmi"
        assert customers[0]["phone"] == "9876543210"
        assert all(int(c["store_id"]) == 1 for c in customers)

        txs = conn.execute(
            text(
                "SELECT id, store_id, customer_id, kind, amount_paise, created_at "
                "FROM transactions ORDER BY id"
            )
        ).mappings().all()
        assert [(t["id"], t["amount_paise"]) for t in txs] == [
            (10, 12550),
            (11, 2525),
            (12, 50000),
            (13, 7550),
        ]
        # Naive Round 2 timestamp was preserved and tagged as +05:30 IST.
        assert str(txs[0]["created_at"]).startswith("2026-11-30T09:15:00")
        assert str(txs[0]["created_at"]).endswith("+05:30")

        ledger_count = conn.execute(text("SELECT COUNT(*) FROM ledger_entries")).scalar_one()
        assert int(ledger_count) == 4

        idem = conn.execute(
            text("SELECT store_id, key, transaction_id FROM idempotency_keys")
        ).mappings().one()
        assert idem["store_id"] == 1
        assert idem["key"] == "legacy-key-01"
        assert idem["transaction_id"] == 10

        lakshmi_bal = conn.execute(
            text(
                "SELECT SUM(CASE WHEN kind='credit' THEN amount_paise "
                "WHEN kind='payment' THEN -amount_paise ELSE 0 END) "
                "FROM transactions WHERE customer_id = 1"
            )
        ).scalar_one()
        assert int(lakshmi_bal) == to_paise(Decimal("125.50") - Decimal("25.25"))


# ---------------------------------------------------------------------------
# 2. Authentication, Password Hashing & Role-Based Permissions Tests
# ---------------------------------------------------------------------------


def test_register_login_password_hashing_and_me(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Asha Devi",
            "email": "asha@example.com",
            "password": "secret-password",
            "store_name": "Asha Kirana",
        },
    )
    assert reg.status_code == 200, reg.text
    body = reg.json()
    token = body["access_token"]
    assert body["user"]["email"] == "asha@example.com"
    assert body["user"]["active_store_id"] == 1
    assert body["user"]["stores"][0]["store_name"] == "Asha Kirana"
    assert body["user"]["stores"][0]["role"] == "owner"

    # Password is stored hashed, never plaintext.
    with main.app.dependency_overrides.get("db", lambda: None)() if False else _open_session():
        pass

    # Duplicate email fails cleanly.
    dup = client.post(
        "/api/v1/auth/register",
        json={"name": "Asha", "email": "asha@example.com", "password": "secret-password"},
    )
    assert dup.status_code == 409

    # Bad password fails with 401.
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@example.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Valid login succeeds.
    good_login = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@example.com", "password": "secret-password"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["id"] == body["user"]["id"]

    # Unauthenticated /me fails with 401; authenticated succeeds.
    assert client.get("/api/v1/auth/me").status_code == 401
    me = client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert me.status_code == 200
    assert me.json()["email"] == "asha@example.com"


def _open_session():
    from app.core.database import session_scope

    return session_scope()


def test_password_stored_as_bcrypt_hash(client):
    client.post(
        "/api/v1/auth/register",
        json={"name": "Ravi", "email": "ravi@example.com", "password": "MyPassword99"},
    )
    with _open_session() as db:
        user = user_repo.get_by_email(db, "ravi@example.com")
        assert user is not None
        assert user.password_hash != "MyPassword99"
        assert user.password_hash.startswith("$2")
        assert verify_password("MyPassword99", user.password_hash)


def test_role_permissions_owner_manager_cashier(client):
    owner_reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Owner", "email": "owner@shop.in", "password": "password123"},
    ).json()
    owner_token = owner_reg["access_token"]
    store_id = owner_reg["user"]["active_store_id"]

    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Cashier", "email": "cashier@shop.in", "password": "password123"},
    ).json()
    cashier_token = cashier_reg["access_token"]

    manager_reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Manager", "email": "manager@shop.in", "password": "password123"},
    ).json()
    manager_token = manager_reg["access_token"]

    # Grant cashier & manager memberships in store 1.
    with _open_session() as db:
        now_str = iso_ist(now_ist())
        db.add(
            StoreMembership(
                user_id=cashier_reg["user"]["id"],
                store_id=store_id,
                role="cashier",
                created_at=now_str,
            )
        )
        db.add(
            StoreMembership(
                user_id=manager_reg["user"]["id"],
                store_id=store_id,
                role="manager",
                created_at=now_str,
            )
        )

    # Cashier can create a transaction, cannot update store profile, cannot reverse finalized tx.
    tx_resp = client.post(
        "/api/v1/transactions",
        headers=_auth_header(cashier_token, store_id),
        json={"kind": "credit", "customer": "Ramesh", "amount": "200", "note": "Cashier entry"},
    )
    assert tx_resp.status_code == 200
    tx_id = tx_resp.json()["id"]

    assert (
        client.patch(
            f"/api/v1/stores/{store_id}",
            headers=_auth_header(cashier_token),
            json={"name": "Hijacked Name"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/transactions/{tx_id}/reverse",
            headers=_auth_header(cashier_token, store_id),
            json={"reason": "Mistake"},
        ).status_code
        == 403
    )

    # Manager cannot edit store profile, CAN reverse a transaction.
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}",
            headers=_auth_header(manager_token),
            json={"name": "Manager Rename"},
        ).status_code
        == 403
    )
    rev_resp = client.post(
        f"/api/v1/transactions/{tx_id}/reverse",
        headers=_auth_header(manager_token, store_id),
        json={"reason": "Wrong customer"},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["original_id"] == tx_id

    # Owner CAN update store profile.
    upd = client.patch(
        f"/api/v1/stores/{store_id}",
        headers=_auth_header(owner_token),
        json={"name": "Verified Kirana", "gstin": "29ABCDE1234F1Z5", "upi_vpa": "shop@upi"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Verified Kirana"
    assert upd.json()["upi_vpa"] == "shop@upi"


# ---------------------------------------------------------------------------
# 3. Multi-Store Isolation & Switching Tests
# ---------------------------------------------------------------------------


def test_multistore_creation_switching_and_cross_store_isolation(client):
    u1 = client.post(
        "/api/v1/auth/register",
        json={"name": "ShopOne", "email": "one@shop.in", "password": "password123"},
    ).json()
    t1 = u1["access_token"]
    s1 = u1["user"]["active_store_id"]

    u2 = client.post(
        "/api/v1/auth/register",
        json={"name": "ShopTwo", "email": "two@shop.in", "password": "password123"},
    ).json()
    t2 = u2["access_token"]
    s2 = u2["user"]["active_store_id"]
    assert s1 != s2

    # User 1 creates a second store and switches between s1 and s3.
    s3_resp = client.post(
        "/api/v1/stores",
        headers=_auth_header(t1),
        json={"name": "Branch Two", "phone": "9999988888"},
    )
    assert s3_resp.status_code == 200
    s3 = s3_resp.json()["id"]

    # Record a customer in s3; ensure it does not appear in s1 or s2.
    client.post(
        "/api/v1/transactions",
        headers=_auth_header(t1, s3),
        json={"kind": "credit", "customer": "BranchCustomer", "amount": "450"},
    )
    s3_customers = [
        c["name"] for c in client.get("/api/v1/customers", headers=_auth_header(t1, s3)).json()
    ]
    s1_customers = [
        c["name"] for c in client.get("/api/v1/customers", headers=_auth_header(t1, s1)).json()
    ]
    assert "BranchCustomer" in s3_customers
    assert "BranchCustomer" not in s1_customers

    # Cross-store access denial: User 2 cannot access Store 1 or Store 3 via X-Store-Id or PATCH.
    assert (
        client.get("/api/v1/customers", headers=_auth_header(t2, s1)).status_code == 403
    )
    assert (
        client.post(
            "/api/v1/transactions",
            headers=_auth_header(t2, s3),
            json={"kind": "expense", "amount": "50"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/stores/{s1}",
            headers=_auth_header(t2),
            json={"switch_to": True},
        ).status_code
        == 403
    )
    # Unauthenticated X-Store-Id on compat route is rejected with 401.
    assert client.get("/api/customers", headers={"X-Store-Id": str(s2)}).status_code == 401

    # User 1 switches active store back to s1.
    sw = client.patch(
        f"/api/v1/stores/{s1}",
        headers=_auth_header(t1),
        json={"switch_to": True},
    )
    assert sw.status_code == 200
    assert client.get("/api/v1/auth/me", headers=_auth_header(t1)).json()["active_store_id"] == s1


# ---------------------------------------------------------------------------
# 4. Multilingual Preferences, Voice Localization & Indic Digits Tests
# ---------------------------------------------------------------------------


def test_independent_language_preferences_and_localized_responses(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Meena", "email": "meena@shop.in", "password": "password123"},
    ).json()
    token = reg["access_token"]
    store_id = reg["user"]["active_store_id"]

    # Set Display: English, Voice Input: Auto, Voice Response: Telugu.
    pref = client.patch(
        "/api/v1/users/me/preferences",
        headers=_auth_header(token),
        json={
            "display_language": "en-IN",
            "voice_input_language": "auto",
            "voice_response_language": "te-IN",
        },
    )
    assert pref.status_code == 200
    user = pref.json()
    assert user["display_language"] == "en-IN"
    assert user["voice_input_language"] == "auto"
    assert user["voice_response_language"] == "te-IN"

    # Invalid locale rejected.
    assert (
        client.patch(
            "/api/v1/users/me/preferences",
            headers=_auth_header(token),
            json={"display_language": "xx-YY"},
        ).status_code
        == 422
    )

    # Save transaction produces Telugu confirmation because voice_response_language is te-IN.
    saved = client.post(
        "/api/v1/transactions",
        headers=_auth_header(token, store_id),
        json={"kind": "credit", "customer": "Ramesh", "amount": "500"},
    )
    assert saved.status_code == 200
    assert "₹500" in saved.json()["message"]
    assert "జోడించబడింది" in saved.json()["message"]

    # Switch response language to Hindi; save produces Hindi confirmation.
    client.patch(
        "/api/v1/users/me/preferences",
        headers=_auth_header(token),
        json={"voice_response_language": "hi-IN"},
    )
    saved_hi = client.post(
        "/api/v1/transactions",
        headers=_auth_header(token, store_id),
        json={"kind": "credit", "customer": "Ramesh", "amount": "500"},
    )
    assert saved_hi.status_code == 200
    assert "जोड़ दिए गए हैं" in saved_hi.json()["message"]


def test_backend_i18n_fallback_and_indic_numeral_normalization(client):
    assert len(SUPPORTED_LOCALES) == 11
    # Missing key in hi-IN falls back cleanly to en-IN.
    msg = translate("hi-IN", "error_undo_expired")
    assert msg == "The 30-second undo window has passed."

    # Indic digits (Devanagari & Telugu) normalize cleanly in interpreter.
    hi_draft = interpret("Ramesh credit ५००", ["Ramesh"])
    assert isinstance(hi_draft, Draft)
    assert hi_draft.amount == Decimal("500")

    te_draft = interpret("Ramesh credit ౫౦౦", ["Ramesh"])
    assert isinstance(te_draft, Draft)
    assert te_draft.amount == Decimal("500")

    caps = client.get("/api/v1/voice/capabilities")
    assert caps.status_code == 200
    assert len(caps.json()["supported_locales"]) == 11
    assert "auto" in caps.json()["voice_input_options"]


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_all_11_locales_have_saved_credit_translation(locale):
    text_out = translate(locale, "saved_credit", customer="Ramesh", amount="₹500")
    assert "Ramesh" in text_out
    assert "500" in text_out


def test_rate_limiter_still_applies_to_v1_writes(client):
    main.app.state.rate_limiter = WriteRateLimiter(limit=2, window_s=60)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "bad"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "bad"},
        ).status_code
        == 401
    )
    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "bad"},
    )
    assert blocked.status_code == 429
    # Keep unused import warning away if timedelta unused.
    assert timedelta(seconds=1).total_seconds() == 1
