"""Phase 4 backend tests: POS billing, concurrency, 5-field credit model,
reversals, refunds & migrations."""

from __future__ import annotations

import sqlite3
import threading
from decimal import Decimal

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from alembic import command
from app import main
from app.core.config import BACKEND_DIR
from app.core.database import dispose_engines, get_engine, session_scope
from app.services import ledger_service, migration_service
from app.services.migration_service import clear_migration_cache, ensure_database_ready


def _auth(token: str, store_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if store_id is not None:
        headers["X-Store-Id"] = str(store_id)
    return headers


def _bootstrap(
    tmp_path,
    monkeypatch,
    *,
    db_name: str = "phase4.db",
    email: str = "owner@p4.in",
    store_name: str = "Phase4 Store",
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
            "name": "Owner",
            "email": email,
            "password": "StrongPassword123",
            "store_name": store_name,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return client, body["access_token"], int(body["user"]["active_store_id"]), db_file


def _seed_store_basics(client: TestClient, headers: dict[str, str]):
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}
    kg = units["kg"]
    g = units["g"]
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
            "reorder_level": "5.000",
            "unit_conversions": [{"unit_id": g["id"], "multiplier": "0.001"}],
        },
    )
    assert rice.status_code == 201, rice.text

    biscuit = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Marie Biscuits",
            "primary_unit_id": pcs["id"],
            "purchase_price": "15.00",
            "selling_price": "20.00",
            "opening_stock": "40",
            "reorder_level": "5",
        },
    )
    assert biscuit.status_code == 201, biscuit.text

    bundle_item = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Festival Pack",
            "primary_unit_id": pcs["id"],
            "purchase_price": "800.00",
            "selling_price": "1000.00",
            "opening_stock": "10",
            "reorder_level": "2",
        },
    )
    assert bundle_item.status_code == 201, bundle_item.text

    inactive = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Old Candy",
            "primary_unit_id": pcs["id"],
            "purchase_price": "1.00",
            "selling_price": "2.00",
            "opening_stock": "10",
            "status": "inactive",
        },
    )
    assert inactive.status_code == 201, inactive.text

    zero_stock = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Empty Tea",
            "primary_unit_id": pcs["id"],
            "purchase_price": "50.00",
            "selling_price": "60.00",
            "opening_stock": "0",
        },
    )
    assert zero_stock.status_code == 201, zero_stock.text

    ramesh = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh Kumar", "phone": "9876543210", "account_type": "household"},
    )
    assert ramesh.status_code == 201, ramesh.text

    ravi = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ravi Kumar", "phone": "9876543211"},
    )
    assert ravi.status_code == 201, ravi.text

    priya = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Priya Kumari", "phone": "9876543212"},
    )
    assert priya.status_code == 201, priya.text

    guest_member = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Relative Guest", "phone": "9876543213"},
    )
    assert guest_member.status_code == 201, guest_member.text

    hh = client.post(
        "/api/v1/households",
        headers=headers,
        json={"primary_customer_id": ramesh.json()["id"], "household_name": "Ramesh Family"},
    )
    assert hh.status_code == 201, hh.text
    hh_id = hh.json()["id"]

    # Ravi can purchase only; Priya can pay only; Guest can neither purchase nor pay
    r1 = client.post(
        f"/api/v1/households/{hh_id}/members",
        headers=headers,
        json={
            "customer_id": ravi.json()["id"],
            "relationship": "son",
            "role": "authorized_purchaser",
            "can_make_purchases": True,
            "can_make_payments": False,
        },
    )
    assert r1.status_code == 201, r1.text

    r2 = client.post(
        f"/api/v1/households/{hh_id}/members",
        headers=headers,
        json={
            "customer_id": priya.json()["id"],
            "relationship": "daughter",
            "role": "authorized_payer",
            "can_make_purchases": False,
            "can_make_payments": True,
        },
    )
    assert r2.status_code == 201, r2.text

    r3 = client.post(
        f"/api/v1/households/{hh_id}/members",
        headers=headers,
        json={
            "customer_id": guest_member.json()["id"],
            "relationship": "visitor",
            "role": "family_member",
            "can_make_purchases": False,
            "can_make_payments": False,
        },
    )
    assert r3.status_code == 201, r3.text

    return {
        "units": units,
        "rice": rice.json(),
        "biscuit": biscuit.json(),
        "bundle": bundle_item.json(),
        "inactive": inactive.json(),
        "zero_stock": zero_stock.json(),
        "ramesh": ramesh.json(),
        "ravi": ravi.json(),
        "priya": priya.json(),
        "guest": guest_member.json(),
        "household": hh.json(),
    }


