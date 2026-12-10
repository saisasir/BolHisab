"""Phase 3 tests: Products, categories, units, aliases, stock movements, arrivals, and voice."""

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
from app.core.database import dispose_engines, get_engine, session_scope
from app.services import inventory_service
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
    db_name: str = "phase3.db",
    email: str = "owner@kirana.in",
    store_name: str = "Kirana Store",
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
    return client, body["access_token"], body["user"]["active_store_id"], db_file


# ---------------------------------------------------------------------------
# 1. Categories, units, products, duplicate SKU/barcode & store isolation
# ---------------------------------------------------------------------------


def test_products_categories_units_aliases_and_store_isolation(tmp_path, monkeypatch):
    client, token_a, store_a, _ = _bootstrap(
        tmp_path, monkeypatch, db_name="p3_cat.db", email="a@p3.in", store_name="Store A"
    )
    reg_b = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner B",
            "email": "b@p3.in",
            "password": "StrongPassword123",
            "store_name": "Store B",
        },
    ).json()
    headers_a = _auth(token_a, store_a)
    headers_b = _auth(reg_b["access_token"], reg_b["user"]["active_store_id"])

    # Units auto-seeded + custom unit support
    units = client.get("/api/v1/units", headers=headers_a).json()
    by_code = {u["code"]: u for u in units}
    assert {"pcs", "kg", "g", "L", "ml", "pkt", "btl", "box", "dz", "bag"} <= set(by_code)

    custom_u = client.post(
        "/api/v1/units",
        headers=headers_a,
        json={"name": "Tin", "code": "tin", "unit_family": "custom"},
    )
    assert custom_u.status_code == 201

    # Categories: parent + child + active-product deactivation guard
    parent_cat = client.post(
        "/api/v1/categories", headers=headers_a, json={"name": "Staples"}
    ).json()
    rice_cat = client.post(
        "/api/v1/categories",
        headers=headers_a,
        json={"name": "Rice and Grains", "parent_id": parent_cat["id"]},
    ).json()
    assert rice_cat["parent_id"] == parent_cat["id"]

    # Create product with aliases & opening stock
    rice = client.post(
        "/api/v1/products",
        headers=headers_a,
        json={
            "name": "Basmati Rice",
            "category_id": rice_cat["id"],
            "brand": "India Gate",
            "primary_unit_id": by_code["kg"]["id"],
            "purchase_price": "95.00",
            "selling_price": "120.00",
            "opening_stock": "10.500",
            "reorder_level": "5.000",
            "sku": "SKU-RICE-01",
            "barcode": "8901234567890",
            "aliases": ["Basmati", "బాస్మతి బియ్యం", "बासमती चावल"],
        },
    )
    assert rice.status_code == 201, rice.text
    rice_data = rice.json()
    assert rice_data["current_stock"] == pytest.approx(10.5)
    assert rice_data["purchase_price"] == pytest.approx(95.0)
    assert rice_data["selling_price"] == pytest.approx(120.0)
    assert len(rice_data["aliases"]) == 3

    # Duplicate SKU or barcode in Store A -> 409; in Store B -> allowed (store isolated)
    assert (
        client.post(
            "/api/v1/products",
            headers=headers_a,
            json={
                "name": "Duplicate SKU Item",
                "primary_unit_id": by_code["kg"]["id"],
                "sku": "sku-rice-01",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/products",
            headers=headers_a,
            json={
                "name": "Duplicate Barcode Item",
                "primary_unit_id": by_code["kg"]["id"],
                "barcode": "8901234567890",
            },
        ).status_code
        == 409
    )

    units_b = {u["code"]: u for u in client.get("/api/v1/units", headers=headers_b).json()}
    store_b_prod = client.post(
        "/api/v1/products",
        headers=headers_b,
        json={
            "name": "Store B Rice",
            "primary_unit_id": units_b["kg"]["id"],
            "sku": "SKU-RICE-01",
            "barcode": "8901234567890",
        },
    )
    assert store_b_prod.status_code == 201

    # Cannot deactivate category while Basmati Rice is active
    cat_block = client.patch(
        f"/api/v1/categories/{rice_cat['id']}",
        headers=headers_a,
        json={"status": "inactive"},
    )
    assert cat_block.status_code == 409

    # Search by alias, SKU, barcode, and category
    assert (
        client.get("/api/v1/products", headers=headers_a, params={"q": "బాస్మతి"}).json()["total"]
        == 1
    )
    assert (
        client.get("/api/v1/products", headers=headers_a, params={"q": "SKU-RICE"}).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/api/v1/products", headers=headers_a, params={"q": "8901234567890"}
        ).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/api/v1/products", headers=headers_a, params={"category_id": rice_cat["id"]}
        ).json()["total"]
        == 1
    )

    # Cross-store product access & mutation blocked (404)
    assert (
        client.get(f"/api/v1/products/{rice_data['id']}", headers=headers_b).status_code == 404
    )
    assert (
        client.patch(
            f"/api/v1/products/{rice_data['id']}",
            headers=headers_b,
            json={"selling_price": "999.00"},
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# 2. Inventory movements, fractional qty, unit conversion, thresholds & RBAC
# ---------------------------------------------------------------------------


def test_inventory_movements_conversions_reconciliation_and_rbac(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p3_inv.db")
    headers = _auth(token, store_id)

    # Register cashier user on same store
    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Cashier", "email": "cashier@p3.in", "password": "StrongPassword123"},
    ).json()
    with session_scope() as db:
        cid = db.execute(text("SELECT id FROM users WHERE email='cashier@p3.in'")).scalar_one()
        db.execute(
            text(
                "INSERT INTO store_memberships (user_id, store_id, role, is_active, created_at) "
                "VALUES (:uid, :sid, 'cashier', 1, '2026-12-10T10:00:00+05:30')"
            ),
            {"uid": cid, "sid": store_id},
        )
    cashier_headers = _auth(cashier_reg["access_token"], store_id)

    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}
    sugar = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Sugar",
            "primary_unit_id": units["kg"]["id"],
            "purchase_price": "40.00",
            "selling_price": "48.00",
            "opening_stock": "2.000",
            "reorder_level": "1.500",
        },
    ).json()
    biscuit = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Biscuits",
            "primary_unit_id": units["pcs"]["id"],
            "purchase_price": "8.00",
            "selling_price": "10.00",
            "opening_stock": "0",
            "reorder_level": "5",
        },
    ).json()

    # Valid gram -> kg fractional reduction: 750 g out -> 1.250 kg left (low stock).
    dmg = client.post(
        "/api/v1/inventory/adjustments",
        headers=headers,
        json={
            "product_id": sugar["id"],
            "movement_type": "damaged_stock",
            "quantity": "750",
            "unit_id": units["g"]["id"],
            "reason": "Torn sack",
        },
    )
    assert dmg.status_code == 201, dmg.text
    assert dmg.json()["new_stock"] == pytest.approx(1.25)

    # Invalid conversions: Packet unconfigured -> 422; Litre->kg -> 422; 0.5 pcs -> 422.
    assert (
        client.post(
            "/api/v1/inventory/adjustments",
            headers=headers,
            json={
                "product_id": sugar["id"],
                "movement_type": "stock_adjustment_in",
                "quantity": "2",
                "unit_id": units["pkt"]["id"],
                "reason": "No packet config",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/inventory/adjustments",
            headers=headers,
            json={
                "product_id": sugar["id"],
                "movement_type": "stock_adjustment_in",
                "quantity": "1",
                "unit_id": units["L"]["id"],
                "reason": "Wrong family",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/inventory/adjustments",
            headers=headers,
            json={
                "product_id": biscuit["id"],
                "movement_type": "stock_adjustment_in",
                "quantity": "0.5",
                "unit_id": units["pcs"]["id"],
                "reason": "Fractional pieces invalid",
            },
        ).status_code
        == 422
    )

    # Explicit packaging conversion: 1 Bag of Sugar = 25 kg; dozen -> pcs on Biscuits.
    conv_res = client.post(
        f"/api/v1/products/{sugar['id']}/conversions",
        headers=headers,
        json={"unit_id": units["bag"]["id"], "multiplier": "25"},
    )
    assert conv_res.status_code == 201
    bag_in = client.post(
        "/api/v1/inventory/adjustments",
        headers=headers,
        json={
            "product_id": sugar["id"],
            "movement_type": "stock_adjustment_in",
            "quantity": "1",
            "unit_id": units["bag"]["id"],
            "reason": "Bag restock",
        },
    )
    assert bag_in.status_code == 201
    assert bag_in.json()["new_stock"] == pytest.approx(26.25)

    # Stock loss & correction out
    lost = client.post(
        "/api/v1/inventory/adjustments",
        headers=headers,
        json={
            "product_id": sugar["id"],
            "movement_type": "lost_stock",
            "quantity": "25.000",
            "unit_id": units["kg"]["id"],
            "reason": "Miscount audit",
        },
    )
    assert lost.status_code == 201
    assert lost.json()["new_stock"] == pytest.approx(1.25)

    # Negative stock deduction rejected
    too_much = client.post(
        "/api/v1/inventory/adjustments",
        headers=headers,
        json={
            "product_id": sugar["id"],
            "movement_type": "stock_adjustment_out",
            "quantity": "5",
            "reason": "Over-deduction",
        },
    )
    assert too_much.status_code == 422

    # Cashier cannot perform sensitive adjustments (403)
    assert (
        client.post(
            "/api/v1/inventory/adjustments",
            headers=cashier_headers,
            json={
                "product_id": sugar["id"],
                "movement_type": "stock_correction",
                "direction": "in",
                "quantity": "5",
                "reason": "Cashier unauthorized",
            },
        ).status_code
        == 403
    )

    # Verify low-stock, out-of-stock, and movement reconciliation
    low_list = client.get("/api/v1/inventory/low-stock", headers=headers).json()
    oos_list = client.get("/api/v1/inventory/out-of-stock", headers=headers).json()
    assert {p["id"] for p in low_list} == {sugar["id"], biscuit["id"]}
    assert [p["id"] for p in oos_list] == [biscuit["id"]]

    sugar_detail = client.get(f"/api/v1/products/{sugar['id']}", headers=headers).json()
    assert sugar_detail["suggested_reorder_qty"] == pytest.approx(0.25)

    with session_scope() as db:
        assert inventory_service.reconcile_product_stock(
            db, store_id=store_id, product_id=sugar["id"]
        )["reconciled"] is True
        assert inventory_service.reconcile_product_stock(
            db, store_id=store_id, product_id=biscuit["id"]
        )["reconciled"] is True


# ---------------------------------------------------------------------------
# 3. Stock arrivals: multi-product, cost math, idempotency, rollback, reversal
# ---------------------------------------------------------------------------


def test_stock_arrivals_cost_idempotency_rollback_and_reversal(tmp_path, monkeypatch):
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p3_arr.db")
    headers = _auth(token, store_id)
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}

    rice = client.post(
        "/api/v1/products",
        headers=headers,
        json={"name": "Rice", "primary_unit_id": units["kg"]["id"]},
    ).json()
    client.post(
        f"/api/v1/products/{rice['id']}/conversions",
        headers=headers,
        json={"unit_id": units["bag"]["id"], "multiplier": "25"},
    )
    biscuits = client.post(
        "/api/v1/products",
        headers=headers,
        json={"name": "Biscuits", "primary_unit_id": units["pkt"]["id"]},
    ).json()
    oil = client.post(
        "/api/v1/products",
        headers=headers,
        json={"name": "Cooking Oil", "primary_unit_id": units["L"]["id"]},
    ).json()

    arrival_payload = {
        "supplier_reference": "Wholesale Depot",
        "invoice_number": "INV-9001",
        "notes": "Morning stock",
        "idempotency_key": "arrival-key-0001",
        "items": [
            {
                "product_id": rice["id"],
                "quantity": "10",
                "unit_id": units["bag"]["id"],
                "purchase_price": "1500.00",
            },
            {
                "product_id": biscuits["id"],
                "quantity": "25",
                "unit_id": units["pkt"]["id"],
                "purchase_price": "18.50",
            },
            {
                "product_id": oil["id"],
                "quantity": "5",
                "unit_id": units["L"]["id"],
                "purchase_price": "140.00",
            },
        ],
    }
    arr1 = client.post("/api/v1/stock-arrivals", headers=headers, json=arrival_payload)
    assert arr1.status_code == 201, arr1.text
    body1 = arr1.json()
    # 10 * 1500 + 25 * 18.50 + 5 * 140 = 15000 + 462.50 + 700 = 16162.50
    assert body1["total_cost"] == pytest.approx(16162.50)
    assert body1["replayed"] is False

    # Stock updated accurately (10 bags * 25 = 250 kg Rice, 25 pkt Biscuits, 5 L Oil)
    rice_after = client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()
    bisc_after = client.get(f"/api/v1/products/{biscuits['id']}", headers=headers).json()
    oil_after = client.get(f"/api/v1/products/{oil['id']}", headers=headers).json()
    assert rice_after["current_stock"] == pytest.approx(250.0)
    assert bisc_after["current_stock"] == pytest.approx(25.0)
    assert oil_after["current_stock"] == pytest.approx(5.0)

    # Idempotent retry replays without duplicating stock; mismatched payload raises 409
    arr1_replay = client.post(
        "/api/v1/stock-arrivals", headers=headers, json=arrival_payload
    ).json()
    assert arr1_replay["replayed"] is True
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()["current_stock"]
        == pytest.approx(250.0)
    )

    conflict = client.post(
        "/api/v1/stock-arrivals",
        headers=headers,
        json={**arrival_payload, "invoice_number": "INV-CHANGED"},
    )
    assert conflict.status_code == 409

    # Atomic rollback if a line item fails mid-arrival
    bad_arrival = client.post(
        "/api/v1/stock-arrivals",
        headers=headers,
        json={
            "items": [
                {"product_id": rice["id"], "quantity": "2", "purchase_price": "100"},
                {
                    "product_id": biscuits["id"],
                    "quantity": "3",
                    "unit_id": units["kg"]["id"],
                    "purchase_price": "10",
                },
            ]
        },
    )
    assert bad_arrival.status_code == 422
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()["current_stock"]
        == pytest.approx(250.0)
    )

    # Auditable reversal of arrival -> stock returns to 0; double reversal blocked (409)
    rev = client.post(
        f"/api/v1/stock-arrivals/{body1['id']}/reverse",
        headers=headers,
        json={"reason": "Damaged truck"},
    )
    assert rev.status_code == 200
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()["current_stock"]
        == pytest.approx(0.0)
    )
    assert (
        client.post(
            f"/api/v1/stock-arrivals/{body1['id']}/reverse",
            headers=headers,
            json={"reason": "Twice"},
        ).status_code
        == 409
    )

    # Product deactivation preserves all historical movements
    client.patch(f"/api/v1/products/{rice['id']}", headers=headers, json={"status": "inactive"})
    movs = client.get(
        "/api/v1/inventory/movements", headers=headers, params={"product_id": rice["id"]}
    ).json()
    assert len(movs) == 2


