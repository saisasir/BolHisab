import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Printer } from "lucide-react";
import { useTranslation } from "react-i18next";
import { getSaleReceipt } from "../api";
import { formatDateIST, formatTimeIST } from "../i18n/locales";

export default function ReceiptView({ saleId, money, locale, onBack }) {
  const { t } = useTranslation(["sales", "common"]);
  const [receipt, setReceipt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getSaleReceipt(saleId);
      setReceipt(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [saleId]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <div className="panel empty">{t("common:loading")}</div>;
  if (error) {
    return (
      <div className="panel">
        <p className="notice">{error}</p>
        <button type="button" className="secondary-button" onClick={onBack}>
          <ArrowLeft size={14} /> Back
        </button>
      </div>
    );
  }
  if (!receipt) return null;

  const { store, sale } = receipt;
  const completedPayments = (sale.payments || []).filter(
    (p) => p.payment_type === "initial" || p.payment_type === "collection" || p.payment_type === "refund_audit"
  );

  return (
    <section className="panel receipt-sheet" data-testid="receipt-view">
      <div className="panel-heading no-print">
        <button type="button" className="secondary-button" onClick={onBack}>
          <ArrowLeft size={14} /> Back to Sale
        </button>
        <button type="button" className="save-button" onClick={() => window.print()}>
          <Printer size={15} /> {t("sales:printReceipt")}
        </button>
      </div>

      <header className="receipt-header">
        <h2>{store.name}</h2>
        {store.address && <p>{store.address}</p>}
        <p>
          {store.phone ? `Tel: ${store.phone}` : ""}
          {store.gstin ? ` · GSTIN: ${store.gstin}` : ""}
          {store.upi_vpa ? ` · UPI: ${store.upi_vpa}` : ""}
        </p>
        <div className="receipt-meta">
          <span>
            Bill: <b>{sale.reference_id}</b> ({sale.status.toUpperCase()})
          </span>
          <span>
            {formatDateIST(sale.created_at, locale)} · {formatTimeIST(sale.created_at, locale)}
          </span>
        </div>
        <div className="receipt-meta">
          <span>
            Customer: <b>{sale.household_name || sale.customer_name || "Walk-in Customer"}</b>
          </span>
          {sale.purchased_by_name && <span>Purchased by: {sale.purchased_by_name}</span>}
        </div>
      </header>

      <div className="statement-table-wrap">
        <table className="statement-table">
          <thead>
            <tr>
              <th>Item</th>
              <th>Qty</th>
              <th>Rate</th>
              <th>Disc.</th>
              <th>Total</th>
            </tr>
          </thead>
          <tbody>
            {(sale.items || []).map((item) => (
              <tr key={item.id}>
                <td>
                  <b>{item.product_name_snapshot}</b>
                  <small className="code-badge">{item.product_code_snapshot}</small>
                </td>
                <td>
                  {item.quantity} {item.unit_code || item.unit_name_snapshot}
                </td>
                <td>{money(item.unit_selling_price)}</td>
                <td>{money(item.line_discount)}</td>
                <td>
                  <b>{money(item.line_total)}</b>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="receipt-totals">
        <div>
          <span>{t("sales:subtotal")}</span>
          <b>{money(sale.subtotal)}</b>
        </div>
        <div>
          <span>{t("sales:billDiscount")}</span>
          <b>-{money(sale.discount)}</b>
        </div>
        <div className="receipt-grand">
          <span>{t("sales:billTotal")}</span>
          <strong>{money(sale.total)}</strong>
        </div>
        <div>
          <span>{t("sales:initialPaid")}</span>
          <b>{money(sale.initial_paid)}</b>
        </div>
        <div>
          <span>{t("sales:originalCredit")}</span>
          <b>{money(sale.original_credit)}</b>
        </div>
        <div>
          <span>{t("sales:creditCollected")}</span>
          <b>{money(sale.credit_collected)}</b>
        </div>
        {sale.credit_reversed_paise > 0 && (
          <div>
            <span>{t("sales:creditReversed")}</span>
            <b>{money(sale.credit_reversed)}</b>
          </div>
        )}
        {sale.credit_retained_advance_paise > 0 && (
          <div>
            <span>{t("sales:retainedAdvance")}</span>
            <b>{money(sale.credit_retained_advance)}</b>
          </div>
        )}
        {sale.credit_refunded_paise > 0 && (
          <div>
            <span>{t("sales:creditRefunded")}</span>
            <b>{money(sale.credit_refunded)}</b>
          </div>
        )}
        <div>
          <span>{t("sales:outstandingCredit")}</span>
          <strong>{money(sale.outstanding_credit)}</strong>
        </div>
        {sale.sale_advance_paise > 0 && (
          <div>
            <span>{t("sales:saleAdvance")}</span>
            <strong>{money(sale.sale_advance)}</strong>
          </div>
        )}
      </div>

      {completedPayments.length > 0 && (
        <div className="subcard">
          <h4>Payment Records</h4>
          <ul className="receipt-pay-list">
            {completedPayments.map((p) => (
              <li key={p.id}>
                <span>
                  {p.payment_type} · {p.method.toUpperCase()} {p.reference_no ? `(${p.reference_no})` : ""}
                </span>
                <b>{money(p.amount)}</b>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