def test_checkout_methods_splits_attribution_units_and_history_snapshot(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_checkout.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    rice = seed["rice"]
    biscuit = seed["biscuit"]
    g = seed["units"]["g"]

    # 1. Walk-in Cash + UPI split, repeating the same product (500g + 2.5kg Rice = 3.0kg)
    res1 = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {"product_id": rice["id"], "quantity": "500", "unit_id": g["id"]},
                {"product_id": rice["id"], "quantity": "2.5"},
                {"product_id": biscuit["id"], "quantity": "5"},
            ],
            "discount": "10.00",
            "idempotency_key": "sale-split-0001",
            "notes": "Walk-in split sale",
            "payments": [
                {"method": "cash", "amount": "200.00", "reference_no": "CSH-1"},
                {"method": "upi", "amount": "190.00", "reference_no": "UPI-1"},
            ],
        },
    )
    assert res1.status_code == 201, res1.text
    s1 = res1.json()
    # 500g@100/kg = 50, 2.5kg@100 = 250, 5pcs@20 = 100 => subtotal 400 - 10 = 390
    assert s1["subtotal_paise"] == 40000
    assert s1["discount_paise"] == 1000
    assert s1["total_paise"] == 39000
    assert s1["initial_paid_paise"] == 39000
    assert s1["original_credit_paise"] == 0
    assert s1["outstanding_credit_paise"] == 0
    assert [p["payment_type"] for p in s1["payments"]] == ["initial", "initial"]

    # Confirm rice stock deducted 3.0kg total -> 47.0kg left
    rice_detail = client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()
    assert rice_detail["current_stock"] == 47.0

    # 2. Card-only sale
    card_res = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": biscuit["id"], "quantity": "2"}],
            "payments": [{"method": "card", "amount": "40.00", "reference_no": "CARD-1"}],
        },
    )
    assert card_res.status_code == 201, card_res.text
    assert card_res.json()["payments"][0]["method"] == "card"

    # 3. Full-credit household sale with Ravi as authorized purchaser
    hh_res = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "household_id": seed["household"]["id"],
            "purchased_by_customer_id": seed["ravi"]["id"],
            "items": [{"product_id": rice["id"], "quantity": "2"}],
            "idempotency_key": "sale-hh-0001",
            "payments": [],
        },
    )
    assert hh_res.status_code == 201, hh_res.text
    hh_sale = hh_res.json()
    assert hh_sale["customer_id"] == seed["ramesh"]["id"]
    assert hh_sale["purchased_by_customer_id"] == seed["ravi"]["id"]
    assert hh_sale["original_credit_paise"] == 20000
    assert hh_sale["outstanding_credit_paise"] == 20000
    assert hh_sale["credit_transaction_id"] is not None

    # Unauthorized guest purchaser on household rejected (403)
    bad_member = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "household_id": seed["household"]["id"],
            "purchased_by_customer_id": seed["guest"]["id"],
            "items": [{"product_id": biscuit["id"], "quantity": "1"}],
            "payments": [],
        },
    )
    assert bad_member.status_code == 403

    # Historical price preservation: edit rice price to ₹150 and confirm s1 snapshot stays ₹100
    upd = client.patch(
        f"/api/v1/products/{rice['id']}", headers=headers, json={"selling_price": "150.00"}
    )
    assert upd.status_code == 200
    fetched = client.get(f"/api/v1/sales/{s1['id']}", headers=headers).json()
    assert fetched["items"][0]["unit_selling_price_paise"] == 10
    assert fetched["items"][1]["unit_selling_price_paise"] == 10000

    # Receipt endpoint returns store & sale data
    receipt = client.get(f"/api/v1/sales/{s1['id']}/receipt", headers=headers)
    assert receipt.status_code == 200
    assert receipt.json()["store"]["name"] == "Phase4 Store"
    assert receipt.json()["sale"]["reference_id"] == s1["reference_id"]

    # Filters work in GET /sales
    list_res = client.get("/api/v1/sales?payment_method=credit", headers=headers).json()
    assert list_res["total"] == 1
    assert list_res["items"][0]["id"] == hh_sale["id"]


def test_stock_validation_aggregates_repeated_lines_and_blocks_inactive_or_zero(
    tmp_path, monkeypatch
):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_stock.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    biscuit = seed["biscuit"]

    # Out-of-stock product rejected
    res_zero = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": seed["zero_stock"]["id"], "quantity": "1"}],
            "payments": [{"method": "cash", "amount": "60.00"}],
        },
    )
    assert res_zero.status_code == 422

    # Inactive product rejected
    res_inact = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": seed["inactive"]["id"], "quantity": "1"}],
            "payments": [{"method": "cash", "amount": "2.00"}],
        },
    )
    assert res_inact.status_code == 422

    # Repeated lines for biscuits: 25 + 20 = 45 > 40 available -> rejected without touching stock
    res_agg = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {"product_id": seed["rice"]["id"], "quantity": "1"},
                {"product_id": biscuit["id"], "quantity": "25"},
                {"product_id": biscuit["id"], "quantity": "20"},
            ],
            "payments": [{"method": "cash", "amount": "1000.00"}],
        },
    )
    assert res_agg.status_code == 422
    assert (
        client.get(f"/api/v1/products/{seed['rice']['id']}", headers=headers).json()[
            "current_stock"
        ]
        == 50.0
    )


