import React, { useEffect, useState } from "react";
import { getCustomersDue } from "../api";
import ReminderBox from "./ReminderBox";

export default function DuesCard({ money, refreshKey }) {
  const [days, setDays] = useState(7);
  const [dues, setDues] = useState(null);
  const [open, setOpen] = useState(null);

  useEffect(() => {
    let live = true;
    Promise.resolve()
      .then(() => getCustomersDue(days))
      .then((d) => live && setDues(d))
      .catch(() => live && setDues(null));
    return () => {
      live = false;
    };
  }, [days, refreshKey]);

  if (!dues || !Array.isArray(dues.items)) return null;

  return (
    <section className="panel" data-testid="dues-card" style={{ marginBottom: 16 }}>
      <div className="panel-heading">
        <div>
          <h3>Payments due</h3>
          <p>
            {dues.items.length === 0
              ? "Nobody is overdue for this period."
              : `${dues.items.length} customers owe ${money(dues.total_paise / 100)} in total.`}
          </p>
        </div>
        <select
          aria-label="Not paid for"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          <option value={7}>No payment in 7+ days</option>
          <option value={3}>No payment in 3+ days</option>
          <option value={0}>Everyone who owes</option>
        </select>
      </div>
      {dues.items.slice(0, 8).map((item) => (
        <div key={item.customer_id} style={{ marginBottom: 8 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
            <span>
              <b>{item.name}</b> owes {money(item.outstanding_paise / 100)}
              <small>
                {" "}
                · {item.never_paid ? "never paid, credit given" : "last paid"}{" "}
                {item.days_since === 0 ? "today" : `${item.days_since} days ago`}
              </small>
            </span>
            <button
              type="button"
              className="secondary-btn"
              onClick={() => setOpen(open === item.customer_id ? null : item.customer_id)}
            >
              {open === item.customer_id ? "Close" : "Remind"}
            </button>
          </div>
          {open === item.customer_id ? <ReminderBox customerId={item.customer_id} /> : null}
        </div>
      ))}
    </section>
  );
}
