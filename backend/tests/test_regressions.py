"""Regression tests for the command interpreter defects F-01 to F-04.

These tests use only public HTTP endpoints so the same file runs against
commit 05f83ad (expected to fail) and against the fixed branch (expected to pass).
"""


def interpret(client, text):
    return client.post("/api/interpret", json={"text": text})


def test_f01_comma_grouped_amount_is_read_in_full(client):
    # Round 2 reads "1,500" as 1 because it stops at the comma.
    r = interpret(client, "Ramesh credit 1,500")
    assert r.status_code == 200, r.text
    assert r.json()["amount"] == 1500


def test_f02_credit_with_customer_is_not_an_expense(client):
    # Round 2 treats "bought" as an expense keyword, even with a customer named.
    r = interpret(client, "Ramesh bought 500 on credit")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "credit"
    assert body["customer"] == "Ramesh"


def test_f03_customer_added_later_can_be_matched_by_voice(client):
    # Round 2 matches only the five names hard-coded in interpret_command().
    created = client.post(
        "/api/transactions",
        json={"kind": "credit", "customer": "Mohan", "amount": 100, "note": "seed"},
    )
    assert created.status_code == 200, created.text

    r = interpret(client, "Mohan credit 300")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "credit"
    assert body["customer"] == "Mohan"


def test_f04_two_customers_never_silently_resolve_to_the_wrong_one(client):
    # Round 2 silently picks Suresh (first in its hard-coded list) for "Kiran ... Suresh".
    r = interpret(client, "Kiran credit 200 Suresh")
    assert not (r.status_code == 200 and r.json().get("customer") == "Suresh"), r.text
