import React, { useState } from "react";
import { useTranslation } from "react-i18next";
import { formatDateIST, formatTimeIST } from "../i18n/locales";

const TYPE_LABELS = {
  credit: "Credit purchase",
  payment: "Payment received",
  expense: "Expense",
  credit_reversal: "Credit reversal",
  payment_reversal: "Payment reversal",
  expense_reversal: "Expense reversal",
  adjustment: "Adjustment",
};

export default function StatementView({
  statement,
  loading,
  money,
  locale,
  onFilterChange,
}) {
  const { t } = useTranslation(["customers", "common"]);
  const [startDate, setStartDate] = useState(statement?.start_date || "");
  const [endDate, setEndDate] = useState(statement?.end_date || "");

  function handleApply(e) {
    e.preventDefault();
    onFilterChange({ startDate, endDate });
  }

  function handleReset() {
    setStartDate("");
    setEndDate("");
    onFilterChange({ startDate: "", endDate: "" });
  }

  if (loading && !statement) {
    return <p className="empty-state">{t("common:loading")}</p>;
  }
  if (!statement) return null;

  const entries = Array.isArray(statement.entries) ? statement.entries : [];
  const advanceAmount = Number(statement.advance || 0);
  const outstandingAmount = Number(statement.outstanding || 0);

  return (
    <div className="statement-panel" data-testid="statement-panel">
      <div className="statement-header">
        <h4>{t("customers:statementTitle")}</h4>
        <form className="statement-filters" onSubmit={handleApply}>
          <label>
            <small>{t("customers:startDate")}</small>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              aria-label={t("customers:startDate")}
            />
          </label>
          <label>
            <small>{t("customers:endDate")}</small>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              aria-label={t("customers:endDate")}
            />
          </label>
          <button type="submit" className="secondary-btn">
            {t("customers:applyFilter")}
          </button>
          {(startDate || endDate) && (
            <button type="button" className="text-button" onClick={handleReset}>
              {t("customers:clearFilter")}
            </button>
          )}
        </form>
      </div>

      <div className="statement-summary-grid">
        <div className="summary-tile">
          <small>
            {Number(statement.opening_balance || 0) < 0
              ? `${t("customers:openingBalance")} (${t("customers:advanceCredit")})`
              : t("customers:openingBalance")}
          </small>
          <strong className={Number(statement.opening_balance || 0) < 0 ? "paid" : ""}>
            {money(Math.abs(statement.opening_balance || 0))}
          </strong>
        </div>
        <div className="summary-tile">
          <small>{t("customers:purchasesTotal")}</small>
          <strong className="due">{money(statement.total_purchases || 0)}</strong>
        </div>
        <div className="summary-tile">
          <small>{t("customers:paymentsTotal")}</small>
          <strong className="paid">{money(statement.total_payments || 0)}</strong>
        </div>
        <div className="summary-tile">
          <small>
            {advanceAmount > 0
              ? t("customers:advanceCredit")
              : t("customers:closingBalance")}
          </small>
          <strong className={advanceAmount > 0 ? "paid" : outstandingAmount > 0 ? "due" : ""}>
            {advanceAmount > 0 ? money(advanceAmount) : money(statement.closing_balance || 0)}
          </strong>
        </div>
      </div>

      {entries.length === 0 ? (
        <p className="empty-state">No statement entries in this period.</p>
      ) : (
        <div className="statement-table-wrap">
          <table className="statement-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Ref</th>
                <th>Type</th>
                <th>Actor / Member</th>
                <th>Description</th>
                <th>Amount</th>
                <th>Running Balance</th>
                <th>Recorded By</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => {
                const actorLabel = entry.purchased_by_name
                  ? `Buyer: ${entry.purchased_by_name}`
                  : entry.paid_by_name
                    ? `Payer: ${entry.paid_by_name}`
                    : entry.customer_name || "-";
                const isPaymentSide = entry.signed_amount_paise < 0;
                return (
                  <tr key={entry.id} className={entry.is_reversed ? "row-reversed" : ""}>
                    <td>
                      <div>{formatDateIST(entry.created_at, locale)}</div>
                      <small>{formatTimeIST(entry.created_at, locale)}</small>
                    </td>
                    <td>
                      <code>{entry.reference_id}</code>
                    </td>
                    <td>{TYPE_LABELS[entry.transaction_type] || entry.transaction_type}</td>
                    <td>{actorLabel}</td>
                    <td>{entry.description || entry.note || "-"}</td>
                    <td className={isPaymentSide ? "paid" : "due"}>
                      {isPaymentSide ? "-" : "+"}
                      {money(entry.amount)}
                    </td>
                    <td>
                      <strong className={entry.running_balance < 0 ? "paid" : ""}>
                        {entry.running_balance < 0
                          ? `Advance ${money(Math.abs(entry.running_balance))}`
                          : money(entry.running_balance)}
                      </strong>
                    </td>
                    <td>{entry.recorded_by_name || "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
