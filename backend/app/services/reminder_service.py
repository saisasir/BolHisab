"""Polite payment-reminder text for a customer.

The amount and name always come from the ledger. An optional Groq call may reword the
message, but its output is used only if it keeps the exact amount and adds no other
number. On any failure (no key, timeout, bad output) the fixed template is returned.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.repositories import customer_repo
from app.services import ledger_service
from app.services.ledger_service import CustomerNotFound

TEMPLATES = {
    "en": "Hello {name}, your balance of Rs {amt} is pending at our shop. "
    "Please pay when you can. Thank you.",
    "hi": "नमस्ते {name}, आपका ₹{amt} बकाया है। कृपया सुविधा से चुका दें। धन्यवाद।",
    "te": "నమస్తే {name}, మీ ₹{amt} బాకీ ఉంది. దయచేసి వీలైనప్పుడు చెల్లించండి. ధన్యవాదాలు.",
}
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "te": "Telugu"}
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


class NothingDue(Exception):
    """The customer has no outstanding balance to remind about."""


def format_amount(paise: int) -> str:
    return str(paise // 100) if paise % 100 == 0 else f"{paise / 100:.2f}"


def is_safe_rewrite(text: str, name: str, amt: str) -> bool:
    """Accept only text that keeps the name and amount and adds no other number."""
    numbers = {n.replace(",", "") for n in _NUMBER.findall(text)}
    return name in text and numbers == {amt}


REMINDER_TASK = "payment reminder"


def _groq_rewrite(base: str, language: str, task: str = REMINDER_TASK) -> str | None:
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        return None
    body = {
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        "temperature": 0.3,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"Rewrite this shop {task} in polite, natural {language}. "
                    "Keep every name and every amount exactly as written. "
                    "Do not add, remove or change any number. Keep it short. "
                    "Reply with the message only."
                ),
            },
            {"role": "user", "content": base},
        ],
    }
    req = urllib.request.Request(
        GROQ_URL,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "BolHisab/1.0",  # Groq's firewall rejects the default urllib agent
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:  # noqa: S310 - fixed https URL
            data = json.load(resp)
        return str(data["choices"][0]["message"]["content"]).strip()
    except Exception:  # any failure falls back to the template
        return None


def build_reminder(
    db: Session, *, store_id: int, customer_id: int, language: str = "en"
) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))
    net = customer_repo.balance_paise_for(db, store_id, cust.id)
    due = ledger_service.balance_breakdown(net)["outstanding_paise"]
    if due <= 0:
        raise NothingDue(cust.name)
    lang = language if language in TEMPLATES else "en"
    amt = format_amount(due)
    message = TEMPLATES[lang].format(name=cust.name, amt=amt)
    source = "template"
    reworded = _groq_rewrite(message, LANGUAGE_NAMES[lang])
    if reworded and is_safe_rewrite(reworded, cust.name, amt):
        message, source = reworded, "ai"
    return {
        "message": message,
        "language": lang,
        "source": source,
        "amount_paise": due,
        "customer_name": cust.name,
        "phone": cust.phone,
    }


def list_due(db: Session, *, store_id: int, today: date, days: int = 7) -> dict[str, Any]:
    """Customers owing money with no payment for `days` days (never paid: since first credit)."""
    dates = customer_repo.last_payment_and_first_credit(db, store_id)
    items = []
    for c in customer_repo.list_customers_with_balances(db, store_id):
        owed = c["balance_paise"]
        last_pay, first_credit = dates.get(c["id"], (None, None))
        since = last_pay or first_credit
        if owed <= 0 or since is None:
            continue
        waited = (today - date.fromisoformat(since[:10])).days
        if waited < days:
            continue
        items.append(
            {
                "customer_id": c["id"],
                "name": c["name"],
                "phone": c["phone"],
                "outstanding_paise": owed,
                "days_since": waited,
                "never_paid": last_pay is None,
            }
        )
    items.sort(key=lambda i: (-i["outstanding_paise"], i["name"]))
    return {"days": days, "items": items, "total_paise": sum(i["outstanding_paise"] for i in items)}
