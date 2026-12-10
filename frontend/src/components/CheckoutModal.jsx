import React, { useEffect, useState } from "react";
import { Check, CreditCard, Plus, Trash2, Users, Wallet, X } from "lucide-react";
import { getCustomerSpendableAdvance, getHouseholdDetail } from "../api";

export default function CheckoutModal({
  open,
  items,
  subtotal,
  role,
  customers,
  households,
  initialCustomerId = "",
  initialHouseholdId = "",
  initialPurchasedById = "",
  initialPayments = null,
  initialDiscount = "0",
  initialNotes = "",
  money,
  submitting,
  error,
  onClose,
  onConfirm,
}) {
  const canDiscount = role === "owner" || role === "manager";
  const [accountMode, setAccountMode] = useState("walkin");
  const [customerId, setCustomerId] = useState("");
  const [householdId, setHouseholdId] = useState("");
  const [purchasedById, setPurchasedById] = useState("");
  const [paidById, setPaidById] = useState("");
  const [householdMembers, setHouseholdMembers] = useState([]);
  const [discount, setDiscount] = useState("0");
  const [notes, setNotes] = useState("");
  const [payments, setPayments] = useState([]);
  const [spendableInfo, setSpendableInfo] = useState(null);
  const [useAdvance, setUseAdvance] = useState(false);
  const [advSourceId, setAdvSourceId] = useState("");
  const [advAmount, setAdvAmount] = useState("");

  useEffect(() => {
    if (!open) return;
    setDiscount(canDiscount ? String(initialDiscount || "0") : "0");
    setNotes(String(initialNotes || ""));
    if (initialHouseholdId) {
      setAccountMode("household");
      setHouseholdId(String(initialHouseholdId));
      setCustomerId(initialCustomerId ? String(initialCustomerId) : "");
      setPurchasedById(initialPurchasedById ? String(initialPurchasedById) : "");
      setPaidById("");
    } else if (initialCustomerId) {
      setAccountMode("customer");
      setCustomerId(String(initialCustomerId));
      setHouseholdId("");
      setPurchasedById("");
      setPaidById("");
    } else {
      setAccountMode("walkin");
      setCustomerId("");
      setHouseholdId("");
      setPurchasedById("");
      setPaidById("");
    }
    if (Array.isArray(initialPayments) && initialPayments.length > 0) {
      setPayments(
        initialPayments.map((p) => ({
          method: p.method || "cash",
          amount: String(p.amount ?? ""),
          reference_no: p.reference_no || "",
        }))
      );
    } else {
      setPayments([{ method: "cash", amount: subtotal.toFixed(2), reference_no: "" }]);
    }
  }, [
    open,
    canDiscount,
    initialCustomerId,
    initialHouseholdId,
    initialPurchasedById,
    initialPayments,
    initialDiscount,
    initialNotes,
    subtotal,
  ]);

  useEffect(() => {
    if (!open || accountMode !== "household" || !householdId) {
      setHouseholdMembers([]);
      return;
    }
    let alive = true;
    getHouseholdDetail(householdId)
      .then((hh) => {
        if (!alive) return;
        setHouseholdMembers((hh.members || []).filter((m) => m.status === "active"));
        if (hh.primary_customer_id) setCustomerId(String(hh.primary_customer_id));
      })
      .catch(() => {
        if (alive) setHouseholdMembers([]);
      });
    return () => {
      alive = false;
    };
  }, [open, accountMode, householdId]);

  useEffect(() => {
    if (!open || !customerId) {
      setSpendableInfo(null);
      setUseAdvance(false);
      setAdvSourceId("");
      setAdvAmount("");
      return;
    }
    let alive = true;
    getCustomerSpendableAdvance(customerId)
      .then((info) => {
        if (!alive) return;
        setSpendableInfo(info);
        const first = (info?.sources || [])[0];
        setAdvSourceId(first ? String(first.sale_id) : "");
        setAdvAmount(
          first && info.available_spendable_advance_paise > 0
            ? (
                Math.min(
                  first.credit_retained_advance_paise,
                  info.available_spendable_advance_paise
                ) / 100
              ).toFixed(2)
            : ""
        );
        setUseAdvance(false);
      })
      .catch(() => {
        if (alive) setSpendableInfo(null);
      });
    return () => {
      alive = false;
    };
  }, [open, customerId]);

  if (!open) return null;

  const billDiscountNum = canDiscount ? Math.max(0, Number(discount || 0)) : 0;
  const billTotal = Math.max(0, Number((subtotal - billDiscountNum).toFixed(2)));
  const paidSum = payments.reduce((acc, p) => acc + Math.max(0, Number(p.amount || 0)), 0);
  const roundedPaid = Number(paidSum.toFixed(2));
  const remainingCredit = Number((billTotal - roundedPaid).toFixed(2));
  const overpaid = remainingCredit < -0.001;
  const needsAccount = remainingCredit > 0.001;
  const hasAccount =
    (accountMode === "customer" && Boolean(customerId)) ||
    (accountMode === "household" && Boolean(householdId));

  function quickFill(method) {
    setPayments([{ method, amount: billTotal.toFixed(2), reference_no: "" }]);
  }

  function clearPaymentsForCredit() {
    setPayments([]);
  }

  function updatePayment(idx, patch) {
    setPayments((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  }

  function addPaymentRow() {
    const rem = Math.max(0, billTotal - roundedPaid);
    setPayments((prev) => [
      ...prev,
      { method: "upi", amount: rem > 0 ? rem.toFixed(2) : "0.00", reference_no: "" },
    ]);
  }

  function removePaymentRow(idx) {
    setPayments((prev) => prev.filter((_, i) => i !== idx));
  }

  function handleSubmit(e) {
    e.preventDefault();
    const cleanPayments = payments
      .filter((p) => Number(p.amount) > 0)
      .map((p) => ({
        method: p.method,
        amount: Number(p.amount).toFixed(2),
        reference_no: p.reference_no?.trim() || null,
      }));

    const cleanAdvance =
      useAdvance && hasAccount && advSourceId && Number(advAmount) > 0
        ? [{ source_sale_id: Number(advSourceId), amount: Number(advAmount).toFixed(2) }]
        : [];

    onConfirm({
      customer_id:
        accountMode === "customer" && customerId
          ? Number(customerId)
          : accountMode === "household" && customerId
            ? Number(customerId)
            : null,
      household_id: accountMode === "household" && householdId ? Number(householdId) : null,
      purchased_by_customer_id:
        accountMode === "household" && purchasedById ? Number(purchasedById) : null,
      paid_by_customer_id:
        accountMode === "household" && paidById ? Number(paidById) : null,
      items,
      discount: canDiscount ? Number(billDiscountNum).toFixed(2) : "0",
      notes: notes.trim(),
      payments: cleanPayments,
      ...(cleanAdvance.length > 0 ? { advance_allocations: cleanAdvance } : {}),
    });
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Checkout">
      <div className="modal-card">
        <div className="modal-header">
          <div>
            <h3>Complete Checkout</h3>
            <small>Payments record actual money received; remaining balance posts to ledger credit.</small>
          </div>
          <button type="button" className="icon-ghost-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="checkout-form">
          <div className="checkout-summary-strip">
            <div>
              <small>Subtotal</small>
              <strong>{money(subtotal)}</strong>
            </div>
            {canDiscount && (
              <label>
                <small>Bill Discount</small>
                <input
                  aria-label="Bill discount"
                  inputMode="decimal"
                  value={discount}
                  onChange={(e) => setDiscount(e.target.value)}
                />
              </label>
            )}
            <div>
              <small>Bill Total</small>
              <strong>{money(billTotal)}</strong>
            </div>
          </div>

          <div className="subcard">
            <h4>
              <Users size={15} /> Customer / Household Account
            </h4>
            <div className="pill-row">
              <button
                type="button"
                className={accountMode === "walkin" ? "chip-active" : "option-chip"}
                onClick={() => {
                  setAccountMode("walkin");
                  setCustomerId("");
                  setHouseholdId("");
                }}
              >
                Walk-in
              </button>
              <button
                type="button"
                className={accountMode === "customer" ? "chip-active" : "option-chip"}
                onClick={() => setAccountMode("customer")}
              >
                Customer
              </button>
              <button
                type="button"
                className={accountMode === "household" ? "chip-active" : "option-chip"}
                onClick={() => setAccountMode("household")}
              >
                Household
              </button>
            </div>

            {accountMode === "customer" && (
              <label>
                <small>Select Customer</small>
                <select
                  aria-label="Select Customer"
                  value={customerId}
                  onChange={(e) => setCustomerId(e.target.value)}
                >
                  <option value="">-- Choose customer --</option>
                  {customers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} {c.phone ? `(${c.phone})` : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}

            {accountMode === "household" && (
              <div className="form-grid-compact">
                <label>
                  <small>Select Household</small>
                  <select
                    aria-label="Select Household"
                    value={householdId}
                    onChange={(e) => setHouseholdId(e.target.value)}
                  >
                    <option value="">-- Choose household --</option>
                    {households.map((h) => (
                      <option key={h.id} value={h.id}>
                        {h.household_name} ({h.primary_customer_name})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <small>Purchased By (Member)</small>
                  <select
                    aria-label="Purchased By"
                    value={purchasedById}
                    onChange={(e) => setPurchasedById(e.target.value)}
                  >
                    <option value="">Primary / Unspecified</option>
                    {householdMembers
                      .filter((m) => m.can_make_purchases)
                      .map((m) => (
                        <option key={m.id} value={m.customer_id}>
                          {m.customer_name} ({m.relationship || m.role})
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  <small>Paid By (Member)</small>
                  <select
                    aria-label="Paid By"
                    value={paidById}
                    onChange={(e) => setPaidById(e.target.value)}
                  >
                    <option value="">Same / Primary</option>
                    {householdMembers
                      .filter((m) => m.can_make_payments)
                      .map((m) => (
                        <option key={m.id} value={m.customer_id}>
                          {m.customer_name} ({m.relationship || m.role})
                        </option>
                      ))}
                  </select>
                </label>
              </div>
            )}
          </div>

          {hasAccount &&
            spendableInfo &&
            spendableInfo.available_spendable_advance_paise > 0 &&
            (spendableInfo.sources || []).length > 0 && (
              <div className="subcard">
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    aria-label="Apply Customer Advance"
                    checked={useAdvance}
                    onChange={(e) => setUseAdvance(e.target.checked)}
                  />
                  <span>
                    Apply Customer Advance (Spendable:{" "}
                    <b>{money(spendableInfo.available_spendable_advance)}</b>
                    {spendableInfo.pending_refund_hold_paise > 0
                      ? ` · Held: ${money(spendableInfo.pending_refund_hold)}`
                      : ""}
                    )
                  </span>
                </label>
                {useAdvance && (
                  <div className="form-grid-compact">
                    <label>
                      <small>Source Sale</small>
                      <select
                        aria-label="Checkout Advance Source"
                        value={advSourceId}
                        onChange={(e) => setAdvSourceId(e.target.value)}
                      >
                        {spendableInfo.sources.map((s) => (
                          <option key={s.sale_id} value={s.sale_id}>
                            {s.reference_id} ({money(s.credit_retained_advance)})
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <small>Advance Amount</small>
                      <input
                        aria-label="Checkout Advance Amount"
                        inputMode="decimal"
                        value={advAmount}
                        onChange={(e) => setAdvAmount(e.target.value)}
                      />
                    </label>
                  </div>
                )}
              </div>
            )}

          <div className="subcard">
            <div className="panel-heading">
              <h4>
                <CreditCard size={15} /> Payment Allocations (Cash / UPI / Card)
              </h4>
              <div className="pill-row">
                <button type="button" className="option-chip" onClick={() => quickFill("cash")}>
                  Full Cash
                </button>
                <button type="button" className="option-chip" onClick={() => quickFill("upi")}>
                  Full UPI
                </button>
                <button type="button" className="option-chip" onClick={() => quickFill("card")}>
                  Full Card
                </button>
                <button type="button" className="option-chip" onClick={clearPaymentsForCredit}>
                  Full Credit
                </button>
              </div>
            </div>

            {payments.map((pay, idx) => (
              <div key={idx} className="payment-alloc-row">
                <select
                  aria-label={`Payment method ${idx + 1}`}
                  value={pay.method}
                  onChange={(e) => updatePayment(idx, { method: e.target.value })}
                >
                  <option value="cash">Cash</option>
                  <option value="upi">UPI</option>
                  <option value="card">Card</option>
                </select>
                <input
                  aria-label={`Payment amount ${idx + 1}`}
                  inputMode="decimal"
                  placeholder="Amount"
                  value={pay.amount}
                  onChange={(e) => updatePayment(idx, { amount: e.target.value })}
                />
                <input
                  aria-label={`Payment reference ${idx + 1}`}
                  placeholder="Ref # (optional)"
                  value={pay.reference_no}
                  onChange={(e) => updatePayment(idx, { reference_no: e.target.value })}
                />
                <button
                  type="button"
                  className="icon-ghost-btn"
                  aria-label="Remove payment"
                  onClick={() => removePaymentRow(idx)}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
            <button type="button" className="secondary-button" onClick={addPaymentRow}>
              <Plus size={14} /> Add Split Payment
            </button>

            <div className="checkout-credit-readout">
              <span>
                <Wallet size={14} /> Actual Payments: <b>{money(roundedPaid)}</b>
              </span>
              <span className={needsAccount ? "credit-highlight" : "settled-highlight"}>
                {overpaid
                  ? "Payments exceed bill total"
                  : needsAccount
                    ? `Credit to Account: ${money(remainingCredit)}`
                    : "Fully Paid (₹0 Credit)"}
              </span>
            </div>
          </div>

          <label>
            <small>Notes (optional)</small>
            <input
              value={notes}
              maxLength={400}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Morning groceries..."
            />
          </label>

          {needsAccount && !hasAccount && (
            <p className="field-error">
              Select a Customer or Household account for the remaining {money(remainingCredit)} credit.
            </p>
          )}
          {error && <p className="notice">{error}</p>}

          <div className="confirm-actions">
            <button type="button" className="cancel-button" onClick={onClose} disabled={submitting}>
              Cancel
            </button>
            <button
              type="submit"
              className="save-button"
              disabled={submitting || overpaid || (needsAccount && !hasAccount)}
            >
              <Check size={16} /> {submitting ? "Saving Sale..." : "Confirm & Post Sale"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
