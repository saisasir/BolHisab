import os
import re
import sqlite3
from datetime import datetime, date
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

default_db = "/tmp/bolhisab.db" if os.getenv("VERCEL") else "/app/data/bolhisab.db"
DB_PATH = os.getenv("DATABASE_PATH", default_db)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

app = FastAPI(title="BolHisab API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                phone TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER,
                kind TEXT NOT NULL,
                amount REAL NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(customer_id) REFERENCES customers(id)
            )
        """)
        count = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
        if count == 0:
            customers = ["Ramesh", "Suresh", "Priya", "Anita", "Kiran"]
            conn.executemany("INSERT INTO customers(name) VALUES(?)", [(n,) for n in customers])
            ids = {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM customers")}
            now = datetime.now().isoformat(timespec="seconds")
            seed = [
                (ids["Ramesh"], "credit", 1200, "Groceries on credit", now),
                (ids["Ramesh"], "payment", 450, "Payment received", now),
                (ids["Suresh"], "credit", 800, "Household items", now),
                (ids["Priya"], "credit", 350, "Snacks and essentials", now),
                (ids["Priya"], "payment", 100, "Part payment", now),
                (ids["Anita"], "credit", 500, "Monthly supplies", now),
                (None, "expense", 650, "Vegetable stock", now),
            ]
            conn.executemany("""
                INSERT INTO transactions(customer_id,kind,amount,note,created_at)
                VALUES(?,?,?,?,?)
            """, seed)

init_db()

class InterpretRequest(BaseModel):
    text: str = Field(min_length=2, max_length=500)

class TransactionCreate(BaseModel):
    customer: Optional[str] = None
    kind: str
    amount: float = Field(gt=0, le=10000000)
    note: str = ""

def customer_rows(conn):
    rows = conn.execute("SELECT id,name,phone FROM customers ORDER BY name").fetchall()
    return [dict(r) for r in rows]

def balance_for(conn, customer_id):
    row = conn.execute("""
        SELECT
          COALESCE(SUM(CASE WHEN kind='credit' THEN amount
                            WHEN kind='payment' THEN -amount ELSE 0 END),0) AS balance
        FROM transactions WHERE customer_id=?
    """, (customer_id,)).fetchone()
    return round(float(row["balance"]), 2)

def find_customer(conn, text):
    names = [r["name"] for r in conn.execute("SELECT name FROM customers")]
    lower = text.lower()
    matches = [n for n in names if re.search(r"\b" + re.escape(n.lower()) + r"\b", lower)]
    return matches[0] if len(matches) == 1 else None

def interpret_command(raw):
    text = raw.strip()
    lower = text.lower()
    if any(k in lower for k in ["summary", "today", "sales report", "how much"]):
        if not re.search(r"\d", lower):
            return {"action": "summary", "message": "I can show today's business summary.", "requires_confirmation": False}
    if any(k in lower for k in ["balance", "owes", "outstanding"]):
        return {"action": "balance", "message": "I will look up the customer balance.", "requires_confirmation": False}
    amount_match = re.search(r"(?:₹|rs\.?|rupees?\s*)?\s*(\d+(?:\.\d{1,2})?)", lower)
    if not amount_match:
        raise ValueError("I couldn't find an amount. Please say an amount, for example: Ramesh credit 500.")
    amount = float(amount_match.group(1))
    customer = None
    for name in ["Ramesh", "Suresh", "Priya", "Anita", "Kiran"]:
        if re.search(r"\b" + name.lower() + r"\b", lower):
            customer = name
            break
    if any(k in lower for k in ["expense", "spent", "purchase", "stock", "bought"]):
        note = re.sub(r"\b(record|add|an?|expense|spent|rupees?|rs\.?)\b", "", text, flags=re.I).strip()
        return {"action":"transaction","kind":"expense","amount":amount,"customer":None,
                "note":note or "Business expense","message":f"Record a business expense of ₹{amount:,.2f}.",
                "requires_confirmation":True}
    if any(k in lower for k in ["paid", "payment", "received", "collected"]):
        if not customer:
            raise ValueError("Please include a customer name, for example: Ramesh paid 300.")
        return {"action":"transaction","kind":"payment","amount":amount,"customer":customer,
                "note":"Payment received","message":f"Record ₹{amount:,.2f} received from {customer}.",
                "requires_confirmation":True}
    if any(k in lower for k in ["credit", "udhaar", "owe", "add to", "sold"]):
        if not customer:
            raise ValueError("Please include a customer name, for example: Add 500 credit to Ramesh.")
        return {"action":"transaction","kind":"credit","amount":amount,"customer":customer,
                "note":"Items sold on credit","message":f"Add ₹{amount:,.2f} credit to {customer}'s account.",
                "requires_confirmation":True}
    raise ValueError("I understood the amount, but not the action. Try 'Ramesh credit 500', 'Ramesh paid 300', or 'Record 250 expense'.")

@app.get("/health")
def health():
    return {"status":"ok","app":"BolHisab"}

@app.get("/api/customers")
def get_customers():
    with db() as conn:
        result = []
        for c in customer_rows(conn):
            result.append({**c, "balance": balance_for(conn, c["id"])})
        return result

@app.get("/api/transactions")
def get_transactions(limit: int = 20):
    with db() as conn:
        rows = conn.execute("""
            SELECT t.*, c.name AS customer_name
            FROM transactions t LEFT JOIN customers c ON c.id=t.customer_id
            ORDER BY t.id DESC LIMIT ?
        """, (min(max(limit,1),100),)).fetchall()
        return [dict(r) for r in rows]

@app.get("/api/dashboard")
def dashboard():
    with db() as conn:
        balances = conn.execute("""
            SELECT COALESCE(SUM(CASE WHEN kind='credit' THEN amount
              WHEN kind='payment' THEN -amount ELSE 0 END),0) AS total
            FROM transactions
        """).fetchone()["total"]
        today = date.today().isoformat()
        row = conn.execute("""
            SELECT
              COALESCE(SUM(CASE WHEN kind='payment' AND substr(created_at,1,10)=? THEN amount ELSE 0 END),0) AS collected,
              COALESCE(SUM(CASE WHEN kind='credit' AND substr(created_at,1,10)=? THEN amount ELSE 0 END),0) AS credit,
              COALESCE(SUM(CASE WHEN kind='expense' AND substr(created_at,1,10)=? THEN amount ELSE 0 END),0) AS expenses
            FROM transactions
        """, (today,today,today)).fetchone()
        return {"total_outstanding":round(float(balances),2),
                "collected_today":round(float(row["collected"]),2),
                "credit_today":round(float(row["credit"]),2),
                "expenses_today":round(float(row["expenses"]),2)}

@app.get("/api/summary")
def summary():
    data = dashboard()
    return {"date":date.today().isoformat(), **data,
            "message":f"Today's collections are {data['collected_today']:.0f} rupees, new credit is {data['credit_today']:.0f} rupees, and expenses are {data['expenses_today']:.0f} rupees."}

@app.post("/api/interpret")
def interpret(req: InterpretRequest):
    try:
        result = interpret_command(req.text)
        with db() as conn:
            if result.get("customer"):
                row = conn.execute("SELECT id FROM customers WHERE lower(name)=lower(?)",
                                   (result["customer"],)).fetchone()
                if row:
                    result["current_balance"] = balance_for(conn, row["id"])
                    if result["kind"] == "credit":
                        result["new_balance"] = round(result["current_balance"] + result["amount"],2)
                    elif result["kind"] == "payment":
                        result["new_balance"] = round(result["current_balance"] - result["amount"],2)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

@app.post("/api/transactions")
def create_transaction(tx: TransactionCreate):
    if tx.kind not in ["credit","payment","expense"]:
        raise HTTPException(status_code=400, detail="Unsupported transaction type.")
    with db() as conn:
        customer_id = None
        if tx.kind in ["credit","payment"]:
            if not tx.customer:
                raise HTTPException(status_code=400, detail="Customer is required.")
            row = conn.execute("SELECT id FROM customers WHERE lower(name)=lower(?)",
                               (tx.customer.strip(),)).fetchone()
            if not row:
                cur = conn.execute("INSERT INTO customers(name) VALUES(?)", (tx.customer.strip().title(),))
                customer_id = cur.lastrowid
            else:
                customer_id = row["id"]
        cur = conn.execute("""
            INSERT INTO transactions(customer_id,kind,amount,note,created_at)
            VALUES(?,?,?,?,?)
        """, (customer_id,tx.kind,tx.amount,tx.note,datetime.now().isoformat(timespec="seconds")))
        new_id = cur.lastrowid
        balance = balance_for(conn, customer_id) if customer_id else None
        return {"id":new_id,"kind":tx.kind,"amount":tx.amount,"customer":tx.customer,
                "balance":balance,"message":"Transaction saved successfully."}
