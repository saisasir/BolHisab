"""Phase 2 tests: Customers, households, members, aliases, accounting, and voice."""

from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from alembic import command
from app import main
from app.core.config import BACKEND_DIR
from app.core.database import dispose_engines, get_engine, now_ist, session_scope
from app.services.ledger_service import SaveRequest, payload_hash, save_transaction
from app.services.migration_service import clear_migration_cache, ensure_database_ready


def _auth(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


def _setup_owner_and_store(
    tmp_path,
    monkeypatch,
    *,
    db_name: str = "phase2.db",
    email: str = "owner@kirana.in",
    store_name: str = "Lakshmi Kirana",
) -> tuple[TestClient, str, int]:
    db_file = tmp_path / db_name
    dispose_engines()
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_migration_cache()
    ensure_database_ready(f"sqlite:///{db_file.as_posix()}", seed_demo=False)
    app = main.create_app()
    client = TestClient(app)
    res = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Shop Owner",
            "email": email,
            "password": "StrongPassword123",
            "store_name": store_name,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return client, body["access_token"], body["user"]["active_store_id"]


# ---------------------------------------------------------------------------
# 1. Customers: CRUD, search, pagination, duplicate detection & isolation
# ---------------------------------------------------------------------------


def test_customer_search_pagination_aliases_and_duplicate_confirmation(tmp_path, monkeypatch):
    client, token, store_id = _setup_owner_and_store(tmp_path, monkeypatch)
    headers = _auth(token, store_id)

    c1 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "name": "Ramesh Kumar",
            "phone": "9876543210",
            "address": "MG Road",
            "aliases": ["Ramesh", "RK"],
        },
    )
    assert c1.status_code == 201, c1.text
    ramesh = c1.json()
    assert ramesh["customer_code"].startswith("CUST-")
    assert ramesh["account_type"] == "individual"
    assert len(ramesh["aliases"]) == 2

    # Duplicate check by phone OR exact name rejects with 409 unless confirm_duplicate=True
    dup_by_name = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh Kumar", "phone": "9111122222"},
    )
    assert dup_by_name.status_code == 409
    dup_body = dup_by_name.json()
    assert dup_body["code"] == "duplicate_customer"
    assert dup_body["duplicates"][0]["id"] == ramesh["id"]

    # Confirm creating a separate distinct customer with the same name
    confirmed = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh Kumar", "phone": "9111122222", "confirm_duplicate": True},
    )
    assert confirmed.status_code == 201
    ramesh2 = confirmed.json()
    assert ramesh2["id"] != ramesh["id"]
    assert ramesh2["customer_code"] != ramesh["customer_code"]

    # Add a third customer Priya and mark one inactive for filter testing
    priya = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Priya Verma", "phone": "9988776655"},
    ).json()
    patch_res = client.patch(
        f"/api/v1/customers/{ramesh2['id']}",
        headers=headers,
        json={"status": "inactive", "notes": "Moved away"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "inactive"

    # Search by alias ("RK"), phone, customer_code, and pagination
    by_alias = client.get(
        "/api/v1/customers", headers=headers, params={"q": "RK", "paginated": True}
    ).json()
    assert by_alias["total"] == 1
    assert by_alias["items"][0]["id"] == ramesh["id"]

    by_phone = client.get(
        "/api/v1/customers", headers=headers, params={"q": "9988776655", "paginated": True}
    ).json()
    assert by_phone["total"] == 1
    assert by_phone["items"][0]["id"] == priya["id"]

    by_code = client.get(
        "/api/v1/customers",
        headers=headers,
        params={"q": priya["customer_code"], "paginated": True},
    ).json()
    assert by_code["total"] == 1

    # Active vs inactive status filter
    active_page = client.get(
        "/api/v1/customers",
        headers=headers,
        params={"status": "active", "page": 1, "page_size": 1},
    ).json()
    assert active_page["total"] == 2
    assert len(active_page["items"]) == 1

    inactive_page = client.get(
        "/api/v1/customers",
        headers=headers,
        params={"status": "inactive", "paginated": True},
    ).json()
    assert inactive_page["total"] == 1
    assert inactive_page["items"][0]["id"] == ramesh2["id"]


# ---------------------------------------------------------------------------
# 2. Households, family members, permissions & cross-store isolation
# ---------------------------------------------------------------------------


def test_household_lifecycle_permissions_soft_delete_and_store_isolation(tmp_path, monkeypatch):
    client, token_a, store_a = _setup_owner_and_store(
        tmp_path, monkeypatch, db_name="iso.db", email="a@store.in", store_name="Store A"
    )
    reg_b = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner B",
            "email": "b@store.in",
            "password": "StrongPassword123",
            "store_name": "Store B",
        },
    ).json()
    token_b = reg_b["access_token"]
    store_b = reg_b["user"]["active_store_id"]

    headers_a = _auth(token_a, store_a)
    headers_b = _auth(token_b, store_b)

    ramesh = client.post(
        "/api/v1/customers", headers=headers_a, json={"name": "Ramesh"}
    ).json()
    ravi = client.post(
        "/api/v1/customers", headers=headers_a, json={"name": "Ravi"}
    ).json()
    priya = client.post(
        "/api/v1/customers", headers=headers_a, json={"name": "Priya"}
    ).json()
    stranger_b = client.post(
        "/api/v1/customers", headers=headers_b, json={"name": "StoreB Cust"}
    ).json()

    # Create household with Ramesh as primary + Ravi as member
    hh_res = client.post(
        "/api/v1/households",
        headers=headers_a,
        json={
            "primary_customer_id": ramesh["id"],
            "household_name": "Ramesh Family",
            "members": [
                {
                    "customer_id": ravi["id"],
                    "relationship": "son",
                    "role": "authorized_purchaser",
                    "can_make_purchases": True,
                    "can_make_payments": False,
                }
            ],
        },
    )
    assert hh_res.status_code == 201, hh_res.text
    hh = hh_res.json()
    assert hh["primary_customer_id"] == ramesh["id"]
    assert hh["member_count"] == 2  # primary + Ravi

    # Duplicate membership rejected
    dup_mem = client.post(
        f"/api/v1/households/{hh['id']}/members",
        headers=headers_a,
        json={"customer_id": ravi["id"], "relationship": "son"},
    )
    assert dup_mem.status_code == 409

    # Cross-store customer cannot be added to Store A household
    cross_mem = client.post(
        f"/api/v1/households/{hh['id']}/members",
        headers=headers_a,
        json={"customer_id": stranger_b["id"], "relationship": "cousin"},
    )
    assert cross_mem.status_code == 404

    # Add Priya as authorized payer
    add_priya = client.post(
        f"/api/v1/households/{hh['id']}/members",
        headers=headers_a,
        json={
            "customer_id": priya["id"],
            "relationship": "daughter",
            "role": "authorized_payer",
            "can_make_purchases": False,
            "can_make_payments": True,
        },
    )
    assert add_priya.status_code == 201
    priya_mem_id = add_priya.json()["id"]

    # Ravi buys 350 -> allowed; Ravi paying -> denied (403) because can_make_payments=False
    buy_res = client.post(
        "/api/v1/transactions",
        headers=headers_a,
        json={
            "kind": "credit",
            "amount": "350.00",
            "household_id": hh["id"],
            "purchased_by_customer_id": ravi["id"],
            "description": "Atta and oil",
        },
    )
    assert buy_res.status_code == 200, buy_res.text
    assert buy_res.json()["balance"] == pytest.approx(350.0)

    ravi_pay_denied = client.post(
        "/api/v1/transactions",
        headers=headers_a,
        json={
            "kind": "payment",
            "amount": "100.00",
            "household_id": hh["id"],
            "paid_by_customer_id": ravi["id"],
        },
    )
    assert ravi_pay_denied.status_code == 403

    # Priya pays 200 -> allowed; remaining balance = 150
    pay_res = client.post(
        "/api/v1/transactions",
        headers=headers_a,
        json={
            "kind": "payment",
            "amount": "200.00",
            "household_id": hh["id"],
            "paid_by_customer_id": priya["id"],
            "description": "UPI payment",
        },
    )
    assert pay_res.status_code == 200, pay_res.text
    assert pay_res.json()["balance"] == pytest.approx(150.0)

    # Deactivate Priya without deleting historical records
    del_priya = client.delete(
        f"/api/v1/households/{hh['id']}/members/{priya_mem_id}",
        headers=headers_a,
    )
    assert del_priya.status_code == 200
    assert del_priya.json()["status"] == "inactive"

    # Household statement still retains Priya's 200 payment & Ravi's 350 purchase!
    stmt = client.get(f"/api/v1/households/{hh['id']}/statement", headers=headers_a).json()
    assert stmt["closing_balance"] == pytest.approx(150.0)
    assert stmt["total_purchases"] == pytest.approx(350.0)
    assert stmt["total_payments"] == pytest.approx(200.0)
    assert len(stmt["entries"]) == 2
    assert stmt["entries"][0]["purchased_by_name"] == "Ravi"
    assert stmt["entries"][1]["paid_by_name"] == "Priya"

    # Store B cannot view Store A's customer or household
    assert client.get(f"/api/v1/households/{hh['id']}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/customers/{ramesh['id']}", headers=headers_b).status_code == 404


