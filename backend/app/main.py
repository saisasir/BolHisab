"""BolHisab FastAPI application.

Routes delegate to ``store`` (database), ``interpreter`` (command parsing) and
``security`` (CORS and write rate limiting). The database is opened per request
and nothing touches the database at import time.
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from app import store
from app.interpreter import (
    BalanceQuery,
    Clarify,
    Draft,
    RangeError,
    SummaryQuery,
    interpret,
    valid_customer_name,
)
from app.security import install_security

logger = logging.getLogger("bolhisab")

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
GENERIC_SERVER_ERROR = "Something went wrong on the server. Please try again."

app = FastAPI(title="BolHisab API", version="1.0.0")
install_security(app)


class InterpretRequest(BaseModel):
    text: str = Field(min_length=2, max_length=500)


class TransactionCreate(BaseModel):
    kind: Literal["credit", "payment", "expense"]
    amount: Decimal = Field(gt=0, le=10000000)
    customer: str | None = None
    note: str = Field(default="", max_length=200)
    idempotency_key: str | None = None

    @field_validator("customer")
    @classmethod
    def _check_customer(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not valid_customer_name(stripped):
            raise ValueError(
                "Customer name must be 1 to 60 letters, digits, spaces, '.', apostrophe or hyphen."
            )
        return stripped

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 letters, digits or hyphens.")
        return value

    @model_validator(mode="after")
    def _check_kind_and_customer(self) -> TransactionCreate:
        if self.kind == "expense" and self.customer:
            raise ValueError("An expense cannot have a customer.")
        if self.kind in ("credit", "payment") and not self.customer:
            raise ValueError("A credit or payment needs a customer name.")
        return self


# ---------------------------------------------------------------------------
# Error responses: every error body has one readable "detail" string.
# ---------------------------------------------------------------------------


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    messages: list[str] = []
    for err in exc.errors():
        message = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        field_parts = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
        messages.append(f"{field_parts[-1]}: {message}" if field_parts else message)
    detail = "; ".join(dict.fromkeys(messages)) or "The request is not valid."
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": GENERIC_SERVER_ERROR})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _customer_id(conn: Any, name: str) -> int | None:
    row = conn.execute("SELECT id FROM customers WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
    return int(row["id"]) if row is not None else None


def _balance_by_name(conn: Any, name: str) -> Decimal:
    customer_id = _customer_id(conn, name)
    return store.balance_for(conn, customer_id) if customer_id is not None else Decimal("0.00")


def _summary_payload(conn: Any) -> dict[str, Any]:
    today = store.today_ist()
    data = {k: float(v) for k, v in store.dashboard(conn, today).items()}
    message = (
        f"Today's collections are {data['collected_today']:.0f} rupees, "
        f"new credit is {data['credit_today']:.0f} rupees, "
        f"and expenses are {data['expenses_today']:.0f} rupees."
    )
    return {"date": today.isoformat(), **data, "message": message}


def _draft_message(draft: Draft) -> str:
    amount = f"₹{draft.amount:,.2f}"
    if draft.kind == "expense":
        return f"Record a business expense of {amount}."
    if draft.kind == "payment":
        return f"Record {amount} received from {draft.customer}."
    return f"Add {amount} credit to {draft.customer}'s account."


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "app": "BolHisab",
        "storage_mode": store.storage_mode(store.resolve_db_path()),
    }


@app.get("/api/customers")
def get_customers() -> list[dict[str, Any]]:
    with store.connect() as conn:
        return [
            {
                "id": c["id"],
                "name": c["name"],
                "phone": c["phone"],
                "balance": float(c["balance"]),
            }
            for c in store.list_customers(conn)
        ]


@app.get("/api/transactions")
def get_transactions(limit: int = 20) -> list[dict[str, Any]]:
    with store.connect() as conn:
        return store.recent_transactions(conn, min(max(limit, 1), 100))


@app.get("/api/dashboard")
def dashboard() -> dict[str, float]:
    with store.connect() as conn:
        return {k: float(v) for k, v in store.dashboard(conn, store.today_ist()).items()}


@app.get("/api/summary")
def summary() -> dict[str, Any]:
    with store.connect() as conn:
        return _summary_payload(conn)


@app.post("/api/interpret")
def interpret_command(req: InterpretRequest) -> dict[str, Any]:
    with store.connect() as conn:
        known = store.known_customer_names(conn)
        result = interpret(req.text, known, store.today_ist())

        if isinstance(result, Draft):
            payload: dict[str, Any] = {
                "action": "transaction",
                "kind": result.kind,
                "amount": float(result.amount),
                "customer": result.customer,
                "customer_is_new": result.customer_is_new,
                "note": result.note,
                "message": _draft_message(result),
                "requires_confirmation": True,
                "transcript": req.text,
            }
            if result.customer and not result.customer_is_new:
                current = _balance_by_name(conn, result.customer)
                payload["current_balance"] = float(current)
                if result.kind == "credit":
                    payload["new_balance"] = float(current + result.amount)
                elif result.kind == "payment":
                    payload["new_balance"] = float(current - result.amount)
            return payload

        if isinstance(result, BalanceQuery):
            return {
                "action": "balance",
                "customers": [
                    {"name": name, "balance": float(_balance_by_name(conn, name))}
                    for name in result.customers
                ],
            }

        if isinstance(result, SummaryQuery):
            return {"action": "summary", **_summary_payload(conn)}

        if isinstance(result, RangeError):
            raise HTTPException(status_code=422, detail=result.message)

        assert isinstance(result, Clarify)
        return {
            "action": "clarify",
            "message": result.message,
            "options": result.options,
        }


@app.post("/api/transactions")
def create_transaction(tx: TransactionCreate) -> dict[str, Any]:
    amount = store.normalise_amount(tx.amount)
    request = store.SaveRequest(kind=tx.kind, amount=amount, customer=tx.customer, note=tx.note)
    digest = store.payload_hash(tx.kind, tx.customer, amount, tx.note)
    try:
        with store.connect() as conn:
            saved = store.save_transaction(
                conn, request, tx.idempotency_key, digest, store.now_ist()
            )
    except store.IdempotencyConflict:
        raise HTTPException(
            status_code=409,
            detail="This save key was already used for a different entry. "
            "Refresh the list and try again.",
        ) from None
    except store.KeyAlreadyUndone:
        raise HTTPException(
            status_code=409,
            detail="This entry was already undone. Refresh the list before saving again.",
        ) from None

    return {
        "id": saved.transaction_id,
        "kind": saved.kind,
        "amount": float(saved.amount),
        "customer": saved.customer,
        "balance": float(saved.balance) if saved.balance is not None else None,
        "message": "This entry was already saved." if saved.replayed
        else "Transaction saved successfully.",
        "created_at": saved.created_at,
        "replayed": saved.replayed,
    }


@app.delete("/api/transactions/{transaction_id}")
def undo_transaction(transaction_id: int) -> dict[str, Any]:
    try:
        with store.connect() as conn:
            undone = store.undo_transaction(conn, transaction_id, store.now_ist())
    except store.TransactionNotFound:
        raise HTTPException(status_code=404, detail="That transaction no longer exists.") from None
    except store.UndoWindowExpired:
        raise HTTPException(
            status_code=409, detail="The 30-second undo window has passed."
        ) from None
    return {
        "deleted_id": undone.deleted_id,
        "customer": undone.customer,
        "balance": float(undone.balance) if undone.balance is not None else None,
    }
