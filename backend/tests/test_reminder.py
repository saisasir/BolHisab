"""Payment reminder text: exact amounts, template fallback, and AI output validation."""

from __future__ import annotations

import pytest

from app.services import reminder_service as rs


@pytest.fixture
def owed(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Owner",
            "email": "remind@test.in",
            "password": "StrongPassword123",
            "store_name": "Remind Store",
        },
    ).json()
    headers = {
        "Authorization": f"Bearer {reg['access_token']}",
        "X-Store-Id": str(reg["user"]["active_store_id"]),
    }
    made = client.post("/api/v1/customers", headers=headers, json={"name": "Anil Rao"}).json()
    paid = client.post("/api/v1/customers", headers=headers, json={"name": "Paid Up"}).json()
    save = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "kind": "credit",
            "customer": "Anil Rao",
            "customer_id": made["id"],
            "amount": 680,
            "idempotency_key": "remind-1",
        },
    )
    assert save.status_code == 200, save.text
    return client, headers, made["id"], paid["id"]


def _remind(owed, customer_id, language="en"):
    client, headers, *_ = owed
    return client.post(
        f"/api/v1/customers/{customer_id}/reminder", headers=headers, json={"language": language}
    )


@pytest.mark.parametrize("language", ["en", "hi", "te"])
def test_template_reminder_has_exact_name_and_amount(owed, monkeypatch, language):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    res = _remind(owed, owed[2], language)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["source"] == "template" and body["amount_paise"] == 68000
    assert "Anil Rao" in body["message"] and "680" in body["message"]


def test_unknown_language_falls_back_to_english(owed, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert _remind(owed, owed[2], "fr").json()["language"] == "en"


def test_nothing_due_and_unknown_customer(owed):
    assert _remind(owed, owed[3]).status_code == 409
    assert _remind(owed, 99999).status_code == 404


def test_ai_rewrite_used_only_when_it_keeps_the_amount(owed, monkeypatch):
    monkeypatch.setattr(rs, "_groq_rewrite", lambda base, lang: "Anil Rao, Rs 680 baaki hai.")
    assert _remind(owed, owed[2]).json()["source"] == "ai"
    monkeypatch.setattr(rs, "_groq_rewrite", lambda base, lang: "Anil Rao, Rs 600 baaki hai.")
    res = _remind(owed, owed[2]).json()
    assert res["source"] == "template" and "680" in res["message"]


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Anil Rao, Rs 680 pending", True),
        ("Anil Rao, Rs 1,680 pending", False),
        ("Anil Rao, Rs 680 pending since 5 days", False),
        ("Rs 680 pending", False),
    ],
)
def test_is_safe_rewrite(text, ok):
    assert rs.is_safe_rewrite(text, "Anil Rao", "680") is ok


def test_no_key_means_no_network_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert rs._groq_rewrite("x", "Hindi") is None


def test_amount_formatting():
    assert rs.format_amount(68000) == "680"
    assert rs.format_amount(68050) == "680.50"