# ---------------------------------------------------------------------------
# 4. Safe migration 0003 -> 0004 & Multilingual voice/text inventory commands
# ---------------------------------------------------------------------------


def test_migration_0003_to_0004_backup_and_multilingual_voice_inventory(tmp_path, monkeypatch):
    # Test upgrade migration from 0003 -> 0004
    mig_file = tmp_path / "upgrade_0003.db"
    mig_url = f"sqlite:///{mig_file.as_posix()}"
    dispose_engines()
    monkeypatch.setenv("DATABASE_PATH", str(mig_file))
    clear_migration_cache()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", mig_url)
    with get_engine(mig_url).begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0003_phase2_customers_households")
        conn.execute(
            text(
                "INSERT INTO stores (name, owner_name, is_active, created_at) "
                "VALUES ('Old Phase2 Store', 'Owner', 1, '2026-12-01T10:00:00+05:30')"
            )
        )
    dispose_engines()
    bak = ensure_database_ready(mig_url, seed_demo=False)
    assert bak is not None and bak.exists()
    with sqlite3.connect(str(mig_file)) as raw:
        ver = raw.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert ver == "0006_phase5_partial_returns"
        assert raw.execute("SELECT COUNT(*) FROM units").fetchone()[0] == 10

    # Test multilingual voice/text inventory NLU + customer regression
    client, token, store_id, _ = _bootstrap(tmp_path, monkeypatch, db_name="p3_voice.db")
    headers = _auth(token, store_id)
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}

    rice = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Rice",
            "primary_unit_id": units["kg"]["id"],
            "opening_stock": "10",
            "reorder_level": "12",
            "aliases": ["బియ్యం", "चावल"],
        },
    ).json()
    biscuit = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Biscuits",
            "primary_unit_id": units["pkt"]["id"],
            "opening_stock": "40",
            "reorder_level": "10",
            "aliases": ["Biscuit", "बिस्कुट", "బిస్కెట్లు"],
        },
    ).json()
    sugar = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Sugar",
            "primary_unit_id": units["kg"]["id"],
            "opening_stock": "18.5",
            "reorder_level": "5",
            "aliases": ["चीनी", "చక్కెర"],
        },
    ).json()

    # Existing customer ledger regression must still work alongside product catalogue
    client.post("/api/v1/customers", headers=headers, json={"name": "Ramesh"})
    ramesh_cmd = client.post(
        "/api/v1/interpret", headers=headers, json={"text": "Ramesh credit 500"}
    ).json()
    assert ramesh_cmd["action"] == "transaction"
    assert ramesh_cmd["kind"] == "credit"

    in_samples = [
        ("Add 20 kg rice to stock.", rice["id"], 20.0, "kg", "stock_in"),
        ("We received 10 packets of biscuits.", biscuit["id"], 10.0, "pkt", "stock_in"),
        ("Reduce 2 kg rice due to damage.", rice["id"], 2.0, "kg", "adjustment"),
        ("स्टॉक में 20 किलो चावल जोड़ो।", rice["id"], 20.0, "kg", "stock_in"),
        ("10 पैकेट बिस्कुट आए हैं।", biscuit["id"], 10.0, "pkt", "stock_in"),
        ("స్టాక్‌లో 20 కిలోల బియ్యం చేర్చండి.", rice["id"], 20.0, "kg", "stock_in"),
        ("10 ప్యాకెట్లు బిస్కెట్లు వచ్చాయి.", biscuit["id"], 10.0, "pkt", "stock_in"),
        ("Rice 20 kg stock lo add cheyyandi.", rice["id"], 20.0, "kg", "stock_in"),
        ("Biscuit 10 packets vachayi.", biscuit["id"], 10.0, "pkt", "stock_in"),
    ]
    for cmd_text, exp_pid, exp_qty, exp_unit, exp_op in in_samples:
        res = client.post("/api/v1/interpret", headers=headers, json={"text": cmd_text})
        assert res.status_code == 200, f"{cmd_text}: {res.text}"
        body = res.json()
        assert body["action"] == "inventory_draft", f"{cmd_text} -> {body}"
        assert body["product_id"] == exp_pid, cmd_text
        assert body["quantity"] == pytest.approx(exp_qty), cmd_text
        assert body["unit_code"] == exp_unit, cmd_text
        assert body["operation"] == exp_op, cmd_text
        assert body["requires_confirmation"] is True

    # Confirm ZERO stock changes occurred without explicit confirmation
    assert (
        client.get(f"/api/v1/products/{rice['id']}", headers=headers).json()["current_stock"]
        == pytest.approx(10.0)
    )

    # Stock queries + Low stock query
    for q_cmd in (
        "How much sugar is available?",
        "चीनी का कितना स्टॉक है?",
        "చక్కెర ఎంత స్టాక్ ఉంది?",
        "Sugar stock entha undi?",
    ):
        q_res = client.post("/api/v1/interpret", headers=headers, json={"text": q_cmd}).json()
        assert q_res["action"] == "stock_query", f"{q_cmd} -> {q_res}"
        assert q_res["products"][0]["id"] == sugar["id"]
        assert q_res["products"][0]["current_stock"] == pytest.approx(18.5)

    low_q = client.post(
        "/api/v1/interpret", headers=headers, json={"text": "Show low stock."}
    ).json()
    assert low_q["action"] == "low_stock"
    assert low_q["products"][0]["id"] == rice["id"]

    # Ambiguous product (shared alias) + unconfigured packaging unit -> Clarify
    client.post(
        "/api/v1/products",
        headers=headers,
        json={"name": "Brown Rice", "primary_unit_id": units["kg"]["id"], "aliases": ["Rice"]},
    )
    amb_prod = client.post(
        "/api/v1/interpret", headers=headers, json={"text": "Add 5 kg Rice to stock."}
    ).json()
    assert amb_prod["action"] == "clarify"
    assert len(amb_prod["candidates"]) == 2

    bad_unit = client.post(
        "/api/v1/interpret", headers=headers, json={"text": "Add 5 packets of Sugar to stock."}
    ).json()
    assert bad_unit["action"] == "clarify"

    # Invalid quantity rejected with 422
    assert (
        client.post(
            "/api/v1/interpret", headers=headers, json={"text": "Add 999999999 kg Sugar to stock."}
        ).status_code
        == 422
    )
    assert Decimal("18.5") > 0
