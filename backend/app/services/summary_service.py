"""Daily shop summary. Every number comes from the ledger; Groq may only reword it."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app import store
from app.repositories import ledger_repo
from app.services import inventory_service, reminder_service
from app.services.reminder_service import LANGUAGE_NAMES, format_amount

LINES = {
    "en": {
        "today": "Today you collected Rs {collected} and gave Rs {credit} on credit.",
        "pending": "Total pending: Rs {outstanding}.",
        "dues": "Most owed: {dues}.",
        "stock": "Low stock: {stock}.",
    },
    "hi": {
        "today": "आज आपने ₹{collected} वसूले और ₹{credit} उधार दिए।",
        "pending": "कुल बकाया: ₹{outstanding}।",
        "dues": "सबसे ज़्यादा बकाया: {dues}।",
        "stock": "कम स्टॉक: {stock}।",
    },
    "te": {
        "today": "ఈ రోజు మీరు ₹{collected} వసూలు చేశారు, ₹{credit} అప్పు ఇచ్చారు.",
        "pending": "మొత్తం బాకీ: ₹{outstanding}.",
        "dues": "ఎక్కువ బాకీ: {dues}.",
        "stock": "తక్కువ స్టాక్: {stock}.",
    },
}


def gather_facts(db: Session, store_id: int) -> dict[str, Any]:
    totals = ledger_repo.dashboard_paise(db, store_id, store.today_ist())
    dues = reminder_service.list_due(db, store_id=store_id, today=store.today_ist(), days=0)
    stock = inventory_service.inventory_overview(db, store_id=store_id)
    return {
        "collected": totals["collected_today"],
        "credit": totals["credit_today"],
        "outstanding": totals["total_outstanding"],
        "dues": [(i["name"], i["outstanding_paise"]) for i in dues["items"][:3]],
        "stock": [p["name"] for p in stock["low_stock_products"][:3]],
    }


def render(facts: dict[str, Any], lang: str) -> tuple[str, set[str], list[str]]:
    """Template text plus the numbers and names it must keep if reworded."""
    t = LINES[lang]
    parts = [
        t["today"].format(
            collected=format_amount(facts["collected"]), credit=format_amount(facts["credit"])
        ),
        t["pending"].format(outstanding=format_amount(facts["outstanding"])),
    ]
    numbers = {format_amount(facts[k]) for k in ("collected", "credit", "outstanding")}
    names: list[str] = []
    if facts["dues"]:
        parts.append(
            t["dues"].format(
                dues=", ".join(f"{n} ₹{format_amount(p)}" for n, p in facts["dues"])
            )
        )
        numbers |= {format_amount(p) for _, p in facts["dues"]}
        names += [n for n, _ in facts["dues"]]
    if facts["stock"]:
        parts.append(t["stock"].format(stock=", ".join(facts["stock"])))
        names += facts["stock"]
    return " ".join(parts), numbers, names


def is_safe_summary(text: str, numbers: set[str], names: list[str]) -> bool:
    found = {n.replace(",", "") for n in reminder_service._NUMBER.findall(text)}
    return found == numbers and all(n in text for n in names)


def daily_summary(db: Session, *, store_id: int, language: str = "en") -> dict[str, Any]:
    lang = language if language in LINES else "en"
    facts = gather_facts(db, store_id)
    message, numbers, names = render(facts, lang)
    source = "template"
    reworded = reminder_service._groq_rewrite(message, LANGUAGE_NAMES[lang], "daily shop summary")
    if reworded and is_safe_summary(reworded, numbers, names):
        message, source = reworded, "ai"
    return {"message": message, "language": lang, "source": source}
