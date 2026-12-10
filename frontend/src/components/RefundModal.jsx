import React, { useEffect, useState } from "react";
import { Check, RotateCcw, X } from "lucide-react";
import { newIdempotencyKey } from "../reviewMachine";

export default function RefundModal({
  open,
  mode, // "refund" | "reverse"
  sale,
  money,
  submitting,
  error,
  onClose,
  onSubmitRefund,
  onSubmitReverse,
}) {
  const refundablePayments = (sale?.payments || []).filter(
    (p) => (p.payment_type === "initial" || p.payment_type === "collection") && p.available_refundable_paise > 0
  );

  const [paymentId, setPaymentId] = useState("");
  const [amount, setAmount] = useState("");
  const [refundMethod, setRefundMethod] = useState("cash");
  const [reason, setReason] = useState("");
  const [outcome, setOutcome] = useState("advance");
  const [collectionRefundMethod, setCollectionRefundMethod] = useState("");
  const [conditions, setConditions] = useState({});
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());

  useEffect(() => {
    if (!open || !sale) return;
    setIdemKey(newIdempotencyKey());
    setReason("");
    setOutcome("advance");
    setCollectionRefundMethod("");
    const condInit = {};
    for (const it of sale.items || []) {
      condInit[it.id] = { condition: "resalable", reason: "" };
    }
    setConditions(condInit);
    const firstPay = (sale.payments || []).find(
      (p) => (p.payment_type === "initial" || p.payment_type === "collection") && p.available_refundable_paise > 0
    );
    if (firstPay) {
      setPaymentId(String(firstPay.id));
      setAmount(Number(firstPay.available_refundable).toFixed(2));
      setRefundMethod(firstPay.method);
    } else {
      setPaymentId("");
      setAmount("");
    }
  }, [open, sale, mode]);

  if (!open || !sale) return null;

  const selectedPay = refundablePayments.find((p) => String(p.id) === String(paymentId));
  const needsLossReason = Object.values(conditions).some(
    (c) => (c.condition === "damaged" || c.condition === "expired") && !String(c.reason || "").trim()
  );

  function handleRefundSubmit(e) {
    e.preventDefault();
    onSubmitRefund({
      payment_id: Number(paymentId),
      amount: Number(amount).toFixed(2),
      method: refundMethod,
      reason: reason.trim(),
      idempotency_key: idemKey,
    });
  }

  function handleReverseSubmit(e) {
    e.preventDefault();
    const returnConditions = Object.entries(conditions).map(([itemId, cfg]) => ({
      sale_item_id: Number(itemId),
      condition: cfg.condition,
      reason: cfg.reason || "",
    }));
    onSubmitReverse({
      reason: reason.trim(),
      outcome,
      collection_refund_method: outcome === "refund" && collectionRefundMethod ? collectionRefundMethod : null,
      return_conditions: returnConditions,
      idempotency_key: idemKey,
    });
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={mode === "reverse" ? "Reverse Sale" : "Issue Refund"}>
      <div className="modal-card">
        <div className="modal-header">
          <div>
            <h3>{mode === "reverse" ? `Reverse ${sale.reference_id}` : `Refund Payment · ${sale.reference_id}`}</h3>
            <small>
              {mode === "reverse"
                ? "Full sale reversal reverses original credit and restores stock per return condition."
                : "Cash refunds process immediately; UPI/Card refunds remain pending until gateway confirmation."}
            </small>
          </div>
          <button type="button" className="icon-ghost-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        {mode === "refund" ? (
          <form onSubmit={handleRefundSubmit} className="checkout-form">
            {refundablePayments.length === 0 ? (
              <div className="empty">No refundable payment capacity remaining on this sale.</div>
            ) : (
              <>
                <label>
                  <small>Source Payment</small>
                  <select
                    aria-label="Source Payment"
                    value={paymentId}
                    onChange={(e) => {
                      const next = refundablePayments.find((p) => String(p.id) === e.target.value);
                      setPaymentId(e.target.value);
                      if (next) {
                        setAmount(Number(next.available_refundable).toFixed(2));
                        setRefundMethod(next.method);
                      }
                    }}
                  >
                    {refundablePayments.map((p) => (
                      <option key={p.id} value={p.id}>
                        #{p.id} · {p.payment_type} ({p.method.toUpperCase()}) · Available {money(p.available_refundable)}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="form-grid-compact">
                  <label>
                    <small>Refund Amount</small>
                    <input
                      aria-label="Refund Amount"
                      inputMode="decimal"
                      value={amount}
                      readOnly={selectedPay?.payment_type === "collection"}
                      onChange={(e) => setAmount(e.target.value)}
                    />
                  </label>
                  <label>
                    <small>Refund Method</small>
                    <select
                      aria-label="Refund Method"
                      value={refundMethod}
                      onChange={(e) => setRefundMethod(e.target.value)}
                    >
                      <option value="cash">Cash (Processed immediately)</option>
                      <option value="upi">UPI (Pending gateway)</option>
                      <option value="card">Card (Pending gateway)</option>
                    </select>
                  </label>
                </div>
                {selectedPay?.payment_type === "collection" && (
                  <p className="hint-note">
                    Refunding a credit collection payment requires the full payment amount and reverses its ledger transaction once processed.
                  </p>
                )}
                <label>
                  <small>Reason</small>
                  <input
                    aria-label="Refund Reason"
                    required
                    minLength={2}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Reason for refund"
                  />
                </label>
              </>
            )}
            {error && <p className="notice">{error}</p>}
            <div className="confirm-actions">
              <button type="button" className="cancel-button" onClick={onClose} disabled={submitting}>
                Cancel
              </button>
              <button
                type="submit"
                className="save-button"
                disabled={submitting || refundablePayments.length === 0 || reason.trim().length < 2}
              >
                <Check size={16} /> {submitting ? "Submitting..." : "Submit Refund"}
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleReverseSubmit} className="checkout-form">
            <div className="subcard">
              <h4>Collected Credit Reversal Outcome</h4>
              <label className="radio-row">
                <input
                  type="radio"
                  name="outcome"
                  value="advance"
                  checked={outcome === "advance"}
                  onChange={() => setOutcome("advance")}
                />
                <span>
                  <b>Outcome A — Retain collected {money(sale.credit_collected)} as customer advance</b>
                  <small>Reverses original credit only; preserves collection ledger transactions.</small>
                </span>
              </label>
              <label className="radio-row">
                <input
                  type="radio"
                  name="outcome"
                  value="refund"
                  checked={outcome === "refund"}
                  onChange={() => setOutcome("refund")}
                />
                <span>
                  <b>Outcome B — Refund collected {money(sale.credit_collected)} to customer</b>
                  <small>Creates SaleRefund records for collected payments (UPI/card stay pending until confirmed).</small>
                </span>
              </label>
              {outcome === "refund" && sale.credit_collected_paise > 0 && (
                <label>
                  <small>Collection Refund Method Override (optional)</small>
                  <select
                    aria-label="Collection Refund Method"
                    value={collectionRefundMethod}
                    onChange={(e) => setCollectionRefundMethod(e.target.value)}
                  >
                    <option value="">Original collection method</option>
                    <option value="cash">Cash (immediate)</option>
                    <option value="upi">UPI (pending)</option>
                    <option value="card">Card (pending)</option>
                  </select>
                </label>
              )}
            </div>

            <div className="subcard">
              <h4>Per-Item Return Condition</h4>
              {(sale.items || []).map((item) => {
                const cfg = conditions[item.id] || { condition: "resalable", reason: "" };
                return (
                  <div key={item.id} className="return-cond-row">
                    <div>
                      <b>{item.product_name_snapshot}</b>
                      <small>
                        Qty: {item.quantity} {item.unit_code || item.unit_name_snapshot}
                      </small>
                    </div>
                    <select
                      aria-label={`Condition ${item.product_name_snapshot}`}
                      value={cfg.condition}
                      onChange={(e) =>
                        setConditions((prev) => ({
                          ...prev,
                          [item.id]: { ...cfg, condition: e.target.value },
                        }))
                      }
                    >
                      <option value="resalable">Resalable (restore stock)</option>
                      <option value="damaged">Damaged (paired write-off)</option>
                      <option value="expired">Expired (paired write-off)</option>
                      <option value="sample">Sample (paired write-off)</option>
                    </select>
                    {(cfg.condition === "damaged" || cfg.condition === "expired") && (
                      <input
                        placeholder="Required loss reason"
                        value={cfg.reason}
                        onChange={(e) =>
                          setConditions((prev) => ({
                            ...prev,
                            [item.id]: { ...cfg, reason: e.target.value },
                          }))
                        }
                      />
                    )}
                  </div>
                );
              })}
            </div>

            <label>
              <small>Reversal Reason</small>
              <input
                aria-label="Reversal Reason"
                required
                minLength={2}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Reason for full sale reversal"
              />
            </label>
            {needsLossReason && (
              <p className="field-error">Enter a reason for every damaged or expired return item.</p>
            )}
            {error && <p className="notice">{error}</p>}

            <div className="confirm-actions">
              <button type="button" className="cancel-button" onClick={onClose} disabled={submitting}>
                Cancel
              </button>
              <button
                type="submit"
                className="save-button"
                disabled={submitting || needsLossReason || reason.trim().length < 2}
              >
                <RotateCcw size={16} /> {submitting ? "Reversing..." : "Confirm Sale Reversal"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
