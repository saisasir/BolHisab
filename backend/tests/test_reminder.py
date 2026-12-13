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


def _dues(client, headers, days):
    items = client.get(f"/api/v1/customers/dues?days={days}", headers=headers).json()["items"]
    return {i["name"]: i for i in items}, [i["name"] for i in items]


def test_dues_list_filters_by_days_and_orders_by_amount(owed):
    client, headers, *_ = owed
    made = client.post("/api/v1/customers", headers=headers, json={"name": "Big Debtor"}).json()
    save = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "credit", "customer": "Big Debtor", "customer_id": made["id"],
              "amount": 900, "idempotency_key": "dues-big-debtor"},
    )
    assert save.status_code == 200, save.text
    by_name, order = _dues(client, headers, 0)
    assert by_name["Anil Rao"]["outstanding_paise"] == 68000
    assert by_name["Big Debtor"]["never_paid"] is True
    assert order.index("Big Debtor") < order.index("Anil Rao")
    # both credits are from today, so a 7-day rule does not list them yet
    by_name, _ = _dues(client, headers, 7)
    assert "Anil Rao" not in by_name and "Big Debtor" not in by_name


def test_dues_skips_settled_customers(owed):
    client, headers, anil_id, _ = owed
    assert "Anil Rao" in _dues(client, headers, 0)[0]
    pay = client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"kind": "payment", "customer": "Anil Rao", "customer_id": anil_id,
              "amount": 680, "idempotency_key": "dues-anil-payment"},
    )
    assert pay.status_code == 200, pay.text
    assert "Anil Rao" not in _dues(client, headers, 0)[0]


def test_groq_request_sends_app_user_agent(monkeypatch):
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return b'{"choices":[{"message":{"content":"Anil Rao, Rs 680 baaki hai."}}]}'

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        seen["auth"] = req.get_header("Authorization")
        return _Resp()

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(rs.urllib.request, "urlopen", fake_urlopen)
    assert rs._groq_rewrite("x", "Hindi") == "Anil Rao, Rs 680 baaki hai."
    assert seen == {"ua": "BolHisab/1.0", "auth": "Bearer gsk_test"}


def test_daily_summary_numbers_come_from_the_ledger(owed, monkeypatch):
    from app.services import summary_service as ss

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    client, headers, *_ = owed
    dash = client.get("/api/v1/dashboard", headers=headers).json()
    res = client.post("/api/v1/insights/daily-summary", headers=headers, json={"language": "hi"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["source"] == "template" and body["language"] == "hi"
    assert ss.format_amount(round(dash["total_outstanding"] * 100)) in body["message"]
    assert "Anil Rao" in body["message"]


def test_summary_ai_text_must_keep_every_number_and_name(owed, monkeypatch):
    client, headers, *_ = owed
    sent = {}

    def fake(base, lang, task="x"):
        sent["base"] = base
        return sent.get("reply", base)

    monkeypatch.setattr(rs, "_groq_rewrite", fake)
    plain = client.post("/api/v1/insights/daily-summary", headers=headers, json={}).json()
    assert plain["source"] == "ai"  # unchanged text is safe
    sent["reply"] = sent["base"].replace("680", "690")
    bad = client.post("/api/v1/insights/daily-summary", headers=headers, json={}).json()
    assert bad["source"] == "template" and "680" in bad["message"]


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Rs 10 and Rs 20, Anil", True),
        ("Rs 10 and Rs 25, Anil", False),
        ("Rs 10, Anil", False),
        ("Rs 10 and Rs 20", False),
    ],
)
def test_is_safe_summary(text, ok):
    from app.services import summary_service as ss

    assert ss.is_safe_summary(text, {"10", "20"}, ["Anil"]) is ok


@pytest.mark.parametrize("prefix", ["postgres://", "postgresql://"])
def test_hosted_postgres_urls_use_the_psycopg_driver(monkeypatch, prefix):
    from app.core.config import resolve_database_url

    monkeypatch.setenv("DATABASE_URL", prefix + "user:pw@host/db?sslmode=require")
    assert resolve_database_url() == "postgresql+psycopg://user:pw@host/db?sslmode=require"
