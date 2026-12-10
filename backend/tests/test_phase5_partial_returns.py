"""Phase 5 backend tests: partial returns, mixed conditions, cumulative discount
proration, advance allocations & reversals, all 6 Phase 5.3 numerical scenarios,
RBAC, store isolation, idempotency, concurrency, voice return draft & migrations."""

from __future__ import annotations

import threading
from decimal import Decimal

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app import main
from app.core.config import BACKEND_DIR
from app.core.database import dispose_engines, session_scope
from app.repositories import customer_repo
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
    db_name: str = "phase5.db",
    email: str = "owner@p5.in",
    store_name: str = "Phase5 Store",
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


def _seed_store(client: TestClient, headers: dict[str, str]):
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}
    pcs = units["pcs"]
    kg = units["kg"]

    item100 = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Aashirvaad Atta",
            "primary_unit_id": pcs["id"],
            "purchase_price": "80.00",
            "selling_price": "100.00",
            "opening_stock": "100.000",
            "reorder_level": "5.000",
        },
    ).json()

    sugar = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Refined Sugar",
            "primary_unit_id": kg["id"],
            "purchase_price": "40.00",
            "selling_price": "50.00",
            "opening_stock": "50.000",
            "reorder_level": "5.000",
        },
    ).json()

    ramesh = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Ramesh", "phone": "9876500001"},
    ).json()

    return {"pcs": pcs, "kg": kg, "item100": item100, "sugar": sugar, "ramesh": ramesh}


def _create_sale(
    client: TestClient,
    headers: dict[str, str],
    *,
    customer_id: int | None,
    items: list[dict],
    payments: list[dict] | None = None,
    discount: str = "0.00",
    advance_allocations: list[dict] | None = None,
    idem_key: str,
):
    payload: dict = {
        "customer_id": customer_id,
        "discount": discount,
        "items": items,
        "payments": payments or [],
    }
    if advance_allocations:
        payload["advance_allocations"] = advance_allocations
    res = client.post(
        "/api/v1/sales",
        headers={**headers, "Idempotency-Key": idem_key},
        json=payload,
    )
    assert res.status_code == 201, res.text
    return res.json()


def _setup_sale1_advance_and_sale2(
    client: TestClient,
    headers: dict[str, str],
    seeded: dict,
    *,
    prefix: str = "sc",
):
    """Create Sale #1 with Rs 200 retained advance (Rs 200 cash paid on 2x100 sale,
    then full partial return with outcome=advance) and Sale #2 (Rs 500 on credit)
    with Rs 200 advance applied at checkout."""
    cust_id = seeded["ramesh"]["id"]
    p_id = seeded["item100"]["id"]
    u_id = seeded["pcs"]["id"]

    sale1 = _create_sale(
        client,
        headers,
        customer_id=cust_id,
        items=[{"product_id": p_id, "unit_id": u_id, "quantity": "2.000"}],
        payments=[{"method": "cash", "amount": "200.00"}],
        idem_key=f"{prefix}-s1",
    )
    s1_item_id = sale1["items"][0]["id"]
    ret1 = client.post(
        f"/api/v1/sales/{sale1['id']}/returns",
        headers={**headers, "Idempotency-Key": f"{prefix}-s1-ret"},
        json={
            "outcome": "advance",
            "reason": "Keep as advance",
            "items": [
                {"sale_item_id": s1_item_id, "quantity": "2.000", "return_condition": "resalable"}
            ],
        },
    )
    assert ret1.status_code == 201, ret1.text

    sale2 = _create_sale(
        client,
        headers,
        customer_id=cust_id,
        items=[{"product_id": p_id, "unit_id": u_id, "quantity": "5.000"}],
        payments=[],
        advance_allocations=[{"source_sale_id": sale1["id"], "amount": "200.00"}],
        idem_key=f"{prefix}-s2",
    )
    assert sale2["advance_applied_paise"] == 20000
    assert sale2["outstanding_credit_paise"] == 30000
    return sale1, sale2


def _ledger_balance_paise(store_id: int, customer_id: int) -> int:
    with session_scope() as db:
        return customer_repo.balance_paise_for(db, store_id, customer_id)


# ---------------------------------------------------------------------------
# All 6 mandatory Phase 5.3 numerical scenarios
# ---------------------------------------------------------------------------