def test_exact_1000_rupee_reversal_outcome_a_and_b_numerical_reconciliation(tmp_path, monkeypatch):
    """Verify the Rs.1,000 scenario (UPI 400 + Credit 600 -> 200 collection -> Outcomes)."""
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_1000.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    bundle = seed["bundle"]
    ramesh = seed["ramesh"]

    # Helper to run baseline sale + Rs.200 Cash collection
    def _create_baseline(cust_id: int, suffix: str):
        sale_res = client.post(
            "/api/v1/sales",
            headers=headers,
            json={
                "customer_id": cust_id,
                "items": [{"product_id": bundle["id"], "quantity": "1"}],
                "idempotency_key": f"base-sale-{suffix}",
                "payments": [
                    {"method": "upi", "amount": "400.00", "reference_no": f"UPI-{suffix}"}
                ],
            },
        )
        assert sale_res.status_code == 201, sale_res.text
        sale = sale_res.json()
        assert sale["total_paise"] == 100000
        assert sale["initial_paid_paise"] == 40000
        assert sale["original_credit_paise"] == 60000
        assert sale["outstanding_credit_paise"] == 60000

        coll_res = client.post(
            f"/api/v1/sales/{sale['id']}/payments",
            headers=headers,
            json={
                "method": "cash",
                "amount": "200.00",
                "reference_no": f"COLL-{suffix}",
                "idempotency_key": f"coll-key-{suffix}",
            },
        )
        assert coll_res.status_code == 201, coll_res.text
        coll_sale = coll_res.json()["sale"]
        assert coll_sale["credit_collected_paise"] == 20000
        assert coll_sale["outstanding_credit_paise"] == 40000
        assert coll_sale["original_credit_paise"] == 60000
        return coll_sale

    # --- OUTCOME A: Retain Rs.200 collection as customer advance ---
    sale_a = _create_baseline(ramesh["id"], "outA0001")
    rev_a_res = client.post(
        f"/api/v1/sales/{sale_a['id']}/reverse",
        headers=headers,
        json={
            "reason": "Customer changed mind (retain advance)",
            "outcome": "advance",
            "idempotency_key": "rev-key-outA0001",
        },
    )
    assert rev_a_res.status_code == 200, rev_a_res.text
    rev_a = rev_a_res.json()
    assert rev_a["status"] == "reversed"
    assert rev_a["is_reversed"] is True
    assert rev_a["reversal_outcome"] == "advance"
    assert rev_a["original_credit_paise"] == 60000
    assert rev_a["credit_collected_paise"] == 20000
    assert rev_a["credit_reversed_paise"] == 60000
    assert rev_a["credit_retained_advance_paise"] == 20000
    assert rev_a["credit_refunded_paise"] == 0
    assert rev_a["outstanding_credit_paise"] == 0
    assert rev_a["sale_advance_paise"] == 20000

    # Pending UPI refund created ONLY as SaleRefund(pending); NO refund_audit yet!
    assert len(rev_a["refunds"]) == 1
    assert rev_a["refunds"][0]["method"] == "upi"
    assert rev_a["refunds"][0]["amount_paise"] == 40000
    assert rev_a["refunds"][0]["status"] == "pending"
    assert rev_a["refunds"][0]["audit_payment_id"] is None
    assert rev_a["payment_summary"]["completed_refunds_paise"] == 0
    assert rev_a["payment_summary"]["pending_refunds_paise"] == 40000
    assert rev_a["payment_summary"]["net_completed_payments_paise"] == 60000

    # Ledger entries Outcome A: TX-1 (+600), TX-2 (-200), TX-1_rev (-600) => -200 advance
    stmt_a = client.get(f"/api/v1/customers/{ramesh['id']}/statement", headers=headers).json()
    assert stmt_a["closing_balance_paise"] == -20000
    assert stmt_a["outstanding_paise"] == 0
    assert stmt_a["advance_paise"] == 20000
    tx_types_a = [e["transaction_type"] for e in stmt_a["entries"]]
    assert tx_types_a == ["credit", "payment", "credit_reversal"]

    # Confirm initial UPI refund -> refund_audit emitted (-40,000), ledger remains -20,000 advance
    r_a_id = rev_a["refunds"][0]["id"]
    conf_a = client.post(f"/api/v1/sales/{sale_a['id']}/refunds/{r_a_id}/confirm", headers=headers)
    assert conf_a.status_code == 200, conf_a.text
    after_conf_a = conf_a.json()["sale"]
    assert after_conf_a["payment_summary"]["completed_refunds_paise"] == 40000
    assert after_conf_a["payment_summary"]["pending_refunds_paise"] == 0
    assert after_conf_a["payment_summary"]["net_completed_payments_paise"] == 20000

    # --- OUTCOME B: Refund Rs.200 Cash collection + initial Rs.400 UPI (fresh customer) ---
    cust_b = client.post(
        "/api/v1/customers", headers=headers, json={"name": "Sita OutcomeB", "phone": "9000000099"}
    ).json()
    sale_b = _create_baseline(cust_b["id"], "outB0001")
    rev_b_res = client.post(
        f"/api/v1/sales/{sale_b['id']}/reverse",
        headers=headers,
        json={
            "reason": "Full reversal with cash collection refund",
            "outcome": "refund",
            "idempotency_key": "rev-key-outB0001",
        },
    )
    assert rev_b_res.status_code == 200, rev_b_res.text
    rev_b = rev_b_res.json()
    assert rev_b["original_credit_paise"] == 60000
    assert rev_b["credit_collected_paise"] == 20000
    assert rev_b["credit_reversed_paise"] == 60000
    assert rev_b["credit_retained_advance_paise"] == 0
    assert rev_b["credit_refunded_paise"] == 20000
    assert rev_b["outstanding_credit_paise"] == 0
    assert rev_b["sale_advance_paise"] == 0

    # Cash collection refunded immediately (`processed`); initial UPI still `pending`
    refunds_by_method = {r["method"]: r for r in rev_b["refunds"]}
    assert refunds_by_method["cash"]["status"] == "processed"
    assert refunds_by_method["cash"]["amount_paise"] == 20000
    assert refunds_by_method["cash"]["audit_payment_id"] is not None
    assert refunds_by_method["upi"]["status"] == "pending"
    assert refunds_by_method["upi"]["amount_paise"] == 40000
    assert refunds_by_method["upi"]["audit_payment_id"] is None
    assert rev_b["payment_summary"]["completed_refunds_paise"] == 20000
    assert rev_b["payment_summary"]["pending_refunds_paise"] == 40000
    assert rev_b["payment_summary"]["net_completed_payments_paise"] == 40000

    # Customer ledger settles to 0: credit_reversal (-600) + payment_reversal (+200)
    stmt_b = client.get(f"/api/v1/customers/{cust_b['id']}/statement", headers=headers).json()
    assert stmt_b["closing_balance_paise"] == 0
    assert stmt_b["outstanding_paise"] == 0
    assert stmt_b["advance_paise"] == 0
    assert [e["transaction_type"] for e in stmt_b["entries"]] == [
        "credit",
        "payment",
        "credit_reversal",
        "payment_reversal",
    ]

    # Confirm initial UPI refund -> net completed payments drops to 0
    conf_b = client.post(
        f"/api/v1/sales/{sale_b['id']}/refunds/{refunds_by_method['upi']['id']}/confirm",
        headers=headers,
    )
    assert conf_b.status_code == 200
    assert conf_b.json()["sale"]["payment_summary"]["net_completed_payments_paise"] == 0

    # Both bundles returned to stock (started 10 -> sold 2 -> reversed 2 -> back to 10)
    assert (
        client.get(f"/api/v1/products/{bundle['id']}", headers=headers).json()["current_stock"]
        == 10.0
    )