# ---------------------------------------------------------------------------
# 3. Financial workflows: partial payment, advance overpayment, reversal, rollback & RBAC
# ---------------------------------------------------------------------------


def test_overpayment_advance_reversal_idempotency_and_reconciliation(tmp_path, monkeypatch):
    client, token, store_id = _setup_owner_and_store(tmp_path, monkeypatch, db_name="fin.db")
    headers = _auth(token, store_id)

    # Create cashier user in Store
    cashier_res = client.post(
        "/api/v1/auth/register",
        json={"name": "Cashier", "email": "cashier@kirana.in", "password": "StrongPassword123"},
    )
    assert cashier_res.status_code == 200
    cashier_token = cashier_res.json()["access_token"]
    with session_scope() as db:
        cid = db.execute(
            text("SELECT id FROM users WHERE email='cashier@kirana.in'")
        ).scalar_one()
        db.execute(
            text(
                "INSERT INTO store_memberships (user_id, store_id, role, is_active, created_at) "
                "VALUES (:uid, :sid, 'cashier', 1, '2026-12-10T10:00:00+05:30')"
            ),
            {"uid": cid, "sid": store_id},
        )
    cashier_headers = _auth(cashier_token, store_id)

    cust = client.post(
        "/api/v1/customers", headers=headers, json={"name": "Suresh"}
    ).json()

    # Purchase 500
    tx1 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "credit",
            "customer_id": cust["id"],
            "amount": "500.00",
            "idempotency_key": "idem-key-0001",
        },
    ).json()
    assert tx1["outstanding"] == pytest.approx(500.0)

    # Duplicate retry replays exact transaction without double-debiting
    tx1_replay = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "credit",
            "customer_id": cust["id"],
            "amount": "500.00",
            "idempotency_key": "idem-key-0001",
        },
    ).json()
    assert tx1_replay["replayed"] is True
    assert tx1_replay["id"] == tx1["id"]

    # Partial payment 200 -> 300 due, then 500 paid -> 200 advance credit.
    client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer_id": cust["id"], "amount": "200.00"},
    )
    overpay = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer_id": cust["id"], "amount": "500.00"},
    ).json()
    assert overpay["balance"] == pytest.approx(-200.0)
    assert overpay["outstanding"] == pytest.approx(0.0)
    assert overpay["advance"] == pytest.approx(200.0)

    # Cashier cannot post audited balance adjustment or manage households
    adj_denied = client.post(
        "/api/v1/transactions",
        headers=cashier_headers,
        json={
            "kind": "credit",
            "customer_id": cust["id"],
            "amount": "100.00",
            "transaction_type": "adjustment",
            "adjustment_direction": "debit",
        },
    )
    assert adj_denied.status_code == 403
    assert (
        client.post(
            "/api/v1/households",
            headers=cashier_headers,
            json={"primary_customer_id": cust["id"], "household_name": "Denied"},
        ).status_code
        == 403
    )

    # Reversal restores balance and records auditable credit_reversal entry
    rev = client.post(
        f"/api/v1/transactions/{tx1['id']}/reverse",
        headers=headers,
        json={"reason": "Wrong customer"},
    )
    assert rev.status_code == 200

    stmt = client.get(f"/api/v1/customers/{cust['id']}/statement", headers=headers).json()
    assert stmt["closing_balance_paise"] == -70000
    assert stmt["advance_paise"] == 70000
    assert any(e["transaction_type"] == "credit_reversal" for e in stmt["entries"])

    # Verify ledger_entries sum strictly equals closing_balance_paise
    with session_scope() as db:
        le_sum = db.execute(
            text(
                "SELECT COALESCE(SUM(CASE WHEN direction='debit' THEN amount_paise "
                "WHEN direction='credit' THEN -amount_paise ELSE 0 END), 0) "
                "FROM ledger_entries WHERE store_id=:sid AND customer_id=:cid"
            ),
            {"sid": store_id, "cid": cust["id"]},
        ).scalar_one()
        assert int(le_sum) == stmt["closing_balance_paise"]


