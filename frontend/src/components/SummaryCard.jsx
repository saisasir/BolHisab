import React, { useState } from "react";
import { getDailySummary } from "../api";

export default function SummaryCard() {
  const [language, setLanguage] = useState("en");
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");

  async function write() {
    setError("");
    try {
      setSummary(await getDailySummary(language));
    } catch (err) {
      setSummary(null);
      setError(err?.message || "Could not write the summary.");
    }
  }

  return (
    <section className="panel" data-testid="summary-card" style={{ marginBottom: 16 }}>
      <div className="panel-heading">
        <div>
          <h3>Today in your shop</h3>
          <p>A short summary of collections, credit, who owes most, and low stock.</p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <select
            aria-label="Summary language"
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
          >
            <option value="en">English</option>
            <option value="hi">Hindi</option>
            <option value="te">Telugu</option>
          </select>
          <button type="button" className="secondary-btn" onClick={write}>
            Write summary
          </button>
        </div>
      </div>
      {error ? <small role="alert">{error}</small> : null}
      {summary ? (
        <div>
          <p data-testid="summary-text">{summary.message}</p>
          <small>
            {summary.source === "ai" ? "Worded by AI" : "Standard summary"}; every number comes
            from your ledger.
          </small>
        </div>
      ) : null}
    </section>
  );
}
