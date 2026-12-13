import React, { useState } from "react";
import { getCustomerReminder } from "../api";

function whatsappUrl(phone, text) {
  const digits = String(phone || "").replace(/\D/g, "");
  if (digits.length < 10) return "";
  const full = digits.length === 10 ? `91${digits}` : digits;
  return `https://wa.me/${full}?text=${encodeURIComponent(text)}`;
}

export default function ReminderBox({ customerId }) {
  const [language, setLanguage] = useState("en");
  const [reminder, setReminder] = useState(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  async function write() {
    setError("");
    setCopied(false);
    try {
      setReminder(await getCustomerReminder(customerId, language));
    } catch (err) {
      setReminder(null);
      setError(err?.message || "Could not write the reminder.");
    }
  }

  async function copy() {
    await navigator.clipboard.writeText(reminder.message);
    setCopied(true);
  }

  const wa = reminder ? whatsappUrl(reminder.phone, reminder.message) : "";

  return (
    <div className="subcard" data-testid="reminder-box">
      <h4>Payment reminder</h4>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <select
          aria-label="Reminder language"
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
        >
          <option value="en">English</option>
          <option value="hi">Hindi</option>
          <option value="te">Telugu</option>
        </select>
        <button type="button" className="secondary-btn" onClick={write}>
          Write reminder
        </button>
      </div>
      {error ? <small role="alert">{error}</small> : null}
      {reminder ? (
        <div style={{ marginTop: 10 }}>
          <p data-testid="reminder-text">{reminder.message}</p>
          <small>
            {reminder.source === "ai" ? "Worded by AI" : "Standard message"}; the amount comes
            from your ledger. Check it before you send.
          </small>
          <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
            <button type="button" className="secondary-btn" onClick={copy}>
              {copied ? "Copied" : "Copy"}
            </button>
            {wa ? (
              <a
                className="secondary-btn"
                style={{ background: "var(--emerald)", color: "var(--white)" }}
                href={wa}
                target="_blank"
                rel="noreferrer"
              >
                Open in WhatsApp
              </a>
            ) : (
              <small>
                {reminder.phone
                  ? "The saved phone number looks too short. It needs 10 digits."
                  : "Add a phone number to open WhatsApp."}
              </small>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
