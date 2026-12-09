"""Example tests for the edge cases in Requirement 14.3 and the route behaviour around them."""

from datetime import timedelta

import pytest

from app import main, store
from app.security import WriteRateLimiter


def assert_readable_detail(response, status: int) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert isinstance(body["detail"], str), body
    assert "Traceback" not in body["detail"]


# ---------------------------------------------------------------------------
# 10.1 Edge cases (required)
# ---------------------------------------------------------------------------


def test_empty_text_is_rejected_with_readable_detail(client):
    assert_readable_detail(client.post("/api/interpret", json={"text": ""}), 422)


def test_text_over_500_characters_is_rejected(client):
    assert_readable_detail(client.post("/api/interpret", json={"text": "a" * 501}), 422)


def test_missing_amount_asks_for_one(client):
    body = client.post("/api/interpret", json={"text": "Ramesh credit"}).json()
    assert body["action"] == "clarify"
    assert "amount" in body["message"].lower()


def test_transaction_naming_two_customers_is_clarified(client):
    response = client.post("/api/interpret", json={"text": "Kiran credit 200 Suresh"})
    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "clarify"
    assert body["options"] == ["Kiran", "Suresh"]
    assert "customer" not in body


def test_balance_query_naming_two_customers_returns_both_in_order(client):
    response = client.post("/api/interpret", json={"text": "Suresh and Ramesh balance"})
    body = response.json()
    assert body["action"] == "balance"
    assert [c["name"] for c in body["customers"]] == ["Suresh", "Ramesh"]


def test_invalid_kind_is_rejected(client):
    response = client.post(
        "/api/transactions", json={"kind": "refund", "customer": "Ramesh", "amount": "5"}
    )
    assert_readable_detail(response, 422)


def test_customer_name_over_60_characters_is_rejected(client):
    response = client.post(
        "/api/transactions",
        json={"kind": "credit", "customer": "A" * 61, "amount": "5"},
    )
    assert_readable_detail(response, 422)
    assert "customer" in response.json()["detail"]


def test_note_over_200_characters_is_rejected(client):
    response = client.post(
        "/api/transactions",
        json={"kind": "credit", "customer": "Ramesh", "amount": "5", "note": "n" * 201},
    )
    assert_readable_detail(response, 422)


def test_expense_with_customer_is_rejected(client):
    response = client.post(
        "/api/transactions", json={"kind": "expense", "customer": "Ramesh", "amount": "5"}
    )
    assert_readable_detail(response, 422)


def test_credit_without_customer_is_rejected(client):
    response = client.post("/api/transactions", json={"kind": "credit", "amount": "5"})
    assert_readable_detail(response, 422)


# ---------------------------------------------------------------------------
# 10.2 Route, status-code and rate-limit examples (optional)
# ---------------------------------------------------------------------------


def test_health_reports_persistent_storage_by_default(client):
    body = client.get("/health").json()
    assert body == {"status": "ok", "app": "BolHisab", "storage_mode": "persistent"}


def test_cors_is_off_by_default(client):
    response = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in response.headers}


def test_undo_unknown_transaction_is_404(client):
    response = client.delete("/api/transactions/999999")
    assert_readable_detail(response, 404)


def test_undo_after_window_is_409(client, monkeypatch):
    saved = client.post(
        "/api/transactions", json={"kind": "credit", "customer": "Ramesh", "amount": "40"}
    ).json()
    later = store.now_ist() + timedelta(seconds=31)
    monkeypatch.setattr(store, "now_ist", lambda: later)
    response = client.delete(f"/api/transactions/{saved['id']}")
    assert_readable_detail(response, 409)
    assert response.json()["detail"] == "The 30-second undo window has passed."


def test_undo_within_window_succeeds_and_second_undo_is_404(client):
    saved = client.post(
        "/api/transactions", json={"kind": "credit", "customer": "Ramesh", "amount": "40"}
    ).json()
    first = client.delete(f"/api/transactions/{saved['id']}")
    assert first.status_code == 200
    assert first.json()["deleted_id"] == saved["id"]
    assert_readable_detail(client.delete(f"/api/transactions/{saved['id']}"), 404)


def test_same_key_with_different_payload_is_409(client):
    body = {
        "kind": "credit",
        "customer": "Ramesh",
        "amount": "10",
        "idempotency_key": "example-key-1",
    }
    assert client.post("/api/transactions", json=body).status_code == 200
    response = client.post("/api/transactions", json={**body, "amount": "11"})
    assert_readable_detail(response, 409)


def test_rate_limit_allows_60_writes_and_rejects_the_61st_until_the_window_resets(client):
    now = [0.0]
    main.app.state.rate_limiter = WriteRateLimiter(limit=60, window_s=60, clock=lambda: now[0])

    for _ in range(60):
        assert client.post("/api/interpret", json={"text": "hello"}).status_code == 200

    blocked = client.post("/api/interpret", json={"text": "hello"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert_readable_detail(blocked, 429)

    now[0] = 60.0
    assert client.post("/api/interpret", json={"text": "hello"}).status_code == 200


def test_reads_are_not_rate_limited(client):
    main.app.state.rate_limiter = WriteRateLimiter(limit=1, window_s=60)
    for _ in range(5):
        assert client.get("/api/customers").status_code == 200


def test_unhandled_error_returns_generic_500_without_internals(client, monkeypatch):
    from fastapi.testclient import TestClient

    def broken(conn):
        raise RuntimeError("SELECT secret FROM /tmp/internal.db")

    monkeypatch.setattr(store, "known_customer_names", broken)
    safe_client = TestClient(main.app, raise_server_exceptions=False)
    response = safe_client.post("/api/interpret", json={"text": "Ramesh credit 5"})
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Something went wrong on the server. Please try again."
    }
    assert "SELECT" not in response.text
    assert "/tmp" not in response.text


def test_validation_error_detail_is_one_string(client):
    response = client.post("/api/interpret", json={"text": 5})
    assert_readable_detail(response, 422)
    assert "text" in response.json()["detail"]


@pytest.mark.parametrize("path", ["/api/customers", "/api/dashboard", "/api/summary"])
def test_round2_read_routes_still_exist(client, path):
    assert client.get(path).status_code == 200