def test_atomic_rollback_on_save_failure(tmp_path, monkeypatch):
    _, _, store_id = _setup_owner_and_store(tmp_path, monkeypatch, db_name="rollback.db")
    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        with session_scope() as db:
            save_transaction(
                db,
                store_id=store_id,
                user_id=None,
                req=SaveRequest(kind="credit", amount=Decimal("250.00"), customer="Anita", note=""),
                key="rollback-key-01",
                payload_hash_value=payload_hash("credit", "Anita", Decimal("250.00"), ""),
                now=now_ist(),
            )
            raise RuntimeError("Simulated DB failure")

    with session_scope() as db:
        tx_count = db.execute(text("SELECT COUNT(*) FROM transactions")).scalar_one()
        cust_count = db.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
        assert int(tx_count) == 0
        assert int(cust_count) == 0


# ---------------------------------------------------------------------------
# 4. Safe migration from 0002 -> 0003 with backup and balance preservation
# ---------------------------------------------------------------------------


def test_upgrade_migration_0002_to_0003_creates_backup_and_preserves_balances(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "upgrade_0002.db"
    dispose_engines()
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_migration_cache()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = get_engine(url)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0002_phase1_1_hardening")
        conn.execute(
            text(
                "INSERT INTO stores (name, owner_name, is_active, created_at) "
                "VALUES ('Old Store', 'Owner', 1, '2026-12-01T10:00:00+05:30')"
            )
        )
        sid = conn.execute(text("SELECT id FROM stores LIMIT 1")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO customers (store_id, name, phone, created_at) "
                "VALUES (:sid, 'Ramesh', '9876543210', '2026-12-01T10:00:00+05:30')"
            ),
            {"sid": sid},
        )
        cid = conn.execute(text("SELECT id FROM customers LIMIT 1")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO transactions "
                "(store_id, customer_id, kind, amount_paise, note, is_reversed, created_at) "
                "VALUES (:sid, :cid, 'credit', 45050, 'Old rice', 0, '2026-12-01T11:00:00+05:30')"
            ),
            {"sid": sid, "cid": cid},
        )
    dispose_engines()

    backup = ensure_database_ready(url, seed_demo=False)
    assert backup is not None and backup.exists()

    with sqlite3.connect(str(db_file)) as raw:
        version = raw.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert version == "0006_phase5_partial_returns"
        cust_row = raw.execute(
            "SELECT customer_code, account_type, status FROM customers"
        ).fetchone()
        assert cust_row[0].startswith("CUST-")
        assert cust_row[1] == "individual"
        assert cust_row[2] == "active"
        tx_row = raw.execute(
            "SELECT transaction_type, amount_paise, reference_id FROM transactions"
        ).fetchone()
        assert tx_row[0] == "credit"
        assert tx_row[1] == 45050
        assert tx_row[2].startswith("TX-")


