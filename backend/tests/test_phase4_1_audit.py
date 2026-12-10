"""Phase 4.1 independent audit regression tests: RBAC, concurrency, refunds & invariants."""

from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.database import dispose_engines, session_scope
from app.schemas.sales import SaleRefundRequest, SaleReverseRequest
from app.services import inventory_service, migration_service, sales_service
from app.services.migration_service import clear_migration_cache, ensure_database_ready


def _auth(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


def _bootstrap(tmp_path, monkeypatch, *, db_name: str):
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
            "name": "Owner",
            "email": "owner@p41.in",
            "password": "StrongPassword123",
            "store_name": "Audit Store",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return client, body["access_token"], int(body["user"]["active_store_id"]), db_file


def _seed_store_basics(client: TestClient, headers: dict[str, str]):
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}
    kg = units["kg"]
    pcs = units["pcs"]

    rice = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Basmati Rice",
            "primary_unit_id": kg["id"],
            "purchase_price": "80.00",
            "selling_price": "100.00",
            "opening_stock": "50.000",
        },
    ).json()
    bundle = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Festival Pack",
            "primary_unit_id": pcs["id"],
            "purchase_price": "800.00",
            "selling_price": "1000.00",
            "opening_stock": "10",
        },
    ).json()
    ramesh = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh Kumar", "phone": "9876543210", "account_type": "household"},
    ).json()
    ravi = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ravi Kumar", "phone": "9876543211"},
    ).json()
    priya = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Priya Kumari", "phone": "9876543212"},
    ).json()
    hh = client.post(
        "/api/v1/households",
        headers=headers,
        json={"primary_customer_id": ramesh["id"], "household_name": "Ramesh Family"},
    ).json()
    client.post(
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
    client.post(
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
    return {
        "rice": rice,
        "bundle": bundle,
        "ramesh": ramesh,
        "ravi": ravi,
        "priya": priya,
        "household": hh,
    }


def test_service_layer_rbac_cannot_be_bypassed_directly(tmp_path, monkeypatch):
    client, token, store_id, db_file = _bootstrap(tmp_path, monkeypatch, db_name="p41_rbac.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)

    sale = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "customer_id": seed["ramesh"]["id"],
            "items": [{"product_id": seed["rice"]["id"], "quantity": "2"}],
            "payments": [{"method": "upi", "amount": "150.00"}],
        },
    ).json()
    init_pay_id = sale["payments"][0]["id"]
    ref = client.post(
        f"/api/v1/sales/{sale['id']}/refund",
        headers=headers,
        json={"payment_id": init_pay_id, "amount": "50.00", "reason": "Test pending"},
    ).json()["refund"]

    db_url = f"sqlite:///{db_file.as_posix()}"
    now = migration_service.now_ist()
    with session_scope(db_url) as db:
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.reverse_sale(
                db,
                store_id=store_id,
                user_id=None,
                role="cashier",
                sale_id=sale["id"],
                payload=SaleReverseRequest(reason="Bypass"),
                now=now,
            )
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.refund_sale_payment(
                db,
                store_id=store_id,
                user_id=None,
                role="cashier",
                sale_id=sale["id"],
                payload=SaleRefundRequest(
                    payment_id=init_pay_id, amount=Decimal("20"), reason="No"
                ),
                now=now,
            )
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.confirm_sale_refund(
                db,
                store_id=store_id,
                user_id=None,
                role="cashier",
                sale_id=sale["id"],
                refund_id=ref["id"],
                now=now,
            )
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.fail_sale_refund(
                db,
                store_id=store_id,
                role="cashier",
                sale_id=sale["id"],
                refund_id=ref["id"],
                failure_reason="No",
                now=now,
            )
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.retry_sale_refund(
                db,
                store_id=store_id,
                role="cashier",
                sale_id=sale["id"],
                refund_id=ref["id"],
                now=now,
            )
        with pytest.raises(sales_service.PermissionDeniedError):
            sales_service.cancel_sale_refund(
                db,
                store_id=store_id,
                role="cashier",
                sale_id=sale["id"],
                refund_id=ref["id"],
                reason="No",
                now=now,
            )


def test_reissued_collection_refund_cancel_does_not_double_count_retained_advance(
    tmp_path, monkeypatch
):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p41_cap.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)

    # Rs.1000 sale = Rs.400 UPI + Rs.600 credit -> Rs.200 UPI collection
    sale = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "customer_id": seed["ramesh"]["id"],
            "items": [{"product_id": seed["bundle"]["id"], "quantity": "1"}],
            "payments": [{"method": "upi", "amount": "400.00"}],
        },
    ).json()
    coll = client.post(
        f"/api/v1/sales/{sale['id']}/payments",
        headers=headers,
        json={"method": "upi", "amount": "200.00"},
    ).json()
    coll_pay_id = coll["payment"]["id"]

    # Reverse Outcome B -> collection UPI refund R1 is pending
    rev = client.post(
        f"/api/v1/sales/{sale['id']}/reverse",
        headers=headers,
        json={"reason": "Reverse UPI collection test", "outcome": "refund"},
    ).json()
    r1 = next(r for r in rev["refunds"] if r["payment_id"] == coll_pay_id)

    # Cancel R1 -> retained advance = Rs.200 (20,000 paise)
    c1 = client.post(
        f"/api/v1/sales/{sale['id']}/refunds/{r1['id']}/cancel",
        headers=headers,
        json={"reason": "Cancel R1"},
    ).json()["sale"]
    assert c1["credit_retained_advance_paise"] == 20000

    # Re-issue a replacement UPI refund R2 -> moves back out of retained advance while pending
    r2_res = client.post(
        f"/api/v1/sales/{sale['id']}/refund",
        headers=headers,
        json={"payment_id": coll_pay_id, "amount": "200.00", "method": "upi", "reason": "Retry"},
    ).json()
    assert r2_res["sale"]["credit_retained_advance_paise"] == 0

    # Cancel R2 -> retained advance MUST stay 20,000 paise (never 40,000!)
    c2 = client.post(
        f"/api/v1/sales/{sale['id']}/refunds/{r2_res['refund']['id']}/cancel",
        headers=headers,
        json={"reason": "Cancel R2"},
    ).json()["sale"]
    assert c2["credit_retained_advance_paise"] == 20000
    assert (
        c2["credit_retained_advance_paise"] + c2["credit_refunded_paise"]
        <= c2["credit_collected_paise"]
    )


