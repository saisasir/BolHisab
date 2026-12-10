import React, { useEffect, useState } from "react";
import { Plus, RotateCcw, Trash2, X } from "lucide-react";
import { newIdempotencyKey } from "../reviewMachine";

const CONDITIONS = [
  { value: "resalable", label: "Resalable (restore stock)" },
  { value: "damaged", label: "Damaged (write-off)" },
  { value: "expired", label: "Expired (write-off)" },
  { value: "sample", label: "Sample / Used (write-off)" },
];

export default function PartialReturnModal({
  open,
  sale,
  eligibility,
  money,
  submitting,
  error,
  onClose,
  onSubmit,
}) {
  const [rows, setRows] = useState([]);
  const [reason, setReason] = useState("");
  const [outcome, setOutcome] = useState("refund");
  const [refundMethod, setRefundMethod] = useState("");
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());

  const returnableItems = (eligibility?.items || sale?.items || []).filter(
    (it) => Number(it.remaining_quantity ?? it.quantity ?? 0) > 0
  );

  useEffect(() => {
    if (!open || !sale) return;
    setIdemKey(newIdempotencyKey());
    setReason("");
    setRefundMethod("");
    const first = returnableItems[0];
    setRows(
      first
        ? [
            {
              key: `r-${Date.now()}`,
              sale_item_id: String(first.sale_item_id ?? first.id),
              quantity: String(first.remaining_quantity ?? first.quantity),
              condition: "resalable",
              reason: "",
            },
          ]
        : []
    );
    setOutcome((sale.outstanding_credit_paise || 0) > 0 ? "credit_adjust" : "refund");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, sale?.id]);

  if (!open || !sale) return null;

  const itemById = new Map(
    (eligibility?.items || sale.items || []).map((it) => [String(it.sale_item_id ?? it.id), it])
  );

  // Aggregate quantity per sale_item_id to enforce <= remaining_quantity
  const qtyByItem = {};
  for (const r of rows) {
    const q = Math.max(0, Number(r.quantity || 0));
    qtyByItem[r.sale_item_id] = (qtyByItem[r.sale_item_id] || 0) + q;
  }

  let estSubtotalPaise = 0;
  let hasInvalidQty = rows.length === 0;
  let hasDuplicatePair = false;
  const seenPairs = new Set();

  for (const r of rows) {
    const pair = `${r.sale_item_id}:${r.condition}`;
    if (seenPairs.has(pair)) hasDuplicatePair = true;
    seenPairs.add(pair);

    const item = itemById.get(r.sale_item_id);
    const q = Number(r.quantity || 0);
    const sold = Number(item?.sold_quantity ?? item?.quantity ?? 0);
    const rem = Number(item?.remaining_quantity ?? item?.quantity ?? 0);
    if (!item || !Number.isFinite(q) || q <= 0 || qtyByItem[r.sale_item_id] > rem + 1e-6) {
      hasInvalidQty = true;
    } else if (sold > 0) {
      estSubtotalPaise += Math.round((Number(item.line_total_paise || 0) * q) / sold);
    }
  }

  const saleSub = Number(sale.subtotal_paise || 0);
  const saleBillDisc = Number(sale.discount_paise || 0);
  const estBillDiscShare =
    saleSub > 0 ? Math.round((saleBillDisc * estSubtotalPaise) / saleSub) : 0;
  const estReturnTotalPaise = Math.max(0, estSubtotalPaise - estBillDiscShare);
  const estCreditReduced = Math.min(estReturnTotalPaise, Number(sale.outstanding_credit_paise || 0));
  const estExcess = Math.max(0, estReturnTotalPaise - estCreditReduced);

  const needsLossReason = rows.some(
    (r) => (r.condition === "damaged" || r.condition === "expired") && !String(r.reason || "").trim()
  );
  const creditAdjustInvalid = outcome === "credit_adjust" && estExcess > 0;
  const walkinAdvanceInvalid = outcome === "advance" && !sale.customer_id;

  function addRow() {
    const first = returnableItems[0];
    if (!first) return;
    setRows((prev) => [
      ...prev,
      {
        key: `r-${Date.now()}-${prev.length}`,
        sale_item_id: String(first.sale_item_id ?? first.id),
        quantity: "1",
        condition: "damaged",
        reason: "",
      },
    ]);
  }

  function updateRow(idx, patch) {
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  function removeRow(idx) {
    setRows((prev) => prev.filter((_, i) => i !== idx));
  }

  function handleSubmit(e) {
    e.preventDefault();
    onSubmit(
      {
        reason: reason.trim(),
        outcome,
        refund_method: outcome === "refund" && refundMethod ? refundMethod : null,
        items: rows.map((r) => ({
          sale_item_id: Number(r.sale_item_id),
          quantity: String(r.quantity),
          condition: r.condition,
          reason: r.reason.trim(),
        })),
        idempotency_key: idemKey,
      },
      idemKey
    );
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Partial Return">
      <div className="modal-card modal-wide">
        <div className="modal-header">
          <div>
            <h3>Partial Return · {sale.reference_id}</h3>
            <small>
              Return selected quantities &amp; conditions without reversing unaffected items.
            </small>
          </div>
          <button type="button" className="icon-ghost-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="checkout-form">
          {returnableItems.length === 0 ? (
            <div className="empty">No returnable quantities remain on this sale.</div>
          ) : (
            <>
              <div className="return-rows-list">
                {rows.map((r, idx) => {
                  const it = itemById.get(r.sale_item_id);
                  const rem = it ? Number(it.remaining_quantity ?? it.quantity) : 0;
                  return (
                    <div key={r.key} className="cart-line-card">
                      <div className="form-grid">
                        <label>
                          <small>Item</small>
                          <select
                            aria-label={`Return Item ${idx + 1}`}
                            value={r.sale_item_id}
                            onChange={(e) => updateRow(idx, { sale_item_id: e.target.value })}
                          >
                            {returnableItems.map((opt) => {
                              const optId = String(opt.sale_item_id ?? opt.id);
                              return (
                                <option key={optId} value={optId}>
                                  {opt.product_name || opt.product_name_snapshot} (rem:{" "}
                                  {opt.remaining_quantity ?? opt.quantity} {opt.unit_code})
                                </option>
                              );
                            })}
                          </select>
                        </label>
                        <label>
                          <small>Qty (max {rem})</small>
                          <input
                            aria-label={`Return Qty ${idx + 1}`}
                            inputMode="decimal"
                            value={r.quantity}
                            onChange={(e) => updateRow(idx, { quantity: e.target.value })}
                          />
                        </label>
                        <label>
                          <small>Condition</small>
                          <select
                            aria-label={`Return Condition ${idx + 1}`}
                            value={r.condition}
                            onChange={(e) => updateRow(idx, { condition: e.target.value })}
                          >
                            {CONDITIONS.map((c) => (
                              <option key={c.value} value={c.value}>
                                {c.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        {(r.condition === "damaged" || r.condition === "expired") && (
                          <label>
                            <small>Loss Reason (required)</small>
                            <input
                              aria-label={`Return Loss Reason ${idx + 1}`}
                              value={r.reason}
                              onChange={(e) => updateRow(idx, { reason: e.target.value })}
                              placeholder="e.g. Torn packet"
                            />
                          </label>
                        )}
                      </div>
                      {rows.length > 1 && (
                        <button
                          type="button"
                          className="option-chip"
                          onClick={() => removeRow(idx)}
                        >
                          <Trash2 size={13} /> Remove Line
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>

              <button type="button" className="secondary-button" onClick={addRow}>
                <Plus size={14} /> Add Condition / Item Split
              </button>

              <div className="form-grid">
                <label>
                  <span>Settlement Outcome</span>
                  <select
                    aria-label="Return Outcome"
                    value={outcome}
                    onChange={(e) => setOutcome(e.target.value)}
                  >
                    <option value="credit_adjust">Reduce Unpaid Credit Only</option>
                    <option value="refund">Refund Excess (Cash/UPI/Card)</option>
                    <option value="advance">Retain Excess as Customer Advance</option>
                  </select>
                </label>

                {outcome === "refund" && (
                  <label>
                    <span>Refund Method Override (Optional)</span>
                    <select
                      aria-label="Refund Method Override"
                      value={refundMethod}
                      onChange={(e) => setRefundMethod(e.target.value)}
                    >
                      <option value="">Match Original Payment Method</option>
                      <option value="cash">Cash (Immediate)</option>
                      <option value="upi">UPI (Pending confirmation)</option>
                      <option value="card">Card (Pending confirmation)</option>
                    </select>
                  </label>
                )}
              </div>

              <label>
                <span>Return Reason</span>
                <input
                  required
                  minLength={2}
                  aria-label="Partial Return Reason"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Why are these items being returned?"
                />
              </label>

              <div className="summary-strip" data-testid="partial-return-preview">
                <div>
                  <small>Est. Return Total</small>
                  <b>{money(estReturnTotalPaise / 100)}</b>
                </div>
                <div>
                  <small>Credit Reduced</small>
                  <b>{money(estCreditReduced / 100)}</b>
                </div>
                <div>
                  <small>{outcome === "advance" ? "Advance Retained" : "Refund / Restore"}</small>
                  <b>{money(estExcess / 100)}</b>
                </div>
              </div>

              {hasDuplicatePair && (
                <p className="notice">
                  Combine duplicate quantities for the same item and condition into one row.
                </p>
              )}
              {creditAdjustInvalid && (
                <p className="notice">
                  Return total exceeds unpaid credit; choose Refund or Customer Advance.
                </p>
              )}
              {walkinAdvanceInvalid && (
                <p className="notice">Walk-in sales cannot retain customer advance.</p>
              )}
            </>
          )}

          {error && <p className="notice">{error}</p>}

          <div className="modal-actions">
            <button type="button" className="secondary-button" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="primary-button"
              disabled={
                submitting ||
                returnableItems.length === 0 ||
                hasInvalidQty ||
                hasDuplicatePair ||
                needsLossReason ||
                creditAdjustInvalid ||
                walkinAdvanceInvalid ||
                reason.trim().length < 2
              }
            >
              <RotateCcw size={15} /> {submitting ? "Processing..." : "Confirm Partial Return"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