def test_refund_lifecycle_fail_retry_cancel_capacity_and_upi_collection_advance(
    tmp_path, monkeypatch
):
    """Cover pending/failed/cancelled refund capacity, duplicate confirm, & UPI cancel."""
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_refunds.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    bundle = seed["bundle"]
    cust = seed["ravi"]

    # Sale Rs.1000 = Rs.500 UPI initial + Rs.500 credit -> Rs.500 UPI collection
    sale = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "customer_id": cust["id"],
            "items": [{"product_id": bundle["id"], "quantity": "1"}],
            "payments": [{"method": "upi", "amount": "500.00", "reference_no": "UPI-INIT"}],
        },
    ).json()
    init_pay_id = sale["payments"][0]["id"]

    # Partial standalone refund on initial UPI payment: Rs.200 pending
    ref1 = client.post(
        f"/api/v1/sales/{sale['id']}/refund",
        headers=headers,
        json={
            "payment_id": init_pay_id,
            "amount": "200.00",
            "reason": "Price adjustment",
            "idempotency_key": "ref-idem-0001",
        },
    )
    assert ref1.status_code == 201, ref1.text
    r1_id = ref1.json()["refund"]["id"]
    assert ref1.json()["refund"]["status"] == "pending"
    assert ref1.json()["sale"]["payments"][0]["available_refundable_paise"] == 30000

    # Same idempotency key replays; conflicting payload -> 409
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/refund",
            headers=headers,
            json={
                "payment_id": init_pay_id,
                "amount": "200.00",
                "reason": "Price adjustment",
                "idempotency_key": "ref-idem-0001",
            },
        ).json()["replayed"]
        is True
    )
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/refund",
            headers=headers,
            json={
                "payment_id": init_pay_id,
                "amount": "250.00",
                "reason": "Price adjustment",
                "idempotency_key": "ref-idem-0001",
            },
        ).status_code
        == 409
    )

    # Exceeding available refundable (300 left) -> rejected (422)
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/refund",
            headers=headers,
            json={"payment_id": init_pay_id, "amount": "350.00", "reason": "Too much"},
        ).status_code
        == 422
    )

    # fail -> retry -> confirm lifecycle
    fail_res = client.post(
        f"/api/v1/sales/{sale['id']}/refunds/{r1_id}/fail",
        headers=headers,
        json={"failure_reason": "NPCI timeout"},
    )
    assert fail_res.status_code == 200
    assert fail_res.json()["refund"]["status"] == "failed"
    # Failed still reserves Rs.200 capacity so Rs.350 second refund cannot sneak in
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/refund",
            headers=headers,
            json={"payment_id": init_pay_id, "amount": "350.00", "reason": "Sneak"},
        ).status_code
        == 422
    )

    retry_res = client.post(f"/api/v1/sales/{sale['id']}/refunds/{r1_id}/retry", headers=headers)
    assert retry_res.status_code == 200
    assert retry_res.json()["refund"]["status"] == "pending"

    conf_res = client.post(f"/api/v1/sales/{sale['id']}/refunds/{r1_id}/confirm", headers=headers)
    assert conf_res.status_code == 200
    assert conf_res.json()["refund"]["status"] == "processed"
    # Duplicate confirm rejected (409)
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/refunds/{r1_id}/confirm", headers=headers
        ).status_code
        == 409
    )

    # Collect Rs.500 via UPI, then reverse with outcome='refund' (UPI refund stays pending!)
    coll = client.post(
        f"/api/v1/sales/{sale['id']}/payments",
        headers=headers,
        json={"method": "upi", "amount": "500.00", "idempotency_key": "coll-upi-0001"},
    )
    assert coll.status_code == 201
    # Over-collection rejected
    assert (
        client.post(
            f"/api/v1/sales/{sale['id']}/payments",
            headers=headers,
            json={"method": "cash", "amount": "1.00"},
        ).status_code
        == 422
    )

    rev = client.post(
        f"/api/v1/sales/{sale['id']}/reverse",
        headers=headers,
        json={"reason": "Cancel order", "outcome": "refund"},
    )
    assert rev.status_code == 200, rev.text
    rev_body = rev.json()
    # Both remaining initial Rs.300 UPI and collection Rs.500 UPI are pending; advance = Rs.500!
    assert rev_body["credit_refunded_paise"] == 0
    assert rev_body["sale_advance_paise"] == 50000
    cust_bal = client.get(f"/api/v1/customers/{cust['id']}/statement", headers=headers).json()
    assert cust_bal["closing_balance_paise"] == -50000

    # Cancel pending collection UPI refund -> releases capacity & records retained advance!
    coll_refund = next(r for r in rev_body["refunds"] if r["amount_paise"] == 50000)
    cancel_res = client.post(
        f"/api/v1/sales/{sale['id']}/refunds/{coll_refund['id']}/cancel",
        headers=headers,
        json={"reason": "Customer asked for cash instead"},
    )
    assert cancel_res.status_code == 200, cancel_res.text
    cancelled_sale = cancel_res.json()["sale"]
    assert cancelled_sale["credit_retained_advance_paise"] == 50000
    assert cancelled_sale["credit_refunded_paise"] == 0

    # Switch to Cash fallback refund for Rs.500 collection -> processed, settles ledger to 0!
    coll_pay_id = next(
        p["id"] for p in cancelled_sale["payments"] if p["payment_type"] == "collection"
    )
    cash_fallback = client.post(
        f"/api/v1/sales/{sale['id']}/refund",
        headers=headers,
        json={
            "payment_id": coll_pay_id,
            "amount": "500.00",
            "method": "cash",
            "reason": "Cash fallback after cancelled UPI",
        },
    )
    assert cash_fallback.status_code == 201, cash_fallback.text
    fb_sale = cash_fallback.json()["sale"]
    assert cash_fallback.json()["refund"]["status"] == "processed"
    assert fb_sale["credit_refunded_paise"] == 50000
    assert fb_sale["credit_retained_advance_paise"] == 0
    assert (
        client.get(f"/api/v1/customers/{cust['id']}/statement", headers=headers).json()[
            "closing_balance_paise"
        ]
        == 0
    )