# ---------------------------------------------------------------------------
# 5. Multilingual voice interpretation & entity resolution
# ---------------------------------------------------------------------------


def test_multilingual_voice_households_aliases_and_confirmation_safety(tmp_path, monkeypatch):
    client, token, store_id = _setup_owner_and_store(tmp_path, monkeypatch, db_name="voice.db")
    headers = _auth(token, store_id)

    # Create customers in English, Hindi, Telugu names/aliases + household
    ramesh = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh", "aliases": ["रमेश", "రమేష్", "Ramesh anna"]},
    ).json()
    ravi = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ravi", "aliases": ["रवि", "రవి"]},
    ).json()
    priya = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Priya", "aliases": ["प्रिया", "ప్రియా"]},
    ).json()

    client.post(
        "/api/v1/households",
        headers=headers,
        json={
            "primary_customer_id": ramesh["id"],
            "household_name": "Ramesh Household",
            "members": [
                {"customer_id": ravi["id"], "relationship": "son"},
                {"customer_id": priya["id"], "relationship": "daughter"},
            ],
        },
    )

    samples = [
        ("Ramesh bought groceries for 500 rupees.", "credit", 500.0, ramesh["id"], None, None),
        (
            "Ravi bought 300 rupees on Ramesh's account.",
            "credit",
            300.0,
            ramesh["id"],
            ravi["id"],
            None,
        ),
        (
            "Priya paid 200 rupees for Ramesh.",
            "payment",
            200.0,
            ramesh["id"],
            None,
            priya["id"],
        ),
        ("रमेश के खाते में 500 रुपये जोड़ो।", "credit", 500.0, ramesh["id"], None, None),
        (
            "रवि ने रमेश के खाते में 300 रुपये का सामान लिया।",
            "credit",
            300.0,
            ramesh["id"],
            ravi["id"],
            None,
        ),
        (
            "प्रिया ने रमेश के खाते में 200 रुपये जमा किए।",
            "payment",
            200.0,
            ramesh["id"],
            None,
            priya["id"],
        ),
        ("రమేష్ ఖాతాలో 500 రూపాయలు రాయండి.", "credit", 500.0, ramesh["id"], None, None),
        (
            "రవి రమేష్ ఖాతాలో 300 రూపాయల సరుకులు తీసుకున్నాడు.",
            "credit",
            300.0,
            ramesh["id"],
            ravi["id"],
            None,
        ),
        (
            "ప్రియా రమేష్ ఖాతాలో 200 రూపాయలు చెల్లించింది.",
            "payment",
            200.0,
            ramesh["id"],
            None,
            priya["id"],
        ),
        ("Ramesh anna ke account mein 500 add karo.", "credit", 500.0, ramesh["id"], None, None),
    ]

    for text_cmd, exp_kind, exp_amt, exp_cid, exp_buyer, exp_payer in samples:
        res = client.post("/api/v1/interpret", headers=headers, json={"text": text_cmd})
        assert res.status_code == 200, f"{text_cmd}: {res.text}"
        body = res.json()
        assert body["action"] == "transaction", f"{text_cmd} -> {body}"
        assert body["kind"] == exp_kind, text_cmd
        assert body["amount"] == pytest.approx(exp_amt), text_cmd
        assert body["customer_id"] == exp_cid, text_cmd
        assert body["purchased_by_customer_id"] == exp_buyer, text_cmd
        assert body["paid_by_customer_id"] == exp_payer, text_cmd
        assert body["requires_confirmation"] is True

    # Confirm ZERO transactions were auto-saved by /interpret alone
    assert len(client.get("/api/v1/transactions", headers=headers).json()) == 0

    # Balance queries
    for bal_cmd in ("Show Ramesh's balance.", "How much does Ramesh owe?"):
        bal_res = client.post("/api/v1/interpret", headers=headers, json={"text": bal_cmd}).json()
        assert bal_res["action"] == "balance"
        assert bal_res["customers"][0]["name"] == "Ramesh"

    # Shared alias ambiguity test: create a second customer sharing "anna"
    ramesh2 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Suresh Reddy", "aliases": ["anna"]},
    ).json()
    client.post(
        f"/api/v1/customers/{ramesh['id']}/aliases",
        headers=headers,
        json={"alias": "anna"},
    )
    amb_res = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "anna credit 150"},
    ).json()
    assert amb_res["action"] == "clarify"
    assert len(amb_res["candidates"]) == 2
    assert {c["customer_id"] for c in amb_res["candidates"]} == {ramesh["id"], ramesh2["id"]}

    # Invalid / out-of-range amount rejected cleanly with 422
    bad_amt = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Ramesh credit 999999999"},
    )
    assert bad_amt.status_code == 422