def test_concurrent_refund_confirmation_card_lifecycle_and_reconciliation(tmp_path, monkeypatch):
    client, token, store_id, db_file = _bootstrap(tmp_path, monkeypatch, db_name="p41_conc_ref.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)

    # Full cash, UPI, Card, and multiple partial collections + household reconciliation
    sale_hh = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "household_id": seed["household"]["id"],
            "purchased_by_customer_id": seed["ravi"]["id"],
            "items": [{"product_id": seed["bundle"]["id"], "quantity": "1"}],
            "payments": [{"method": "card", "amount": "400.00", "reference_no": "CARD-400"}],
        },
    ).json()
    card_pay_id = sale_hh["payments"][0]["id"]

    # Multiple partial collections with idempotency replay & 409 check
    c1 = client.post(
        f"/api/v1/sales/{sale_hh['id']}/payments",
        headers=headers,
        json={
            "method": "cash",
            "amount": "150.00",
            "paid_by_customer_id": seed["priya"]["id"],
            "idempotency_key": "part-coll-0001",
        },
    )
    assert c1.status_code == 201
    assert (
        client.post(
            f"/api/v1/sales/{sale_hh['id']}/payments",
            headers=headers,
            json={
                "method": "cash",
                "amount": "150.00",
                "paid_by_customer_id": seed["priya"]["id"],
                "idempotency_key": "part-coll-0001",
            },
        ).json()["replayed"]
        is True
    )
    assert (
        client.post(
            f"/api/v1/sales/{sale_hh['id']}/payments",
            headers=headers,
            json={
                "method": "cash",
                "amount": "200.00",
                "paid_by_customer_id": seed["priya"]["id"],
                "idempotency_key": "part-coll-0001",
            },
        ).status_code
        == 409
    )
    c2 = client.post(
        f"/api/v1/sales/{sale_hh['id']}/payments",
        headers=headers,
        json={
            "method": "card",
            "amount": "150.00",
            "paid_by_customer_id": seed["priya"]["id"],
            "idempotency_key": "part-coll-0002",
        },
    )
    assert c2.status_code == 201
    assert c2.json()["sale"]["outstanding_credit_paise"] == 30000

    # Verify list endpoint returns net_completed_payments & credit_refunded (no missing floats)
    listed = client.get("/api/v1/sales", headers=headers).json()["items"][0]
    assert listed["net_completed_payments"] == 700.0
    assert listed["credit_refunded"] == 0.0

    # Verify household ledger reconciles with sale outstanding credit
    hh_ledger = client.get(
        f"/api/v1/households/{seed['household']['id']}/ledger", headers=headers
    ).json()
    assert hh_ledger["balance_paise"] == 30000

    # Card pending refund -> fail -> cancelled releases capacity back to 400
    r_fail = client.post(
        f"/api/v1/sales/{sale_hh['id']}/refund",
        headers=headers,
        json={"payment_id": card_pay_id, "amount": "150.00", "reason": "Card fail test"},
    ).json()["refund"]
    assert r_fail["status"] == "pending"
    assert (
        client.post(
            f"/api/v1/sales/{sale_hh['id']}/refunds/{r_fail['id']}/fail",
            headers=headers,
            json={"failure_reason": "Gateway timeout"},
        ).json()["refund"]["status"]
        == "failed"
    )
    cancel_failed = client.post(
        f"/api/v1/sales/{sale_hh['id']}/refunds/{r_fail['id']}/cancel",
        headers=headers,
        json={"reason": "Release failed refund"},
    ).json()
    assert cancel_failed["refund"]["status"] == "cancelled"
    assert cancel_failed["sale"]["payments"][0]["available_refundable_paise"] == 40000

    # Card refund pending -> concurrent confirm by 2 threads: ONLY ONE succeeds!
    r_card = client.post(
        f"/api/v1/sales/{sale_hh['id']}/refund",
        headers=headers,
        json={"payment_id": card_pay_id, "amount": "150.00", "reason": "Concurrent test"},
    ).json()["refund"]

    db_url = f"sqlite:///{db_file.as_posix()}"
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def _confirm_worker():
        barrier.wait()
        try:
            with session_scope(db_url) as db:
                sales_service.confirm_sale_refund(
                    db,
                    store_id=store_id,
                    user_id=None,
                    role="owner",
                    sale_id=sale_hh["id"],
                    refund_id=r_card["id"],
                    now=migration_service.now_ist(),
                )
            with lock:
                outcomes.append("ok")
        except sales_service.RefundStateConflict:
            with lock:
                outcomes.append("conflict")

    t1 = threading.Thread(target=_confirm_worker)
    t2 = threading.Thread(target=_confirm_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert sorted(outcomes) == ["conflict", "ok"]

    detail = client.get(f"/api/v1/sales/{sale_hh['id']}", headers=headers).json()
    audit_pays = [p for p in detail["payments"] if p["payment_type"] == "refund_audit"]
    assert len(audit_pays) == 1
    assert audit_pays[0]["amount_paise"] == -15000

    # Inventory movement type & ledger reconciliation check
    movs = client.get("/api/v1/inventory/movements", headers=headers).json()
    assert any(m["movement_type"] == "sale_stock_out" for m in movs)
    with session_scope(db_url) as db:
        reconciled = inventory_service.reconcile_product_stock(
            db, store_id=store_id, product_id=seed["bundle"]["id"]
        )
        assert reconciled["reconciled"] is True