def test_scenario_1_advance_applied_200_return_400(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s1.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s1")

    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s1-ret400"},
        json={
            "outcome": "advance",
            "reason": "Scenario 1 partial return",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "4.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    rbody = ret.json()["return"]
    assert rbody["returned_total_paise"] == 40000
    assert rbody["credit_reduced_paise"] == 30000
    assert rbody["advance_restored_paise"] == 10000

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["original_credit_paise"] == 50000
    assert s2["credit_reversed_paise"] == 40000
    assert s2["advance_applied_paise"] == 10000
    assert s2["outstanding_credit_paise"] == 0
    assert s1["credit_retained_advance_paise"] == 10000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -10000


def test_scenario_2_advance_applied_200_return_100(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s2.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s2")

    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s2-ret100"},
        json={
            "outcome": "credit_adjust",
            "reason": "Scenario 2 partial return",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    rbody = ret.json()["return"]
    assert rbody["credit_reduced_paise"] == 10000
    assert rbody["advance_restored_paise"] == 0

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["credit_reversed_paise"] == 10000
    assert s2["advance_applied_paise"] == 20000
    assert s2["outstanding_credit_paise"] == 20000
    assert s1["credit_retained_advance_paise"] == 0
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == 20000


def test_scenario_3_advance_applied_200_full_return_500(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s3.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s3")

    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s3-ret500"},
        json={
            "outcome": "advance",
            "reason": "Scenario 3 full partial return",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "5.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    rbody = ret.json()["return"]
    assert rbody["credit_reduced_paise"] == 30000
    assert rbody["advance_restored_paise"] == 20000

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["credit_reversed_paise"] == 50000
    assert s2["advance_applied_paise"] == 0
    assert s2["outstanding_credit_paise"] == 0
    assert s2["return_state"] == "fully_returned"
    assert s1["credit_retained_advance_paise"] == 20000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -20000


def test_scenario_4_two_partial_returns_cumulatively_reverse_advance(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s4.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s4")
    item_id = sale2["items"][0]["id"]

    # Return 1: Rs 400 -> reverses Rs 300 credit + restores Rs 100 advance
    r1_res = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s4-ret1"},
        json={
            "outcome": "advance",
            "reason": "Scenario 4 return 1",
            "items": [
                {"sale_item_id": item_id, "quantity": "4.000", "return_condition": "resalable"}
            ],
        },
    )
    assert r1_res.status_code == 201, r1_res.text
    r1 = r1_res.json()["return"]
    assert r1["advance_restored_paise"] == 10000

    # Return 2: Rs 100 -> restores remaining Rs 100 advance
    r2_res = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s4-ret2"},
        json={
            "outcome": "advance",
            "reason": "Scenario 4 return 2",
            "items": [
                {"sale_item_id": item_id, "quantity": "1.000", "return_condition": "resalable"}
            ],
        },
    )
    assert r2_res.status_code == 201, r2_res.text
    r2 = r2_res.json()["return"]
    assert r2["credit_reduced_paise"] == 0
    assert r2["advance_restored_paise"] == 10000

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["advance_applied_paise"] == 0
    assert s2["credit_reversed_paise"] == 50000
    assert s2["outstanding_credit_paise"] == 0
    assert s1["credit_retained_advance_paise"] == 20000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -20000


def test_scenario_5_partial_advance_restoration_then_reallocation_to_sale3(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s5.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s5")

    # Return Rs 400 on Sale #2 -> Sale #1 gets Rs 100 retained advance back
    client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s5-ret400"},
        json={
            "outcome": "advance",
            "reason": "Scenario 5 return",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "4.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )

    # Standalone apply-advance on Sale #3 (Rs 300 on credit) using restored Rs 100
    sale3 = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "3.000",
            }
        ],
        payments=[],
        idem_key="s5-s3",
    )
    applied = client.post(
        f"/api/v1/sales/{sale3['id']}/apply-advance",
        headers={**headers, "Idempotency-Key": "s5-apply"},
        json={"allocations": [{"source_sale_id": sale1["id"], "amount": "100.00"}]},
    )
    assert applied.status_code == 200, applied.text
    s3 = applied.json()["sale"]
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s3["advance_applied_paise"] == 10000
    assert s3["outstanding_credit_paise"] == 20000
    assert s1["credit_retained_advance_paise"] == 0
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == 20000


def test_scenario_6_advance_with_credit_collection_then_return_and_pending_upi_refund(
    tmp_path, monkeypatch
):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s6.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s6")

    # Collect Rs 300 via UPI on Sale #2 -> outstanding becomes 0
    col = client.post(
        f"/api/v1/sales/{sale2['id']}/payments",
        headers={**headers, "Idempotency-Key": "s6-col300"},
        json={"method": "upi", "amount": "300.00", "reference_no": "UTR-S6"},
    )
    assert col.status_code == 201, col.text
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == 0

    # Return Rs 400 with outcome=refund -> Rs 300 pending UPI refund + Rs 100 advance restored
    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s6-ret400"},
        json={
            "outcome": "refund",
            "reason": "Scenario 6 return",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "4.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    resp_body = ret.json()
    rbody = resp_body["return"]
    assert rbody["advance_restored_paise"] == 10000
    assert len(resp_body["refunds"]) == 1
    refund_id = resp_body["refunds"][0]["id"]
    assert resp_body["refunds"][0]["status"] == "pending"
    assert resp_body["refunds"][0]["amount_paise"] == 30000

    # While refund is pending, Sale #1's Rs 100 restored advance IS spendable,
    # while the Rs 300 pending refund is NOT spendable.
    spendable = client.get(
        f"/api/v1/customers/{seeded['ramesh']['id']}/spendable-advance",
        headers=headers,
    ).json()
    assert spendable["available_spendable_advance_paise"] == 10000

    # Confirm the Rs 300 UPI refund
    conf = client.post(
        f"/api/v1/sales/{sale2['id']}/refunds/{refund_id}/confirm",
        headers=headers,
        json={"reference_no": "UTR-REF-6"},
    )
    assert conf.status_code == 200, conf.text
    assert conf.json()["refund"]["status"] == "processed"

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["credit_refunded_paise"] == 30000
    assert s2["credit_reversed_paise"] == 40000
    assert s2["advance_applied_paise"] == 10000
    assert s2["outstanding_credit_paise"] == 0
    assert s1["credit_retained_advance_paise"] == 10000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -10000


# ---------------------------------------------------------------------------
# Mixed conditions, cumulative discount proration & inventory integrity
# ---------------------------------------------------------------------------


def test_mixed_condition_return_and_inventory_movements(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="mix.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)

    sale = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "5.000",
            }
        ],
        payments=[{"method": "cash", "amount": "500.00"}],
        idem_key="mix-sale",
    )
    prod_after_sale = client.get(
        f"/api/v1/products/{seeded['item100']['id']}", headers=headers
    ).json()
    assert Decimal(str(prod_after_sale["current_stock"])) == Decimal("95.000")

    # Return 1 resalable + 1 damaged from the same sale_item_id in ONE request
    ret = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**headers, "Idempotency-Key": "mix-ret"},
        json={
            "outcome": "refund",
            "reason": "1 unopened, 1 torn packet",
            "items": [
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                },
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "damaged",
                    "condition_reason": "Torn packet",
                },
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    rbody = ret.json()["return"]
    assert len(rbody["items"]) == 2
    assert rbody["returned_total_paise"] == 20000
    assert rbody["refund_amount_paise"] == 20000

    # Stock must increase by ONLY +1 (resalable), NOT +2!
    prod_after_ret = client.get(
        f"/api/v1/products/{seeded['item100']['id']}", headers=headers
    ).json()
    assert Decimal(str(prod_after_ret["current_stock"])) == Decimal("96.000")

    # Cannot reverse sale once a partial return exists -> HTTP 409
    rev = client.post(
        f"/api/v1/sales/{sale['id']}/reverse",
        headers={**headers, "Idempotency-Key": "mix-rev"},
        json={"outcome": "advance", "reason": "Full reversal blocked check"},
    )
    assert rev.status_code == 409


def test_cumulative_line_and_bill_discount_proration_reconciles_exactly(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="disc.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)

    # Line 1: 3 x 100 = 300, line_discount = 30 -> line_total = 270
    # Line 2: 1 x 50  = 50,  line_discount = 0  -> line_total = 50
    # Subtotal = 320, bill discount = 35 -> Sale Total = 285
    sale = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        discount="35.00",
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "3.000",
                "line_discount": "30.00",
            },
            {
                "product_id": seeded["sugar"]["id"],
                "unit_id": seeded["kg"]["id"],
                "quantity": "1.000",
            },
        ],
        payments=[{"method": "cash", "amount": "285.00"}],
        idem_key="disc-sale",
    )
    assert sale["total_paise"] == 28500
    li1, li2 = sale["items"][0], sale["items"][1]

    # Return all 3 of Line 1 across 3 separate 1-qty partial returns, then Line 2
    totals = []
    for idx in range(3):
        r = client.post(
            f"/api/v1/sales/{sale['id']}/returns",
            headers={**headers, "Idempotency-Key": f"disc-r1-{idx}"},
            json={
                "outcome": "advance",
                "reason": "Proration return",
                "items": [
                    {
                        "sale_item_id": li1["id"],
                        "quantity": "1.000",
                        "return_condition": "resalable",
                    }
                ],
            },
        )
        assert r.status_code == 201, r.text
        totals.append(r.json()["return"]["returned_total_paise"])

    r_sugar = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**headers, "Idempotency-Key": "disc-r2"},
        json={
            "outcome": "advance",
            "reason": "Proration sugar return",
            "items": [
                {"sale_item_id": li2["id"], "quantity": "1.000", "return_condition": "resalable"}
            ],
        },
    )
    assert r_sugar.status_code == 201, r_sugar.text
    totals.append(r_sugar.json()["return"]["returned_total_paise"])

    assert sum(totals) == 28500
    final_sale = client.get(f"/api/v1/sales/{sale['id']}", headers=headers).json()
    assert final_sale["returned_total_paise"] == 28500
    assert final_sale["return_state"] == "fully_returned"