def test_rbac_idempotency_return_conditions_and_rollback(tmp_path, monkeypatch):
    client, owner_tok, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_rbac.db")
    owner_hdr = _auth(owner_tok, store_id)
    seed = _seed_store_basics(client, owner_hdr)
    rice = seed["rice"]
    biscuit = seed["biscuit"]

    # Create cashier & manager via direct user registration + membership endpoint
    mgr_reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Manager",
            "email": "mgr@p4.in",
            "password": "StrongPassword123",
            "store_name": "TempM",
        },
    ).json()
    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Cashier",
            "email": "cashier@p4.in",
            "password": "StrongPassword123",
            "store_name": "TempC",
        },
    ).json()
    with session_scope() as db:
        from app.repositories import store_repo

        store_repo.add_membership(
            db,
            store_id=store_id,
            user_id=mgr_reg["user"]["id"],
            role="manager",
            created_at="2026-12-10T10:00:00+05:30",
        )
        store_repo.add_membership(
            db,
            store_id=store_id,
            user_id=cashier_reg["user"]["id"],
            role="cashier",
            created_at="2026-12-10T10:00:00+05:30",
        )
    mgr_hdr = _auth(mgr_reg["access_token"], store_id)
    cash_hdr = _auth(cashier_reg["access_token"], store_id)

    # Cashier blocked from bill discount, line discount, price override, reverse, refund
    assert (
        client.post(
            "/api/v1/sales",
            headers=cash_hdr,
            json={
                "items": [{"product_id": biscuit["id"], "quantity": "2"}],
                "discount": "5.00",
                "payments": [{"method": "cash", "amount": "35.00"}],
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/sales",
            headers=cash_hdr,
            json={
                "items": [{"product_id": biscuit["id"], "quantity": "2", "line_discount": "2.00"}],
                "payments": [{"method": "cash", "amount": "38.00"}],
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/sales",
            headers=cash_hdr,
            json={
                "items": [
                    {"product_id": biscuit["id"], "quantity": "2", "unit_selling_price": "18.00"}
                ],
                "payments": [{"method": "cash", "amount": "36.00"}],
            },
        ).status_code
        == 403
    )
    # Manager blocked from price override (owner only), allowed bill discount
    assert (
        client.post(
            "/api/v1/sales",
            headers=mgr_hdr,
            json={
                "items": [
                    {"product_id": biscuit["id"], "quantity": "2", "unit_selling_price": "18.00"}
                ],
                "payments": [{"method": "cash", "amount": "36.00"}],
            },
        ).status_code
        == 403
    )
    mgr_sale = client.post(
        "/api/v1/sales",
        headers=mgr_hdr,
        json={
            "items": [{"product_id": rice["id"], "quantity": "2"}],
            "discount": "10.00",
            "idempotency_key": "mgr-sale-0001",
            "payments": [{"method": "cash", "amount": "190.00"}],
        },
    )
    assert mgr_sale.status_code == 201

    # Owner price override below purchase_price rejected (422); above purchase_price allowed (201)
    assert (
        client.post(
            "/api/v1/sales",
            headers=owner_hdr,
            json={
                "items": [
                    {"product_id": biscuit["id"], "quantity": "1", "unit_selling_price": "10.00"}
                ],
                "payments": [{"method": "cash", "amount": "10.00"}],
            },
        ).status_code
        == 422
    )
    # >20% combined discount rejected (422)
    assert (
        client.post(
            "/api/v1/sales",
            headers=owner_hdr,
            json={
                "items": [{"product_id": rice["id"], "quantity": "1"}],
                "discount": "25.00",
                "payments": [{"method": "cash", "amount": "75.00"}],
            },
        ).status_code
        == 422
    )

    # Idempotency replay & conflict on checkout
    replay = client.post(
        "/api/v1/sales",
        headers=mgr_hdr,
        json={
            "items": [{"product_id": rice["id"], "quantity": "2"}],
            "discount": "10.00",
            "idempotency_key": "mgr-sale-0001",
            "payments": [{"method": "cash", "amount": "190.00"}],
        },
    )
    assert replay.status_code == 201 and replay.json()["replayed"] is True
    assert (
        client.post(
            "/api/v1/sales",
            headers=mgr_hdr,
            json={
                "items": [{"product_id": rice["id"], "quantity": "3"}],
                "discount": "10.00",
                "idempotency_key": "mgr-sale-0001",
                "payments": [{"method": "cash", "amount": "290.00"}],
            },
        ).status_code
        == 409
    )

    # Cashier blocked from reverse & refund
    s_id = mgr_sale.json()["id"]
    assert (
        client.post(
            f"/api/v1/sales/{s_id}/reverse", headers=cash_hdr, json={"reason": "No"}
        ).status_code
        == 403
    )

    # Damaged/expired/sample return condition paired movements
    multi_sale = client.post(
        "/api/v1/sales",
        headers=owner_hdr,
        json={
            "items": [
                {"product_id": rice["id"], "quantity": "3"},  # 48 -> 45 left
                {"product_id": biscuit["id"], "quantity": "4"},  # 40 -> 36 left
                {"product_id": seed["bundle"]["id"], "quantity": "1"},  # 10 -> 9 left
            ],
            "payments": [{"method": "cash", "amount": "1380.00"}],
        },
    ).json()
    item_by_pid = {it["product_id"]: it["id"] for it in multi_sale["items"]}

    # Missing reason for damaged rejected (422)
    assert (
        client.post(
            f"/api/v1/sales/{multi_sale['id']}/reverse",
            headers=owner_hdr,
            json={
                "reason": "Defective return",
                "return_conditions": [
                    {"sale_item_id": item_by_pid[rice["id"]], "condition": "damaged"}
                ],
            },
        ).status_code
        == 422
    )

    rev_cond = client.post(
        f"/api/v1/sales/{multi_sale['id']}/reverse",
        headers=owner_hdr,
        json={
            "reason": "Mixed return inspection",
            "return_conditions": [
                {
                    "sale_item_id": item_by_pid[rice["id"]],
                    "condition": "damaged",
                    "reason": "Sack torn",
                },
                {
                    "sale_item_id": item_by_pid[biscuit["id"]],
                    "condition": "expired",
                    "reason": "Best before passed",
                },
                {
                    "sale_item_id": item_by_pid[seed["bundle"]["id"]],
                    "condition": "sample",
                    "reason": "Counter sample",
                },
            ],
        },
    )
    assert rev_cond.status_code == 200, rev_cond.text
    # All non-resalable items stay at post-sale sellable stock (never inflated back!)
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=owner_hdr).json()["current_stock"]
        == 45.0
    )
    assert (
        client.get(f"/api/v1/products/{biscuit['id']}", headers=owner_hdr).json()["current_stock"]
        == 36.0
    )
    assert (
        client.get(f"/api/v1/products/{seed['bundle']['id']}", headers=owner_hdr).json()[
            "current_stock"
        ]
        == 9.0
    )

    # Duplicate reversal rejected (409)
    assert (
        client.post(
            f"/api/v1/sales/{multi_sale['id']}/reverse",
            headers=owner_hdr,
            json={"reason": "Twice"},
        ).status_code
        == 409
    )

    # Full rollback on mid-sale ledger failure: zero sale/payment/movement leaked, stock stays 45
    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated ledger crash")

    before_sales_count = client.get("/api/v1/sales", headers=owner_hdr).json()["total"]
    with monkeypatch.context() as scoped_mp:
        scoped_mp.setattr(ledger_service, "save_transaction", _boom)
        with pytest.raises(RuntimeError, match="Simulated ledger crash"):
            client.post(
                "/api/v1/sales",
                headers=owner_hdr,
                json={
                    "customer_id": seed["ramesh"]["id"],
                    "items": [{"product_id": rice["id"], "quantity": "5"}],
                    "payments": [{"method": "cash", "amount": "100.00"}],
                },
            )
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=owner_hdr).json()["current_stock"]
        == 45.0
    )
    assert client.get("/api/v1/sales", headers=owner_hdr).json()["total"] == before_sales_count


