"""Phase 2.1 Independent Audit: workflow, accounting, concurrency, permissions, NLU, and live DB."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import main
from app.core.database import dispose_engines, now_ist, session_scope
from app.services.entity_resolution_service import resolve_query
from app.services.ledger_service import SaveRequest, payload_hash, save_transaction
from app.services.migration_service import clear_migration_cache, ensure_database_ready


def _auth(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


def _bootstrap_store(
    tmp_path,
    monkeypatch,
    *,
    db_name: str,
    email: str = "audit@kirana.in",
    store_name: str = "Audit Kirana",
):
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
            "name": "Audit Owner",
            "email": email,
            "password": "StrongPassword123",
            "store_name": store_name,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return client, body["access_token"], body["user"]["active_store_id"], db_file


# ---------------------------------------------------------------------------
# 1. Exact Ramesh-Ravi-Priya workflow + SQLite evidence
# ---------------------------------------------------------------------------


def test_ramesh_ravi_priya_end_to_end_workflow_and_db_verification(tmp_path, monkeypatch):
    client, token, store_id, db_file = _bootstrap_store(
        tmp_path, monkeypatch, db_name="ramesh_ravi_priya.db"
    )
    headers = _auth(token, store_id)

    ramesh = client.post(
        "/api/v1/customers", headers=headers, json={"name": "Ramesh", "phone": "9876500001"}
    ).json()
    ravi = client.post(
        "/api/v1/customers", headers=headers, json={"name": "Ravi", "phone": "9876500002"}
    ).json()
    priya = client.post(
        "/api/v1/customers", headers=headers, json={"name": "Priya", "phone": "9876500003"}
    ).json()

    hh = client.post(
        "/api/v1/households",
        headers=headers,
        json={"primary_customer_id": ramesh["id"], "household_name": "Ramesh Family"},
    ).json()
    assert hh["primary_customer_id"] == ramesh["id"]

    add_ravi = client.post(
        f"/api/v1/households/{hh['id']}/members",
        headers=headers,
        json={
            "customer_id": ravi["id"],
            "relationship": "son",
            "role": "authorized_purchaser",
            "can_make_purchases": True,
            "can_make_payments": False,
        },
    )
    assert add_ravi.status_code == 201

    add_priya = client.post(
        f"/api/v1/households/{hh['id']}/members",
        headers=headers,
        json={
            "customer_id": priya["id"],
            "relationship": "daughter",
            "role": "authorized_payer",
            "can_make_purchases": False,
            "can_make_payments": True,
        },
    )
    assert add_priya.status_code == 201

    # Step 5: Ravi's Rs 350 purchase
    tx1 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "credit",
            "amount": "350.00",
            "household_id": hh["id"],
            "purchased_by_customer_id": ravi["id"],
            "description": "Ravi groceries",
        },
    ).json()
    assert tx1["balance"] == pytest.approx(350.0)
    assert tx1["purchased_by_customer_id"] == ravi["id"]
    assert tx1["customer_id"] == ramesh["id"]

    # Step 6: Ramesh's Rs 150 purchase
    tx2 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "credit",
            "amount": "150.00",
            "household_id": hh["id"],
            "purchased_by_customer_id": ramesh["id"],
            "description": "Ramesh tea & sugar",
        },
    ).json()
    assert tx2["balance"] == pytest.approx(500.0)
    assert tx2["purchased_by_customer_id"] == ramesh["id"]

    # Step 7: Priya's Rs 200 payment
    tx3 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "payment",
            "amount": "200.00",
            "household_id": hh["id"],
            "paid_by_customer_id": priya["id"],
            "description": "Priya UPI payment",
        },
    ).json()
    assert tx3["balance"] == pytest.approx(300.0)
    assert tx3["paid_by_customer_id"] == priya["id"]

    # Step 8 & 10: Verify outstanding = 300 on household & Ramesh; Ravi/Priya = 0.
    hh_detail = client.get(f"/api/v1/households/{hh['id']}", headers=headers).json()
    assert hh_detail["outstanding_paise"] == 30000
    assert hh_detail["advance_paise"] == 0

    hh_stmt = client.get(f"/api/v1/households/{hh['id']}/statement", headers=headers).json()
    ramesh_stmt = client.get(f"/api/v1/customers/{ramesh['id']}/statement", headers=headers).json()
    ravi_detail = client.get(f"/api/v1/customers/{ravi['id']}", headers=headers).json()
    assert hh_stmt["closing_balance_paise"] == 30000
    assert ramesh_stmt["closing_balance_paise"] == 30000
    assert [e["running_balance_paise"] for e in hh_stmt["entries"]] == [35000, 50000, 30000]
    assert [e["purchased_by_name"] for e in hh_stmt["entries"]] == ["Ravi", "Ramesh", None]
    assert [e["paid_by_name"] for e in hh_stmt["entries"]] == [None, None, "Priya"]
    assert ravi_detail["balance_paise"] == 0
    assert ravi_detail["household_primary_customer_id"] == ramesh["id"]
    assert len(ravi_detail["recent_transactions"]) == 1

    # Direct raw SQLite check
    with sqlite3.connect(str(db_file)) as raw:
        rows = raw.execute(
            "SELECT customer_id, household_id, purchased_by_customer_id, paid_by_customer_id, "
            "recorded_by_user_id, transaction_type, amount_paise FROM transactions ORDER BY id"
        ).fetchall()
        assert rows == [
            (ramesh["id"], hh["id"], ravi["id"], None, 1, "credit", 35000),
            (ramesh["id"], hh["id"], ramesh["id"], None, 1, "credit", 15000),
            (ramesh["id"], hh["id"], None, priya["id"], 1, "payment", 20000),
        ]
        le_net = raw.execute(
            "SELECT SUM(CASE WHEN direction='debit' THEN amount_paise "
            "WHEN direction='credit' THEN -amount_paise ELSE 0 END) FROM ledger_entries"
        ).fetchone()[0]
        assert le_net == 30000


# ---------------------------------------------------------------------------
# 2. Financial accounting audit (settlement, overpayment, advance->purchase,
#    reversals, reversal-of-reversal block, concurrency, date-range statements)
# ---------------------------------------------------------------------------


def test_financial_accounting_audit_comprehensive(tmp_path, monkeypatch):
    client, token, store_id, db_file = _bootstrap_store(
        tmp_path, monkeypatch, db_name="accounting_audit.db"
    )
    headers = _auth(token, store_id)
    cust = client.post("/api/v1/customers", headers=headers, json={"name": "Mohan"}).json()

    # 1) Credit 1000 -> two partial payments (400 + 600) -> settled (0)
    c1 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "credit", "customer_id": cust["id"], "amount": "1000.00"},
    ).json()
    p1 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer_id": cust["id"], "amount": "400.00"},
    ).json()
    assert p1["outstanding"] == pytest.approx(600.0)
    p2 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer_id": cust["id"], "amount": "600.00"},
    ).json()
    assert p2["outstanding"] == pytest.approx(0.0)
    assert p2["advance"] == pytest.approx(0.0)

    # 2) Overpayment of 250 -> Advance credit 250, outstanding strictly 0 (not negative)
    p3 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer_id": cust["id"], "amount": "250.00"},
    ).json()
    assert p3["outstanding"] == pytest.approx(0.0)
    assert p3["advance"] == pytest.approx(250.0)

    # 3) Purchase of 400 after advance -> consumes 250 advance and leaves 150 outstanding!
    c2 = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "credit", "customer_id": cust["id"], "amount": "400.00"},
    ).json()
    assert c2["outstanding"] == pytest.approx(150.0)
    assert c2["advance"] == pytest.approx(0.0)

    # 4) Reversal of purchase c2 (-400 => back to 250 advance), reversal of p3 (+250 => settled 0)
    rev_c2 = client.post(
        f"/api/v1/transactions/{c2['id']}/reverse",
        headers=headers,
        json={"reason": "Returned"},
    )
    assert rev_c2.status_code == 200
    assert rev_c2.json()["balance"] == pytest.approx(-250.0)

    rev_p3 = client.post(
        f"/api/v1/transactions/{p3['id']}/reverse",
        headers=headers,
        json={"reason": "Bounced"},
    )
    assert rev_p3.status_code == 200
    assert rev_p3.json()["balance"] == pytest.approx(0.0)

    # Reversal of a reversal is blocked (409), repeated reversal blocked (409)
    rev_of_rev = client.post(
        f"/api/v1/transactions/{rev_c2.json()['reversal_id']}/reverse",
        headers=headers,
        json={"reason": "Should fail"},
    )
    assert rev_of_rev.status_code == 409
    assert (
        client.post(
            f"/api/v1/transactions/{c2['id']}/reverse",
            headers=headers,
            json={"reason": "Again"},
        ).status_code
        == 409
    )

    # 5) Date-range statement with backdated historical opening balance
    yesterday = (now_ist() - timedelta(days=2)).isoformat()
    with session_scope() as db:
        db.execute(
            text("UPDATE transactions SET created_at = :ts WHERE id = :tid"),
            {"ts": yesterday, "tid": c1["id"]},
        )
    today_str = now_ist().date().isoformat()
    stmt = client.get(
        f"/api/v1/customers/{cust['id']}/statement",
        headers=headers,
        params={"start_date": today_str, "end_date": today_str},
    ).json()
    assert stmt["opening_balance_paise"] == 100000
    assert stmt["closing_balance_paise"] == 0
    assert stmt["entries"][0]["running_balance_paise"] == 60000

    # 6) Concurrent payments (8 parallel payments of Rs 25 each)
    def post_concurrent(idx: int) -> int:
        res = client.post(
            "/api/v1/transactions",
            headers=headers,
            json={
                "kind": "payment",
                "customer_id": cust["id"],
                "amount": "25.00",
                "idempotency_key": f"concurrent-pay-{idx:02d}",
            },
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(post_concurrent, range(8)))
    assert all(code == 200 for code in codes)

    final_cust = client.get(f"/api/v1/customers/{cust['id']}", headers=headers).json()
    assert final_cust["advance_paise"] == 20000
    assert final_cust["outstanding_paise"] == 0

    # Independent SQLite ledger_entries reconciliation
    with sqlite3.connect(str(db_file)) as raw:
        le_bal = raw.execute(
            "SELECT COALESCE(SUM(CASE WHEN direction='debit' THEN amount_paise "
            "WHEN direction='credit' THEN -amount_paise ELSE 0 END), 0) "
            "FROM ledger_entries WHERE customer_id = ?",
            (cust["id"],),
        ).fetchone()[0]
        assert le_bal == -20000

    # 7) Failed DB transaction rollback leaves 0 partial rows
    with pytest.raises(RuntimeError):
        with session_scope() as db:
            save_transaction(
                db,
                store_id=store_id,
                user_id=None,
                req=SaveRequest(kind="credit", amount=Decimal("999.00"), customer="Ghost", note=""),
                key="rollback-audit-key",
                payload_hash_value=payload_hash("credit", "Ghost", Decimal("999.00"), ""),
                now=now_ist(),
            )
            raise RuntimeError("boom")
    customers_now = client.get("/api/v1/customers", headers=headers).json()
    assert all(c["name"] != "Ghost" for c in customers_now)


# ---------------------------------------------------------------------------
# 3. Household permissions, inactive members/customers & entity resolution
# ---------------------------------------------------------------------------


def test_permissions_inactive_blocking_and_entity_resolution_audit(tmp_path, monkeypatch):
    client, token_a, store_a, _ = _bootstrap_store(
        tmp_path, monkeypatch, db_name="audit_ent.db", email="owner1@a.in", store_name="Store A"
    )
    reg_b = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner B",
            "email": "owner2@b.in",
            "password": "StrongPassword123",
            "store_name": "Store B",
        },
    ).json()
    headers_a = _auth(token_a, store_a)
    headers_b = _auth(reg_b["access_token"], reg_b["user"]["active_store_id"])

    ramesh = client.post(
        "/api/v1/customers",
        headers=headers_a,
        json={
            "name": "Ramesh Kumar",
            "phone": "9876543210",
            "aliases": ["Ramesh", "RK", "रमेश", "రమేష్"],
        },
    ).json()
    ramesh2 = client.post(
        "/api/v1/customers",
        headers=headers_a,
        json={"name": "Rameshwar", "aliases": ["Ram", "RK"]},
    ).json()
    ravi = client.post(
        "/api/v1/customers",
        headers=headers_a,
        json={"name": "Ravi", "aliases": ["रवि", "రవి"]},
    ).json()
    # Same alias in Store B must NEVER leak into Store A resolution
    client.post(
        "/api/v1/customers",
        headers=headers_b,
        json={"name": "StoreBPerson", "aliases": ["BOnlyAlias"]},
    )

    hh = client.post(
        "/api/v1/households",
        headers=headers_a,
        json={
            "primary_customer_id": ramesh["id"],
            "household_name": "Ramesh Ghar",
            "members": [{"customer_id": ravi["id"], "relationship": "son"}],
        },
    ).json()
    ravi_mem = next(m for m in hh["members"] if m["customer_id"] == ravi["id"])

    # Deactivate Ravi -> can no longer purchase or pay for household
    client.delete(f"/api/v1/households/{hh['id']}/members/{ravi_mem['id']}", headers=headers_a)
    assert (
        client.post(
            "/api/v1/transactions",
            headers=headers_a,
            json={
                "kind": "credit",
                "amount": "100.00",
                "household_id": hh["id"],
                "purchased_by_customer_id": ravi["id"],
            },
        ).status_code
        == 403
    )

    # Inactive standalone customer cannot receive new charges (422)
    client.patch(
        f"/api/v1/customers/{ramesh2['id']}", headers=headers_a, json={"status": "inactive"}
    )
    assert (
        client.post(
            "/api/v1/transactions",
            headers=headers_a,
            json={"kind": "credit", "customer_id": ramesh2["id"], "amount": "50.00"},
        ).status_code
        == 422
    )
    # Reactivate ramesh2 for shared alias ambiguity check
    client.patch(f"/api/v1/customers/{ramesh2['id']}", headers=headers_a, json={"status": "active"})

    # Entity resolution checks: phone, code, household name, shared alias, store-scoped alias
    with session_scope() as db:
        by_phone = resolve_query(db, store_a, "9876543210")
        assert len(by_phone) == 1 and by_phone[0].customer_id == ramesh["id"]
        by_code = resolve_query(db, store_a, ramesh["customer_code"])
        assert len(by_code) == 1 and by_code[0].customer_id == ramesh["id"]
        by_hh = resolve_query(db, store_a, "Ramesh Ghar")
        assert len(by_hh) == 1 and by_hh[0].customer_id == ramesh["id"]
        by_shared_alias = resolve_query(db, store_a, "RK")
        assert {c.customer_id for c in by_shared_alias} == {ramesh["id"], ramesh2["id"]}
        assert resolve_query(db, store_a, "BOnlyAlias") == []

    # Voice command with phone number, code, household name, Tenglish, Hinglish, shared alias
    phone_cmd = client.post(
        "/api/v1/interpret", headers=headers_a, json={"text": "9876543210 credit 500"}
    ).json()
    assert phone_cmd["action"] == "transaction"
    assert phone_cmd["customer_id"] == ramesh["id"]
    assert phone_cmd["amount"] == pytest.approx(500.0)

    tenglish_cmd = client.post(
        "/api/v1/interpret",
        headers=headers_a,
        json={"text": "Ramesh Ghar account lo 250 add cheyyandi"},
    ).json()
    assert tenglish_cmd["action"] == "transaction"
    assert tenglish_cmd["kind"] == "credit"
    assert tenglish_cmd["customer_id"] == ramesh["id"]
    assert tenglish_cmd["household_id"] == hh["id"]

    tenglish_pay = client.post(
        "/api/v1/interpret", headers=headers_a, json={"text": "Ramesh 200 kattindi"}
    ).json()
    assert tenglish_pay["action"] == "transaction"
    assert tenglish_pay["kind"] == "payment"

    ambig_cmd = client.post(
        "/api/v1/interpret", headers=headers_a, json={"text": "RK credit 100"}
    ).json()
    assert ambig_cmd["action"] == "clarify"
    assert len(ambig_cmd["candidates"]) == 2
    assert len(client.get("/api/v1/transactions", headers=headers_a).json()) == 0
