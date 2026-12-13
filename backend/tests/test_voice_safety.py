"""Mentor-style voice safety checks through the real /interpret and save endpoints."""

from __future__ import annotations

import pytest


@pytest.fixture
def store(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner",
            "email": "voice@safety.in",
            "password": "StrongPassword123",
            "store_name": "Voice Store",
        },
    ).json()
    headers = {
        "Authorization": f"Bearer {reg['access_token']}",
        "X-Store-Id": str(reg["user"]["active_store_id"]),
    }
    units = {u["code"]: u for u in client.get("/api/v1/units", headers=headers).json()}
    client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "name": "Rice",
            "primary_unit_id": units["kg"]["id"],
            "purchase_price": "80.00",
            "selling_price": "100.00",
            "opening_stock": "50.000",
            "reorder_level": "5.000",
        },
    )
    for name in ("Mahesh Gupta", "Mahesh Kumar", "Dinesh"):
        made = client.post("/api/v1/customers", headers=headers, json={"name": name})
        assert made.status_code in (200, 201), made.text
    return client, headers


def _say(store, text):
    client, headers = store
    res = client.post("/api/v1/interpret", headers=headers, json={"text": text})
    assert res.status_code == 200, res.text
    return res.json()


def test_unknown_product_quantity_is_never_a_rupee_credit(store):
    out = _say(store, "Dinesh bought 2 kg flour")
    assert out["action"] == "clarify"
    assert "product" in out["message"]


def test_first_name_shared_by_two_customers_asks_which_one(store):
    out = _say(store, "Mahesh credit 500")
    assert out["action"] == "clarify"
    assert out["options"] == ["Mahesh Gupta", "Mahesh Kumar"]


def test_full_name_still_resolves(store):
    out = _say(store, "Mahesh Kumar credit 500")
    assert out["action"] == "transaction" and out["customer"] == "Mahesh Kumar"


def test_plain_rupee_credit_is_unaffected(store):
    out = _say(store, "Dinesh credit 500 rupees")
    assert out["action"] == "transaction" and out["kind"] == "credit" and out["amount"] == 500


def test_hinglish_daily_summary(store):
    assert _say(store, "aaj ka hisaab batao")["action"] == "summary"


def test_repeated_save_with_same_key_writes_once(store):
    client, headers = store
    body = {
        "kind": "credit",
        "amount": 100,
        "customer": "Dinesh",
        "idempotency_key": "voice-key-00001",
    }
    first = client.post("/api/v1/transactions", headers=headers, json=body)
    second = client.post("/api/v1/transactions", headers=headers, json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["balance"] == second.json()["balance"] == 100
    changed = client.post("/api/v1/transactions", headers=headers, json={**body, "amount": 999})
    assert changed.status_code == 409


def test_stock_history_marks_inactive_products(store):
    client, headers = store
    rows = client.get("/api/v1/inventory/movements", headers=headers).json()
    rice = next(r for r in rows if r["product_name"] == "Rice")
    assert rice["product_status"] == "active"
    pid = rice["product_id"]
    assert client.patch(
        f"/api/v1/products/{pid}", headers=headers, json={"status": "inactive"}
    ).status_code == 200
    rows = client.get("/api/v1/inventory/movements", headers=headers).json()
    assert next(r for r in rows if r["product_id"] == pid)["product_status"] == "inactive"


@pytest.mark.parametrize(
    "text",
    ["Mahesh Gupta bought 5", "Dinesh took 3", "Dinesh bought five", "Dinesh khareeda 5"],
)
def test_bare_number_with_buy_verb_asks_what_it_means(store, text):
    out = _say(store, text)
    assert out["action"] == "clarify", out
    assert "mean" in out["message"].lower()


@pytest.mark.parametrize(
    "text",
    [
        "Dinesh bought 500 rupees",
        "Dinesh credit 500",
        "Dinesh udhaar paanch sau",
        "Dinesh bought 5 rupees",
    ],
)
def test_explicit_rupees_still_make_a_draft(store, text):
    out = _say(store, text)
    assert out["action"] == "transaction", out


def test_customer_and_their_household_name_are_one_person_not_an_ambiguity(store):
    client, headers = store
    custs = {c["name"]: c["id"] for c in client.get("/api/v1/customers", headers=headers).json()}
    made = client.post(
        "/api/v1/households",
        headers=headers,
        json={"primary_customer_id": custs["Dinesh"], "household_name": "Dinesh Family"},
    )
    assert made.status_code in (200, 201), made.text
    out = _say(store, "Dinesh paid 300")
    assert out["action"] == "transaction", out
    assert out["customer"] == "Dinesh"


def test_first_name_matching_one_customer_asks_did_you_mean(store):
    client, headers = store
    made = client.post("/api/v1/customers", headers=headers, json={"name": "Kavita Rao"})
    assert made.status_code in (200, 201), made.text
    out = _say(store, "Kavita paid 300")
    assert out["action"] == "clarify"
    assert out["options"] == ["Kavita Rao"]
    assert out["message"].startswith("Did you mean Kavita Rao")


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Dinesh credited 400", "credit"),
        ("Dinesh credits 400", "credit"),
        ("Dinesh borrowed 400", "credit"),
        ("Dinesh repaid 400", "payment"),
        ("Dinesh settled 400", "payment"),
        ("Dinesh deposited 400", "payment"),
        ("Dinesh pays 400", "payment"),
        ("Dinesh paying 400", "payment"),
    ],
)
def test_natural_verb_forms_make_the_right_draft(store, text, kind):
    out = _say(store, text)
    assert out["action"] == "transaction", out
    assert out["kind"] == kind and out["amount"] == 400