def test_cross_store_isolation_and_concurrent_sqlite_begin_immediate(tmp_path, monkeypatch):
    client, token_a, store_a, db_file = _bootstrap(
        tmp_path, monkeypatch, db_name="p4_conc.db", email="a@p4.in", store_name="Store A"
    )
    reg_b = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner B",
            "email": "b@p4.in",
            "password": "StrongPassword123",
            "store_name": "Store B",
        },
    ).json()
    hdr_a = _auth(token_a, store_a)
    hdr_b = _auth(reg_b["access_token"], reg_b["user"]["active_store_id"])

    units_a = {u["code"]: u for u in client.get("/api/v1/units", headers=hdr_a).json()}
    limited = client.post(
        "/api/v1/products",
        headers=hdr_a,
        json={
            "name": "Limited Oil",
            "primary_unit_id": units_a["L"]["id"],
            "purchase_price": "120.00",
            "selling_price": "150.00",
            "opening_stock": "5",
        },
    ).json()
    cust_a = client.post("/api/v1/customers", headers=hdr_a, json={"name": "Asha"}).json()

    # Cross-store isolation: Store B cannot use Store A product or view/mutate Store A sale
    assert (
        client.post(
            "/api/v1/sales",
            headers=hdr_b,
            json={
                "items": [{"product_id": limited["id"], "quantity": "1"}],
                "payments": [{"method": "cash", "amount": "150.00"}],
            },
        ).status_code
        == 404
    )
    sale_a = client.post(
        "/api/v1/sales",
        headers=hdr_a,
        json={
            "customer_id": cust_a["id"],
            "items": [{"product_id": limited["id"], "quantity": "1"}],
            "payments": [],
        },
    ).json()
    assert client.get(f"/api/v1/sales/{sale_a['id']}", headers=hdr_b).status_code == 404
    assert (
        client.post(
            f"/api/v1/sales/{sale_a['id']}/payments",
            headers=hdr_b,
            json={"method": "cash", "amount": "50.00"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/sales/{sale_a['id']}/reverse",
            headers=hdr_b,
            json={"reason": "Cross store"},
        ).status_code
        == 404
    )

    # Concurrent SQLite checkouts vs 4 remaining units (2 workers x 3 units -> max 1 succeeds!)
    barrier = threading.Barrier(2)
    statuses: list[int] = []
    lock = threading.Lock()
    db_url = f"sqlite:///{db_file.as_posix()}"

    def _worker(idx: int):
        from app.schemas.sales import SaleCreate, SaleItemIn, SalePaymentIn
        from app.services import sales_service

        barrier.wait()
        try:
            with session_scope(db_url) as db:
                sales_service.create_sale(
                    db,
                    store_id=store_a,
                    user_id=None,
                    role="owner",
                    payload=SaleCreate(
                        items=[SaleItemIn(product_id=limited["id"], quantity=Decimal("3"))],
                        payments=[SalePaymentIn(method="cash", amount=Decimal("450.00"))],
                        idempotency_key=f"conc-key-{idx}-0001",
                    ),
                    now=migration_service.now_ist(),
                )
            with lock:
                statuses.append(201)
        except Exception:
            with lock:
                statuses.append(422)

    t1 = threading.Thread(target=_worker, args=(1,))
    t2 = threading.Thread(target=_worker, args=(2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(statuses) == [201, 422]
    assert (
        client.get(f"/api/v1/products/{limited['id']}", headers=hdr_a).json()["current_stock"]
        == 1.0
    )


def test_sqlite_begin_immediate_executes_after_auth_and_before_stock_recheck(tmp_path, monkeypatch):
    """Verify BEGIN IMMEDIATE runs after auth dependency queries and before sale stock reads."""
    from sqlalchemy import event

    client, token, store_id, db_file = _bootstrap(tmp_path, monkeypatch, db_name="p4_timing.db")
    hdr = _auth(token, store_id)
    seed = _seed_store_basics(client, hdr)

    engine = get_engine(f"sqlite:///{db_file.as_posix()}")
    statements: list[str] = []

    def _capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.strip())

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        res = client.post(
            "/api/v1/sales",
            headers=hdr,
            json={
                "items": [{"product_id": seed["rice"]["id"], "quantity": "1"}],
                "payments": [{"method": "cash", "amount": "100.00"}],
            },
        )
        assert res.status_code == 201, res.text
    finally:
        event.remove(engine, "before_cursor_execute", _capture)

    imm_idx = next(i for i, s in enumerate(statements) if s.upper() == "BEGIN IMMEDIATE")
    prod_select_idx = next(
        i
        for i, s in enumerate(statements)
        if "FROM products" in s and s.upper().startswith("SELECT")
    )
    assert imm_idx < prod_select_idx


def test_alembic_upgrade_from_0004_preserves_data_and_downgrade_works(tmp_path, monkeypatch):
    """Upgrade Phase 3 DB from 0004 -> 0005 preserving data, then test downgrade -> upgrade."""
    db_file = tmp_path / "p4_mig.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    dispose_engines()
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_migration_cache()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # 1. Start at 0004 and seed Phase 1-3 rows
    command.upgrade(cfg, "0004_phase3_catalogue_inventory")
    engine = get_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO stores "
                "(name, owner_name, phone, address, gstin, upi_vpa, is_active, created_at) "
                "VALUES ('Legacy Store', 'Mohan', '', '', '', '', 1, "
                "'2026-01-01T00:00:00+05:30')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO units (store_id, name, code, unit_family, canonical_num, "
                "canonical_den, is_fractional_allowed, status, created_at) "
                "VALUES (1, 'Piece', 'pcs', 'count', 1, 1, 0, 'active', "
                "'2026-01-01T00:00:00+05:30')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO customers (store_id, customer_code, name, phone, "
                "account_type, status, created_at, updated_at) "
                "VALUES (1, 'CUST-0001', 'Ramesh', '9999999999', 'individual', 'active', "
                "'2026-01-01T00:00:00+05:30', '2026-01-01T00:00:00+05:30')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO products (store_id, product_code, name, primary_unit_id, "
                "purchase_price_paise, selling_price_paise, current_stock_milli, "
                "reorder_level_milli, status, created_at, updated_at) "
                "VALUES (1, 'PROD-0001', 'Soap', 1, 2000, 2500, 12000, 2000, 'active', "
                "'2026-01-01T00:00:00+05:30', '2026-01-01T00:00:00+05:30')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transactions (store_id, customer_id, kind, transaction_type, "
                "amount_paise, note, reference_id, is_reversed, created_at) "
                "VALUES (1, 1, 'credit', 'credit', 25000, 'Legacy udhaar', "
                "'TX-000001', 0, '2026-01-01T00:00:00+05:30')"
            )
        )

    # 2. Upgrade 0004 -> 0005
    command.upgrade(cfg, "0005_phase4_pos_billing")
    con = sqlite3.connect(str(db_file))
    try:
        tables = {
            r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"sales", "sale_items", "payments", "sale_refunds"} <= tables
        mov_cols = {r[1] for r in con.execute("PRAGMA table_info(stock_movements)").fetchall()}
        assert "return_condition" in mov_cols
        sale_cols = {r[1] for r in con.execute("PRAGMA table_info(sales)").fetchall()}
        assert {
            "original_credit_paise",
            "credit_collected_paise",
            "credit_reversed_paise",
            "credit_retained_advance_paise",
            "credit_refunded_paise",
        } <= sale_cols
        assert "credit_paise" not in sale_cols

        # Existing data preserved intact
        assert con.execute("SELECT name, phone FROM customers WHERE id=1").fetchone() == (
            "Ramesh",
            "9999999999",
        )
        assert con.execute(
            "SELECT name, current_stock_milli FROM products WHERE id=1"
        ).fetchone() == (
            "Soap",
            12000,
        )
        assert con.execute("SELECT amount_paise FROM transactions WHERE id=1").fetchone() == (
            25000,
        )
    finally:
        con.close()

    # 3. Downgrade cleanly back to 0004 and re-upgrade to 0005
    dispose_engines()
    command.downgrade(cfg, "0004_phase3_catalogue_inventory")
    con2 = sqlite3.connect(str(db_file))
    try:
        tables_after_down = {
            r[0]
            for r in con2.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for dropped in ("sales", "sale_items", "payments", "sale_refunds"):
            assert dropped not in tables_after_down
        assert con2.execute("SELECT name FROM products WHERE id=1").fetchone() == ("Soap",)
    finally:
        con2.close()

    command.upgrade(cfg, "0005_phase4_pos_billing")
    dispose_engines()


def test_voice_sale_draft_multilingual_clarifications_and_no_auto_save(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p4_voice_bill.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    rice = seed["rice"]
    biscuit = seed["biscuit"]

    client.post(
        f"/api/v1/products/{rice['id']}/aliases",
        headers=headers,
        json={"alias": "चावल", "locale": "hi-IN"},
    )
    client.post(
        f"/api/v1/products/{rice['id']}/aliases",
        headers=headers,
        json={"alias": "బియ్యం", "locale": "te-IN"},
    )

    # 1. Multi-item + split payments + household purchaser
    d1 = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={
            "text": (
                "Ravi Kumar bought 2 kg Basmati Rice and 5 Marie Biscuits "
                "for Ramesh Kumar cash 200 upi 50"
            )
        },
    )
    assert d1.status_code == 200, d1.text
    b1 = d1.json()
    assert b1["action"] == "sale_draft"
    assert b1["requires_confirmation"] is True
    assert len(b1["items"]) == 2
    assert b1["estimated_total"] == 300.0
    assert b1["estimated_credit"] == 50.0
    assert b1["customer_id"] == seed["ramesh"]["id"]
    assert b1["household_id"] == seed["household"]["id"]
    assert b1["purchased_by_customer_id"] == seed["ravi"]["id"]
    assert b1["payments"] == [
        {"method": "cash", "amount": 200.0, "reference_no": None},
        {"method": "upi", "amount": 50.0, "reference_no": None},
    ]

    # 2. Ensure ZERO sales were saved automatically before user confirmation!
    assert client.get("/api/v1/sales", headers=headers).json()["total"] == 0
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()["current_stock"]
        == 50.0
    )

    # 3. Hindi & Telugu billing drafts
    hi_d = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Ramesh Kumar के लिए 2 किलो चावल बिल बनाओ नकद 200"},
    ).json()
    assert hi_d["action"] == "sale_draft"
    assert hi_d["items"][0]["product_id"] == rice["id"]
    assert hi_d["items"][0]["quantity"] == 2.0

    te_d = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Ramesh Kumar కోసం 2 కిలోల బియ్యం బిల్లు చేయండి నగదు 200"},
    ).json()
    assert te_d["action"] == "sale_draft"
    assert te_d["items"][0]["product_id"] == rice["id"]

    # 4. Ambiguous product alias & insufficient stock & invalid 'credit' method -> Clarify
    client.post(
        f"/api/v1/products/{rice['id']}/aliases",
        headers=headers,
        json={"alias": "Rice", "locale": "en-IN"},
    )
    client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Sona Rice",
            "primary_unit_id": seed["units"]["kg"]["id"],
            "aliases": ["Rice"],
        },
    )
    amb_d = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Bill 2 kg Rice paid cash"},
    ).json()
    assert amb_d["action"] == "clarify"
    assert len(amb_d["candidates"]) == 2

    low_d = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Bill 500 Marie Biscuits cash"},
    ).json()
    assert low_d["action"] == "clarify"

    cred_d = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Bill 2 Marie Biscuits credit"},
    ).json()
    assert cred_d["action"] == "clarify"

    # 5. Customer ledger & inventory regressions stay intact
    assert (
        client.post(
            "/api/v1/interpret",
            headers=headers,
            json={"text": "Ramesh Kumar credit 500"},
        ).json()["action"]
        == "transaction"
    )
    assert (
        client.post(
            "/api/v1/interpret",
            headers=headers,
            json={"text": "Add 5 Marie Biscuits to stock"},
        ).json()["action"]
        == "inventory_draft"
    )
    assert biscuit["id"] > 0


