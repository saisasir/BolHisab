"""Ledger property tests: Properties 9, 10 and 11.

Each generated example runs against its own temporary database through the real
HTTP routes. The expected balances are computed in Python from the raw rows, so
they do not depend on the SQL aggregation under test.
"""

from __future__ import annotations

import os
import string
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app import store
from app.security import WriteRateLimiter

POOL = ["Ramesh", "Suresh", "Priya", "Anita", "Kiran", "Mohan"]
CENT = Decimal("0.01")


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


@contextmanager
def isolated_client(directory: str) -> Iterator[tuple[TestClient, str]]:
    from app import main

    path = str(Path(directory) / "ledger.db")
    saved = {k: os.environ.get(k) for k in ("DATABASE_PATH", "VERCEL")}
    os.environ["DATABASE_PATH"] = path
    os.environ.pop("VERCEL", None)
    main.app.state.rate_limiter = WriteRateLimiter(limit=10**6)
    try:
        with TestClient(main.app) as client:
            yield client, path
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def raw_balances(path: str) -> dict[str, Decimal]:
    """Credits minus payments per customer, summed in Python from every row."""
    with store.connect(path) as conn:
        names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM customers")}
        balances = {name: Decimal("0") for name in names.values()}
        rows = conn.execute(
            "SELECT customer_id, kind, amount FROM transactions WHERE customer_id IS NOT NULL"
        ).fetchall()
        for row in rows:
            amount = Decimal(str(row["amount"]))
            name = names[row["customer_id"]]
            if row["kind"] == "credit":
                balances[name] += amount
            elif row["kind"] == "payment":
                balances[name] -= amount
    return balances


def assert_ledger_invariant(client: TestClient, path: str) -> None:
    expected = raw_balances(path)
    api_customers = client.get("/api/customers").json()
    api = {c["name"]: Decimal(str(c["balance"])).quantize(CENT) for c in api_customers}
    assert set(api) == set(expected)
    for name, balance in expected.items():
        assert api[name] == balance.quantize(CENT), f"{name}: {api[name]} != {balance}"
    dashboard = client.get("/api/dashboard").json()
    total = sum(expected.values(), Decimal("0")).quantize(CENT)
    assert Decimal(str(dashboard["total_outstanding"])).quantize(CENT) == total


# Feature: round3-stabilisation-core-feature,
# Property 9: Balance query returns the named set with ledger sums
@settings(max_examples=100, deadline=None)
@given(
    ops=st.lists(
        st.tuples(
            st.sampled_from(POOL),
            st.sampled_from(["credit", "payment"]),
            st.integers(min_value=1, max_value=500_000),
        ),
        max_size=12,
    ),
    named=st.lists(st.sampled_from(POOL), min_size=1, max_size=3, unique=True),
)
def test_property_9_balance_query_returns_named_set_with_ledger_sums(
    ops: list[tuple[str, str, int]], named: list[str]
) -> None:
    with TemporaryDirectory() as directory, isolated_client(directory) as (client, path):
        for name, kind, cents in ops:
            response = client.post(
                "/api/transactions",
                json={"kind": kind, "customer": name, "amount": money(cents)},
            )
            assert response.status_code == 200, response.text

        text = " and ".join(f"{name} balance" for name in named)
        response = client.post("/api/interpret", json={"text": text})
        assert response.status_code == 200, response.text
        body = response.json()

        known = set(raw_balances(path))
        expected_names = [name for name in named if name in known]
        if not expected_names:
            assert body["action"] == "clarify"
            return

        assert body["action"] == "balance"
        assert [c["name"] for c in body["customers"]] == expected_names
        balances = raw_balances(path)
        for entry in body["customers"]:
            assert Decimal(str(entry["balance"])).quantize(CENT) == balances[
                entry["name"]
            ].quantize(CENT)


# Feature: round3-stabilisation-core-feature, Property 10: Ledger invariant across save and undo
STEP = st.one_of(
    st.tuples(
        st.just("save"),
        st.sampled_from(["credit", "payment", "expense"]),
        st.sampled_from(POOL),
        st.integers(min_value=1, max_value=500_000),
    ),
    st.tuples(st.just("undo"), st.integers(min_value=0, max_value=50), st.just(""), st.just(0)),
)


@settings(max_examples=100, deadline=None)
@given(steps=st.lists(STEP, min_size=1, max_size=15))
def test_property_10_ledger_invariant_across_save_and_undo(steps: list[tuple[Any, ...]]) -> None:
    with TemporaryDirectory() as directory, isolated_client(directory) as (client, path):
        saved_ids: list[int] = []
        for action, first, name, cents in steps:
            if action == "save":
                body: dict[str, Any] = {"kind": first, "amount": money(cents), "note": "p10"}
                if first != "expense":
                    body["customer"] = name
                response = client.post("/api/transactions", json=body)
                assert response.status_code == 200, response.text
                saved_ids.append(response.json()["id"])
            elif saved_ids:
                transaction_id = saved_ids.pop(first % len(saved_ids))
                response = client.delete(f"/api/transactions/{transaction_id}")
                assert response.status_code == 200, response.text
            assert_ledger_invariant(client, path)


# Feature: round3-stabilisation-core-feature,
# Property 11: Repeated saves with one key store one transaction
@settings(max_examples=100, deadline=None)
@given(
    kind=st.sampled_from(["credit", "payment", "expense"]),
    name=st.sampled_from(POOL),
    cents=st.integers(min_value=1, max_value=500_000),
    other_cents=st.integers(min_value=1, max_value=500_000),
    repeats=st.integers(min_value=1, max_value=5),
    key=st.text(alphabet=string.ascii_letters + string.digits, min_size=8, max_size=32),
)
def test_property_11_repeated_saves_with_one_key_store_one_transaction(
    kind: str, name: str, cents: int, other_cents: int, repeats: int, key: str
) -> None:
    note = f"p11-{key}"
    body: dict[str, Any] = {
        "kind": kind,
        "amount": money(cents),
        "note": note,
        "idempotency_key": key,
    }
    if kind != "expense":
        body["customer"] = name

    with TemporaryDirectory() as directory, isolated_client(directory) as (client, path):
        responses = [client.post("/api/transactions", json=body) for _ in range(repeats)]
        for response in responses:
            assert response.status_code == 200, response.text
        ids = {response.json()["id"] for response in responses}
        assert len(ids) == 1
        assert responses[0].json()["replayed"] is False
        assert all(r.json()["replayed"] is True for r in responses[1:])

        with store.connect(path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE note = ?", (note,)
            ).fetchone()[0]
        assert count == 1

        changed = {**body, "amount": money(other_cents), "note": note + "-changed"}
        conflict = client.post("/api/transactions", json=changed)
        assert conflict.status_code == 409, conflict.text
        with store.connect(path) as conn:
            count_after = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE note LIKE ?", (f"{note}%",)
            ).fetchone()[0]
        assert count_after == 1