# ---------------------------------------------------------------------------
# RBAC, store isolation, idempotency, concurrency & voice return_draft
# ---------------------------------------------------------------------------


def test_rbac_store_isolation_and_idempotency(tmp_path, monkeypatch):
    client, owner_token, store1_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="rbac.db")
    h_owner = _auth(owner_token, store1_id)
    seeded = _seed_store(client, h_owner)

    # Register a cashier and add them to Store 1
    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Cashier",
            "email": "cashier@p5.in",
            "password": "StrongPassword123",
            "store_name": "Other Store",
        },
    ).json()
    cashier_token = cashier_reg["access_token"]
    store2_id = int(cashier_reg["user"]["active_store_id"])

    add_member = client.post(
        f"/api/v1/stores/{store1_id}/members",
        headers=h_owner,
        json={"email": "cashier@p5.in", "role": "cashier"},
    )
    assert add_member.status_code in (200, 201), add_member.text
    h_cashier_s1 = _auth(cashier_token, store1_id)
    h_cashier_s2 = _auth(cashier_token, store2_id)

    sale = _create_sale(
        client,
        h_owner,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "2.000",
            }
        ],
        payments=[{"method": "cash", "amount": "200.00"}],
        idem_key="rbac-sale",
    )

    # Cashier CAN view eligibility & return list
    assert (
        client.get(
            f"/api/v1/sales/{sale['id']}/return-eligibility", headers=h_cashier_s1
        ).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/sales/{sale['id']}/returns", headers=h_cashier_s1).status_code == 200
    )

    # Cashier CANNOT create partial return -> 403
    c_ret = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**h_cashier_s1, "Idempotency-Key": "c-ret"},
        json={
            "outcome": "advance",
            "reason": "Cashier forbidden",
            "items": [
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert c_ret.status_code == 403

    # Cross-store access -> 404
    assert (
        client.get(f"/api/v1/sales/{sale['id']}/returns", headers=h_cashier_s2).status_code == 404
    )

    # Owner idempotency replay & payload mismatch -> 409
    r_ok = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**h_owner, "Idempotency-Key": "o-ret-idem"},
        json={
            "outcome": "advance",
            "reason": "Owner idem test",
            "items": [
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert r_ok.status_code == 201
    r_replay = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**h_owner, "Idempotency-Key": "o-ret-idem"},
        json={
            "outcome": "advance",
            "reason": "Owner idem test",
            "items": [
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert r_replay.status_code == 201
    assert r_replay.json()["return"]["id"] == r_ok.json()["return"]["id"]

    r_mismatch = client.post(
        f"/api/v1/sales/{sale['id']}/returns",
        headers={**h_owner, "Idempotency-Key": "o-ret-idem"},
        json={
            "outcome": "refund",
            "reason": "Owner idem test",
            "items": [
                {
                    "sale_item_id": sale["items"][0]["id"],
                    "quantity": "1.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert r_mismatch.status_code == 409


def test_concurrent_partial_returns_prevent_over_return(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="conc.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)

    sale = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "2.000",
            }
        ],
        payments=[{"method": "cash", "amount": "200.00"}],
        idem_key="conc-sale",
    )
    si_id = sale["items"][0]["id"]
    results: list[int] = []
    lock = threading.Lock()

    def _worker(idx: int):
        res = client.post(
            f"/api/v1/sales/{sale['id']}/returns",
            headers={**headers, "Idempotency-Key": f"conc-ret-{idx}"},
            json={
                "outcome": "advance",
                "reason": "Concurrent return",
                "items": [
                    {"sale_item_id": si_id, "quantity": "2.000", "return_condition": "resalable"}
                ],
            },
        )
        with lock:
            results.append(res.status_code)

    t1 = threading.Thread(target=_worker, args=(1,))
    t2 = threading.Thread(target=_worker, args=(2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(results) == [201, 422]


def test_voice_return_draft_never_auto_persists(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="voice_ret.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)

    sale = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "3.000",
            }
        ],
        payments=[],
        idem_key="vret-sale",
    )

    resp = client.post(
        "/api/v1/interpret",
        headers=headers,
        json={"text": "Ramesh returned 1 Aashirvaad Atta damaged"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "return_draft"
    assert body["requires_confirmation"] is True
    assert body["sale_id"] == sale["id"]
    assert body["items"][0]["return_condition"] == "damaged"
    assert body["items"][0]["quantity"] == 1.0

    # Must NOT have persisted any return yet
    assert client.get(f"/api/v1/sales/{sale['id']}/returns", headers=headers).json() == []


def test_alembic_0006_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "mig0006.db"
    url = f"sqlite:///{db_file.as_posix()}"
    dispose_engines()
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_migration_cache()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0005_phase4_pos_billing")
    command.upgrade(cfg, "head")
    dispose_engines()


# ---------------------------------------------------------------------------
# Phase 5.1 Audit Additions: Approved Scenario 4 (350 + 150),
# Approved Scenario 6 (200 UPI + 450 return), concurrency & lock ordering
# ---------------------------------------------------------------------------


def test_approved_scenario_4_350_then_150_cumulatively_reverses_200_advance(
    tmp_path, monkeypatch
):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s4_350.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s4a")
    item_id = sale2["items"][0]["id"]

    # Return 1: Rs 350 (3.500 * 100) -> reverses Rs 300 credit + restores Rs 50 advance
    r1_res = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s4a-ret350"},
        json={
            "outcome": "advance",
            "reason": "First return Rs 350",
            "items": [
                {"sale_item_id": item_id, "quantity": "3.500", "return_condition": "resalable"}
            ],
        },
    )
    assert r1_res.status_code == 201, r1_res.text
    r1 = r1_res.json()["return"]
    assert r1["returned_total_paise"] == 35000
    assert r1["credit_reduced_paise"] == 30000
    assert r1["advance_restored_paise"] == 5000

    s2_mid = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1_mid = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2_mid["credit_reversed_paise"] == 35000
    assert s2_mid["advance_applied_paise"] == 15000
    assert s2_mid["outstanding_credit_paise"] == 0
    assert s1_mid["credit_retained_advance_paise"] == 5000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -5000

    # Return 2: Rs 150 (1.500 * 100) -> reverses remaining Rs 150 advance allocation
    r2_res = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s4a-ret150"},
        json={
            "outcome": "advance",
            "reason": "Second return Rs 150",
            "items": [
                {"sale_item_id": item_id, "quantity": "1.500", "return_condition": "resalable"}
            ],
        },
    )
    assert r2_res.status_code == 201, r2_res.text
    r2 = r2_res.json()["return"]
    assert r2["returned_total_paise"] == 15000
    assert r2["credit_reduced_paise"] == 0
    assert r2["advance_restored_paise"] == 15000

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["credit_reversed_paise"] == 50000
    assert s2["advance_applied_paise"] == 0
    assert s2["outstanding_credit_paise"] == 0
    assert s2["return_state"] == "fully_returned"
    assert s2["advance_allocations_in"][0]["reversed_paise"] == 20000
    assert s2["advance_allocations_in"][0]["status"] == "fully_reversed"
    assert s1["credit_retained_advance_paise"] == 20000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -20000


def test_approved_scenario_6_collect_200_upi_return_450_pending_refund_and_confirm(
    tmp_path, monkeypatch
):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="s6_450.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="s6a")

    # Collect Rs 200 via UPI on Sale #2 -> outstanding becomes Rs 100
    col = client.post(
        f"/api/v1/sales/{sale2['id']}/payments",
        headers={**headers, "Idempotency-Key": "s6a-col200"},
        json={"method": "upi", "amount": "200.00", "reference_no": "UTR-S6A"},
    )
    assert col.status_code == 201, col.text
    assert col.json()["sale"]["outstanding_credit_paise"] == 10000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == 10000

    # Return Rs 450 (4.500 * 100) with outcome=refund:
    # Rs 100 credit reduction + Rs 200 pending UPI refund + Rs 150 advance restoration
    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "s6a-ret450"},
        json={
            "outcome": "refund",
            "reason": "Scenario 6 approved return Rs 450",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "4.500",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    resp_body = ret.json()
    rbody = resp_body["return"]
    assert rbody["returned_total_paise"] == 45000
    assert rbody["credit_reduced_paise"] == 10000
    assert rbody["advance_restored_paise"] == 15000
    assert len(resp_body["refunds"]) == 1
    refund_id = resp_body["refunds"][0]["id"]
    assert resp_body["refunds"][0]["status"] == "pending"
    assert resp_body["refunds"][0]["method"] == "upi"
    assert resp_body["refunds"][0]["amount_paise"] == 20000

    # While refund is pending: Rs 150 restored advance on Sale #1 IS spendable,
    # while Rs 200 pending UPI refund is held and NOT spendable.
    spendable = client.get(
        f"/api/v1/customers/{seeded['ramesh']['id']}/spendable-advance",
        headers=headers,
    ).json()
    assert spendable["pending_refund_hold_paise"] == 20000
    assert spendable["available_spendable_advance_paise"] == 15000

    # Confirm the Rs 200 UPI refund
    conf = client.post(
        f"/api/v1/sales/{sale2['id']}/refunds/{refund_id}/confirm",
        headers=headers,
        json={"reference_no": "UTR-REF-6A"},
    )
    assert conf.status_code == 200, conf.text
    assert conf.json()["refund"]["status"] == "processed"

    s2 = client.get(f"/api/v1/sales/{sale2['id']}", headers=headers).json()
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s2["credit_refunded_paise"] == 20000
    assert s2["credit_reversed_paise"] == 45000
    assert s2["advance_applied_paise"] == 5000
    assert s2["outstanding_credit_paise"] == 0
    assert s1["credit_retained_advance_paise"] == 15000
    assert _ledger_balance_paise(store_id, seeded["ramesh"]["id"]) == -15000


def test_concurrent_advance_allocations_prevent_double_spend(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="conc_adv.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)

    # Create Sale #1 with Rs 200 retained advance
    sale1 = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "2.000",
            }
        ],
        payments=[{"method": "cash", "amount": "200.00"}],
        idem_key="ca-s1",
    )
    ret1 = client.post(
        f"/api/v1/sales/{sale1['id']}/returns",
        headers={**headers, "Idempotency-Key": "ca-s1-ret"},
        json={
            "outcome": "advance",
            "reason": "Retain Rs 200 advance",
            "items": [
                {
                    "sale_item_id": sale1["items"][0]["id"],
                    "quantity": "2.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret1.status_code == 201, ret1.text

    # Create two credit sales (#2 and #3) and race apply-advance on both for the same Rs 200
    sale2 = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "3.000",
            }
        ],
        payments=[],
        idem_key="ca-s2",
    )
    sale3 = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "3.000",
            }
        ],
        payments=[],
        idem_key="ca-s3",
    )

    statuses: list[int] = []
    lock = threading.Lock()

    def _apply(target_sale_id: int, idx: int):
        res = client.post(
            f"/api/v1/sales/{target_sale_id}/apply-advance",
            headers={**headers, "Idempotency-Key": f"ca-race-{idx}"},
            json={"allocations": [{"source_sale_id": sale1["id"], "amount": "200.00"}]},
        )
        with lock:
            statuses.append(res.status_code)

    t1 = threading.Thread(target=_apply, args=(sale2["id"], 1))
    t2 = threading.Thread(target=_apply, args=(sale3["id"], 2))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(statuses) == [200, 422]
    s1 = client.get(f"/api/v1/sales/{sale1['id']}", headers=headers).json()
    assert s1["credit_retained_advance_paise"] == 0


def test_lock_order_in_create_partial_return_and_create_sale(tmp_path, monkeypatch):
    from app.repositories import sales_repo

    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="lockorder.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    sale1, sale2 = _setup_sale1_advance_and_sale2(client, headers, seeded, prefix="lo")

    events: list[str] = []

    orig_cust = sales_repo.get_customer_for_update
    orig_sales = sales_repo.get_sales_by_ids
    orig_allocs = sales_repo.list_advance_allocations_for_dest
    orig_items = sales_repo.list_sale_items_locked
    orig_pays = sales_repo.list_sale_payments_locked
    orig_refunds = sales_repo.list_sale_refunds_locked
    orig_prods = sales_repo.get_products_by_ids

    def _w_cust(db, sid, cid):
        events.append("customer")
        return orig_cust(db, sid, cid)

    def _w_sales(db, sid, sale_ids, *, for_update=False):
        if for_update:
            events.append(f"sale:{sorted(set(sale_ids))}")
        return orig_sales(db, sid, sale_ids, for_update=for_update)

    def _w_allocs(db, sid, dest_id, *, for_update=False):
        if for_update:
            events.append("advance_allocation")
        return orig_allocs(db, sid, dest_id, for_update=for_update)

    def _w_items(db, sid, sale_id, *, for_update=False):
        if for_update:
            events.append("sale_item")
        return orig_items(db, sid, sale_id, for_update=for_update)

    def _w_pays(db, sid, sale_id, *, for_update=False):
        if for_update:
            events.append("sale_payment")
        return orig_pays(db, sid, sale_id, for_update=for_update)

    def _w_refunds(db, sid, sale_id, *, for_update=False):
        if for_update:
            events.append(f"sale_refund:{sale_id}")
        return orig_refunds(db, sid, sale_id, for_update=for_update)

    def _w_prods(db, sid, pids, *, for_update=False):
        if for_update:
            events.append(f"product:{sorted(set(pids))}")
        return orig_prods(db, sid, pids, for_update=for_update)

    monkeypatch.setattr(sales_repo, "get_customer_for_update", _w_cust)
    monkeypatch.setattr(sales_repo, "get_sales_by_ids", _w_sales)
    monkeypatch.setattr(sales_repo, "list_advance_allocations_for_dest", _w_allocs)
    monkeypatch.setattr(sales_repo, "list_sale_items_locked", _w_items)
    monkeypatch.setattr(sales_repo, "list_sale_payments_locked", _w_pays)
    monkeypatch.setattr(sales_repo, "list_sale_refunds_locked", _w_refunds)
    monkeypatch.setattr(sales_repo, "get_products_by_ids", _w_prods)

    # 1. Verify create_partial_return acquires locks strictly in frozen order
    events.clear()
    ret = client.post(
        f"/api/v1/sales/{sale2['id']}/returns",
        headers={**headers, "Idempotency-Key": "lo-ret400"},
        json={
            "outcome": "advance",
            "reason": "Lock order check",
            "items": [
                {
                    "sale_item_id": sale2["items"][0]["id"],
                    "quantity": "4.000",
                    "return_condition": "resalable",
                }
            ],
        },
    )
    assert ret.status_code == 201, ret.text
    assert events == [
        "customer",
        f"sale:{sorted([sale1['id'], sale2['id']])}",
        "advance_allocation",
        "sale_item",
        "sale_payment",
        f"sale_refund:{sale2['id']}",
        f"product:{[seeded['item100']['id']]}",
    ]

    # 2. Verify create_sale with checkout advance_allocations locks:
    # Customer -> Sale -> SaleRefund -> Product
    events.clear()
    sale3 = _create_sale(
        client,
        headers,
        customer_id=seeded["ramesh"]["id"],
        items=[
            {
                "product_id": seeded["item100"]["id"],
                "unit_id": seeded["pcs"]["id"],
                "quantity": "2.000",
            }
        ],
        payments=[],
        advance_allocations=[{"source_sale_id": sale1["id"], "amount": "100.00"}],
        idem_key="lo-s3",
    )
    assert sale3["advance_applied_paise"] == 10000
    assert events == [
        "customer",
        f"sale:{[sale1['id']]}",
        f"sale_refund:{sale1['id']}",
        f"product:{[seeded['item100']['id']]}",
    ]


def test_lock_order_in_standalone_apply_advance(tmp_path, monkeypatch):
    from app.repositories import sales_repo

    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="lockorder_adv.db")
    headers = _auth(token, store_id)
    seeded = _seed_store(client, headers)
    cust_id = seeded["ramesh"]["id"]
    p_id = seeded["item100"]["id"]
    u_id = seeded["pcs"]["id"]

    # Create src_low (id=1), dest_sale (id=2), src_high (id=3) so destination ID sits
    # between source IDs and tests ascending Sale + ascending source SaleRefund locking.
    src_low = _create_sale(
        client,
        headers,
        customer_id=cust_id,
        items=[{"product_id": p_id, "unit_id": u_id, "quantity": "1.000"}],
        payments=[{"method": "cash", "amount": "100.00"}],
        idem_key="loa-src1",
    )
    assert (
        client.post(
            f"/api/v1/sales/{src_low['id']}/returns",
            headers={**headers, "Idempotency-Key": "loa-ret1"},
            json={
                "outcome": "advance",
                "reason": "Retain advance 1",
                "items": [
                    {
                        "sale_item_id": src_low["items"][0]["id"],
                        "quantity": "1.000",
                        "return_condition": "resalable",
                    }
                ],
            },
        ).status_code
        == 201
    )

    dest_sale = _create_sale(
        client,
        headers,
        customer_id=cust_id,
        items=[{"product_id": p_id, "unit_id": u_id, "quantity": "3.000"}],
        payments=[],
        idem_key="loa-dest",
    )

    src_high = _create_sale(
        client,
        headers,
        customer_id=cust_id,
        items=[{"product_id": p_id, "unit_id": u_id, "quantity": "1.000"}],
        payments=[{"method": "cash", "amount": "100.00"}],
        idem_key="loa-src2",
    )
    assert (
        client.post(
            f"/api/v1/sales/{src_high['id']}/returns",
            headers={**headers, "Idempotency-Key": "loa-ret2"},
            json={
                "outcome": "advance",
                "reason": "Retain advance 2",
                "items": [
                    {
                        "sale_item_id": src_high["items"][0]["id"],
                        "quantity": "1.000",
                        "return_condition": "resalable",
                    }
                ],
            },
        ).status_code
        == 201
    )

    events: list[str] = []
    orig_cust = sales_repo.get_customer_for_update
    orig_sales = sales_repo.get_sales_by_ids
    orig_refunds = sales_repo.list_sale_refunds_locked
    orig_prods = sales_repo.get_products_by_ids

    def _w_cust(db, sid, cid):
        events.append("customer")
        return orig_cust(db, sid, cid)

    def _w_sales(db, sid, sale_ids, *, for_update=False):
        if for_update:
            events.append(f"sale:{sorted(set(sale_ids))}")
        return orig_sales(db, sid, sale_ids, for_update=for_update)

    def _w_refunds(db, sid, sale_id, *, for_update=False):
        if for_update:
            events.append(f"sale_refund:{sale_id}")
        return orig_refunds(db, sid, sale_id, for_update=for_update)

    def _w_prods(db, sid, pids, *, for_update=False):
        if for_update:
            events.append(f"product:{sorted(set(pids))}")
        return orig_prods(db, sid, pids, for_update=for_update)

    monkeypatch.setattr(sales_repo, "get_customer_for_update", _w_cust)
    monkeypatch.setattr(sales_repo, "get_sales_by_ids", _w_sales)
    monkeypatch.setattr(sales_repo, "list_sale_refunds_locked", _w_refunds)
    monkeypatch.setattr(sales_repo, "get_products_by_ids", _w_prods)

    # Pass allocations in descending source_sale_id order to verify sorting.
    res = client.post(
        f"/api/v1/sales/{dest_sale['id']}/apply-advance",
        headers={**headers, "Idempotency-Key": "loa-apply"},
        json={
            "allocations": [
                {"source_sale_id": src_high["id"], "amount": "100.00"},
                {"source_sale_id": src_low["id"], "amount": "100.00"},
            ]
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sale"]["advance_applied_paise"] == 20000
    assert body["sale"]["outstanding_credit_paise"] == 10000

    assert events == [
        "customer",
        f"sale:{sorted([src_low['id'], dest_sale['id'], src_high['id']])}",
        f"sale_refund:{src_low['id']}",
        f"sale_refund:{src_high['id']}",
    ]
    assert not any(ev.startswith("product:") for ev in events)

    s_low = client.get(f"/api/v1/sales/{src_low['id']}", headers=headers).json()
    s_high = client.get(f"/api/v1/sales/{src_high['id']}", headers=headers).json()
    assert s_low["credit_retained_advance_paise"] == 0
    assert s_high["credit_retained_advance_paise"] == 0