def test_alternate_unit_sub_paise_line_total_and_override_cost_floor(
    tmp_path, monkeypatch
) -> None:
    """Task C: Alternate-unit catalog pricing rounds once at the line boundary from base ratio."""
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="alt_unit_subpaise.db")
    headers = _auth(token, store_id)
    seed = _seed_store_basics(client, headers)
    g_id = seed["units"]["g"]["id"]
    kg_id = seed["units"]["kg"]["id"]

    # Product priced at Rs 15.00/kg (1500 paise/kg -> exact rate = 1.5 paise/g,
    # purchase cost = Rs 10.00/kg -> 1 paisa/g).
    salt = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Table Salt",
            "primary_unit_id": kg_id,
            "purchase_price": "10.00",
            "selling_price": "15.00",
            "opening_stock": "20",
            "reorder_level": "2",
            "unit_conversions": [{"unit_id": g_id, "multiplier": "0.001"}],
        },
    )
    assert salt.status_code == 201, salt.text
    salt_id = salt.json()["id"]

    # 1. 100 g @ Rs 15/kg = 150 paise (exact Rs 1.50, not 200 paise from 2 paise/g rounding)
    r_100g = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": salt_id, "quantity": "100", "unit_id": g_id}],
            "payments": [{"method": "cash", "amount": "1.50"}],
        },
    )
    assert r_100g.status_code == 201, r_100g.text
    s_100g = r_100g.json()
    assert s_100g["total_paise"] == 150
    assert s_100g["items"][0]["line_total_paise"] == 150
    # Informational rounded per-sold-unit snapshot preserves integer column contract
    assert s_100g["items"][0]["unit_selling_price_paise"] == 2

    # 2. 1000 g @ Rs 15/kg = 1500 paise (exact Rs 15.00, not Rs 20.00)
    r_1000g = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": salt_id, "quantity": "1000", "unit_id": g_id}],
            "payments": [{"method": "cash", "amount": "15.00"}],
        },
    )
    assert r_1000g.status_code == 201, r_1000g.text
    assert r_1000g.json()["total_paise"] == 1500

    # 3. 33 g @ Rs 15/kg = 49.5 paise -> single ROUND_HALF_UP = 50 paise (Rs 0.50)
    r_33g = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [{"product_id": salt_id, "quantity": "33", "unit_id": g_id}],
            "payments": [{"method": "cash", "amount": "0.50"}],
        },
    )
    assert r_33g.status_code == 201, r_33g.text
    assert r_33g.json()["total_paise"] == 50

    # 4. Repeated alternate-unit lines (200 g + 300 g) sum cleanly (300 + 450 = 750 paise)
    r_rep = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {"product_id": salt_id, "quantity": "200", "unit_id": g_id},
                {"product_id": salt_id, "quantity": "300", "unit_id": g_id},
            ],
            "payments": [{"method": "cash", "amount": "7.50"}],
        },
    )
    assert r_rep.status_code == 201, r_rep.text
    assert r_rep.json()["total_paise"] == 750

    # 5. Owner override on alternate unit checks purchase cost on matching base quantity
    r_ovr_ok = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {
                    "product_id": salt_id,
                    "quantity": "100",
                    "unit_id": g_id,
                    "unit_selling_price": "0.02",
                }
            ],
            "payments": [{"method": "cash", "amount": "2.00"}],
        },
    )
    assert r_ovr_ok.status_code == 201, r_ovr_ok.text
    assert r_ovr_ok.json()["total_paise"] == 200

    r_ovr_low = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {
                    "product_id": salt_id,
                    "quantity": "100",
                    "unit_id": g_id,
                    "unit_selling_price": "0.01",
                }
            ],
            "payments": [{"method": "cash", "amount": "1.00"}],
        },
    )
    # 100 g @ 0.01/g = 100 paise == 100 g purchase cost (0.01/g of Rs 10/kg) -> allowed!
    assert r_ovr_low.status_code == 201, r_ovr_low.text
    assert r_ovr_low.json()["total_paise"] == 100

    # Purchase cost Rs 20/kg (2 paise/g); override 0.01/g fails floor check -> 400
    spice = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Spice Mix",
            "primary_unit_id": kg_id,
            "purchase_price": "20.00",
            "selling_price": "25.00",
            "opening_stock": "10",
            "reorder_level": "1",
            "unit_conversions": [{"unit_id": g_id, "multiplier": "0.001"}],
        },
    )
    assert spice.status_code == 201, spice.text
    r_ovr_reject = client.post(
        "/api/v1/sales",
        headers=headers,
        json={
            "items": [
                {
                    "product_id": spice.json()["id"],
                    "quantity": "100",
                    "unit_id": g_id,
                    "unit_selling_price": "0.01",
                }
            ],
            "payments": [{"method": "cash", "amount": "1.00"}],
        },
    )
    assert r_ovr_reject.status_code == 422
    assert "below purchase price" in r_ovr_reject.json()["detail"].lower()

    # Check stock reconciliation: 20 kg - (0.1 + 1.0 + 0.033 + 0.5 + 0.1 + 0.1) = 18.167 kg
    salt_after = client.get(f"/api/v1/products/{salt_id}", headers=headers).json()
    assert salt_after["current_stock"] == 18.167
