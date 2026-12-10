import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  CreditCard,
  Receipt,
  RotateCcw,
  Wallet,
  XCircle,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  applyAdvanceToSale,
  cancelSaleRefund,
  collectSaleCredit,
  confirmSaleRefund,
  createPartialReturn,
  failSaleRefund,
  getCustomerSpendableAdvance,
  getHouseholdDetail,
  getReturnEligibility,
  getSaleDetail,
  refundSalePayment,
  retrySaleRefund,
  reverseSale,
} from "../api";
import { formatDateIST, formatTimeIST } from "../i18n/locales";
import { newIdempotencyKey } from "../reviewMachine";
import PartialReturnModal from "./PartialReturnModal";
import RefundModal from "./RefundModal";

export default function SaleDetailView({
  saleId,
  money,
  locale,
  role = "owner",
  onBack,
  onOpenReceipt,
  onSalesChanged,
}) {
  const { t } = useTranslation(["sales", "common"]);
  const canReverseOrRefund = role === "owner" || role === "manager";

  const [sale, setSale] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [hhMembers, setHhMembers] = useState([]);

  // Credit collection form
  const [collectMethod, setCollectMethod] = useState("cash");
  const [collectAmount, setCollectAmount] = useState("");
  const [collectRef, setCollectRef] = useState("");
  const [collectPayerId, setCollectPayerId] = useState("");
  const [collectIdemKey, setCollectIdemKey] = useState(() => newIdempotencyKey());
  const [collecting, setCollecting] = useState(false);

  // Modal state
  const [modalMode, setModalMode] = useState(null); // "refund" | "reverse" | null
  const [partialReturnOpen, setPartialReturnOpen] = useState(false);
  const [eligibility, setEligibility] = useState(null);
  const [spendableInfo, setSpendableInfo] = useState(null);
  const [advSourceId, setAdvSourceId] = useState("");
  const [advAmount, setAdvAmount] = useState("");
  const [advIdemKey, setAdvIdemKey] = useState(() => newIdempotencyKey());
  const [applyingAdv, setApplyingAdv] = useState(false);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalError, setModalError] = useState("");
  const [actionBusyId, setActionBusyId] = useState(null);

  const loadSale = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await getSaleDetail(saleId);
      setSale(data);
      setCollectAmount(
        data.outstanding_credit_paise > 0 ? Number(data.outstanding_credit).toFixed(2) : ""
      );
      if (data.customer_id && data.outstanding_credit_paise > 0) {
        try {
          const adv = await getCustomerSpendableAdvance(data.customer_id);
          setSpendableInfo(adv);
          const firstSrc = (adv.sources || [])[0];
          setAdvSourceId(firstSrc ? String(firstSrc.sale_id) : "");
          if (firstSrc) {
            const maxAmt = Math.min(
              firstSrc.credit_retained_advance_paise,
              adv.available_spendable_advance_paise,
              data.outstanding_credit_paise
            );
            setAdvAmount(maxAmt > 0 ? (maxAmt / 100).toFixed(2) : "");
          } else {
            setAdvAmount("");
          }
        } catch {
          setSpendableInfo(null);
        }
      } else {
        setSpendableInfo(null);
      }
      if (data.household_id) {
        try {
          const hh = await getHouseholdDetail(data.household_id);
          setHhMembers(
            (hh.members || []).filter((m) => m.status === "active" && m.can_make_payments)
          );
        } catch {
          setHhMembers([]);
        }
      } else {
        setHhMembers([]);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [saleId]);

  useEffect(() => {
    loadSale();
  }, [loadSale]);

  async function handleCollectSubmit(e) {
    e.preventDefault();
    if (!sale || collecting) return;
    setCollecting(true);
    setError("");
    setNotice("");
    try {
      const res = await collectSaleCredit(
        sale.id,
        {
          method: collectMethod,
          amount: Number(collectAmount).toFixed(2),
          paid_by_customer_id: collectPayerId ? Number(collectPayerId) : null,
          reference_no: collectRef.trim() || null,
        },
        collectIdemKey
      );
      setSale(res.sale);
      setCollectRef("");
      setCollectIdemKey(newIdempotencyKey());
      setCollectAmount(
        res.sale.outstanding_credit_paise > 0
          ? Number(res.sale.outstanding_credit).toFixed(2)
          : ""
      );
      setNotice(`Collected ${money(res.payment.amount)} via ${res.payment.method.toUpperCase()}.`);
      await onSalesChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setCollecting(false);
    }
  }

  async function handleModalRefund(payload) {
    setModalBusy(true);
    setModalError("");
    try {
      const res = await refundSalePayment(sale.id, payload);
      setSale(res.sale);
      setModalMode(null);
      setNotice(`Refund #${res.refund.id} recorded (${res.refund.status}).`);
      await onSalesChanged?.();
    } catch (err) {
      setModalError(err.message);
    } finally {
      setModalBusy(false);
    }
  }

  async function handleModalReverse(payload) {
    setModalBusy(true);
    setModalError("");
    try {
      const updated = await reverseSale(sale.id, payload);
      setSale(updated);
      setModalMode(null);
      setNotice(`Sale ${updated.reference_id} reversed (${updated.reversal_outcome}).`);
      await onSalesChanged?.();
    } catch (err) {
      setModalError(err.message);
    } finally {
      setModalBusy(false);
    }
  }

  async function handleRefundAction(refundId, action) {
    setActionBusyId(refundId);
    setError("");
    setNotice("");
    try {
      let res;
      if (action === "confirm") {
        res = await confirmSaleRefund(sale.id, refundId);
      } else if (action === "fail") {
        res = await failSaleRefund(sale.id, refundId, "Gateway rejected");
      } else if (action === "retry") {
        res = await retrySaleRefund(sale.id, refundId);
      } else {
        res = await cancelSaleRefund(sale.id, refundId, "Cancelled by operator");
      }
      setSale(res.sale);
      setNotice(`Refund #${refundId} updated to '${res.refund.status}'.`);
      await onSalesChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusyId(null);
    }
  }

  async function handleOpenPartialReturn() {
    if (!sale) return;
    setModalError("");
    try {
      const elig = await getReturnEligibility(sale.id);
      setEligibility(elig);
    } catch {
      setEligibility(null);
    }
    setPartialReturnOpen(true);
  }

  async function handlePartialReturnSubmit(payload, idemKey) {
    setModalBusy(true);
    setModalError("");
    try {
      const res = await createPartialReturn(sale.id, payload, idemKey);
      setSale(res.sale);
      setPartialReturnOpen(false);
      setNotice(
        `Return ${res.return.reference_id} recorded (${money(res.return.returned_total)}).`
      );
      await loadSale();
      await onSalesChanged?.();
    } catch (err) {
      setModalError(err.message);
    } finally {
      setModalBusy(false);
    }
  }

  async function handleApplyAdvanceSubmit(e) {
    e.preventDefault();
    if (!sale || !advSourceId || applyingAdv) return;
    setApplyingAdv(true);
    setError("");
    setNotice("");
    try {
      const res = await applyAdvanceToSale(
        sale.id,
        {
          allocations: [
            {
              source_sale_id: Number(advSourceId),
              amount: Number(advAmount).toFixed(2),
            },
          ],
        },
        advIdemKey
      );
      setSale(res.sale);
      setAdvIdemKey(newIdempotencyKey());
      setNotice(`Applied ${money(advAmount)} customer advance to ${sale.reference_id}.`);
      await loadSale();
      await onSalesChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setApplyingAdv(false);
    }
  }

  if (loading) return <div className="panel empty">{t("common:loading")}</div>;
  if (!sale) {
    return (
      <div className="panel">
        {error && <p className="notice">{error}</p>}
        <button type="button" className="secondary-button" onClick={onBack}>
          <ArrowLeft size={14} /> Back to Sales
        </button>
      </div>
    );
  }

  const summary = sale.payment_summary || {};
  const hasRefundablePayment = (sale.payments || []).some(
    (p) =>
      (p.payment_type === "initial" || p.payment_type === "collection") &&
      p.available_refundable_paise > 0
  );

  const hasReturnableQty = (sale.items || []).some(
    (it) => Number(it.remaining_quantity ?? it.quantity ?? 0) > 0
  );

  return (
    <div className="sale-detail-stack" data-testid="sale-detail-view">
      <div className="welcome-row">
        <div>
          <button type="button" className="secondary-button" onClick={onBack}>
            <ArrowLeft size={14} /> All Sales
          </button>
          <h1>
            {sale.reference_id}{" "}
            <span className={`type-badge ${sale.is_reversed ? "reversed-badge" : "individual"}`}>
              {sale.status.toUpperCase()}
              {sale.reversal_outcome ? ` (${sale.reversal_outcome})` : ""}
            </span>
            {sale.return_state && sale.return_state !== "none" && (
              <span className="type-badge household">{sale.return_state.replace("_", " ")}</span>
            )}
            {sale.has_pending_refund && (
              <span className="type-badge pay-collection">pending refund</span>
            )}
            {sale.has_failed_refund && (
              <span className="type-badge reversed-badge">failed refund</span>
            )}
          </h1>
          <p>
            {formatDateIST(sale.created_at, locale)} · {formatTimeIST(sale.created_at, locale)} ·{" "}
            {sale.household_name || sale.customer_name || "Walk-in Customer"}
            {sale.purchased_by_name ? ` · Purchased by ${sale.purchased_by_name}` : ""}
          </p>
        </div>
        <div className="pill-row">
          <button type="button" className="secondary-button" onClick={() => onOpenReceipt?.(sale.id)}>
            <Receipt size={15} /> {t("sales:viewReceipt")}
          </button>
          {canReverseOrRefund && hasRefundablePayment && (
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setModalError("");
                setModalMode("refund");
              }}
            >
              <Wallet size={15} /> {t("sales:refundPayment")}
            </button>
          )}
          {canReverseOrRefund && !sale.is_reversed && hasReturnableQty && (
            <button
              type="button"
              className="secondary-button"
              onClick={handleOpenPartialReturn}
            >
              <RotateCcw size={15} /> Return Items
            </button>
          )}
          {canReverseOrRefund && !sale.is_reversed && !sale.has_returns && (
            <button
              type="button"
              className="save-button"
              onClick={() => {
                setModalError("");
                setModalMode("reverse");
              }}
            >
              <RotateCcw size={15} /> {t("sales:reverseSale")}
            </button>
          )}
        </div>
      </div>

      {notice && (
        <p className="saved-card" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}

      {/* Accounting summary strips: credit 5-field model vs completed money vs pending refunds */}
      <section className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">{t("sales:billTotal")}</div>
          <div className="stat-value">{money(sale.total)}</div>
          <div className="stat-note">
            Paid at checkout: {money(sale.initial_paid)} · Disc: {money(sale.discount)}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">{t("sales:outstandingCredit")}</div>
          <div className="stat-value">{money(sale.outstanding_credit)}</div>
          <div className="stat-note">
            Orig: {money(sale.original_credit)} · Coll: {money(sale.credit_collected)} · Rev:{" "}
            {money(sale.credit_reversed)}
            {sale.advance_applied_paise > 0 ? ` · Adv Applied: ${money(sale.advance_applied)}` : ""}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">{t("sales:saleAdvance")}</div>
          <div className="stat-value">{money(sale.sale_advance)}</div>
          <div className="stat-note">
            Retained: {money(sale.credit_retained_advance)} · Refunded: {money(sale.credit_refunded)}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">{t("sales:netCompletedPayments")}</div>
          <div className="stat-value">{money(summary.net_completed_payments || 0)}</div>
          <div className="stat-note">
            Completed refunds: {money(summary.completed_refunds || 0)} ·{" "}
            <strong data-testid="pending-refunds-readout">
              Pending refunds: {money(summary.pending_refunds || 0)}
            </strong>{" "}
            (excluded)
          </div>
        </div>
      </section>

      {/* Credit Collection Panel */}
      {!sale.is_reversed && sale.outstanding_credit_paise > 0 && (
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h3>
                <CreditCard size={16} /> {t("sales:collectPayment")}
              </h3>
              <p>Outstanding sale credit: {money(sale.outstanding_credit)}</p>
            </div>
          </div>
          <form onSubmit={handleCollectSubmit} className="inline-collect-form">
            <select
              aria-label="Collection Method"
              value={collectMethod}
              onChange={(e) => setCollectMethod(e.target.value)}
            >
              <option value="cash">Cash</option>
              <option value="upi">UPI</option>
              <option value="card">Card</option>
            </select>
            <input
              aria-label="Collection Amount"
              inputMode="decimal"
              required
              value={collectAmount}
              onChange={(e) => setCollectAmount(e.target.value)}
              placeholder="Amount"
            />
            {hhMembers.length > 0 && (
              <select
                aria-label="Collection Paid By"
                value={collectPayerId}
                onChange={(e) => setCollectPayerId(e.target.value)}
              >
                <option value="">Payer (Primary)</option>
                {hhMembers.map((m) => (
                  <option key={m.id} value={m.customer_id}>
                    {m.customer_name}
                  </option>
                ))}
              </select>
            )}
            <input
              aria-label="Collection Reference"
              value={collectRef}
              onChange={(e) => setCollectRef(e.target.value)}
              placeholder="Reference # (optional)"
            />
            <button type="submit" className="save-button" disabled={collecting}>
              {collecting ? "Recording..." : "Record Credit Payment"}
            </button>
          </form>
        </section>
      )}

      {!sale.is_reversed &&
        sale.outstanding_credit_paise > 0 &&
        spendableInfo &&
        spendableInfo.available_spendable_advance_paise > 0 &&
        (spendableInfo.sources || []).length > 0 && (
          <section className="panel">
            <h3>Apply Customer Advance</h3>
            <p className="muted-note">
              Spendable Advance: <b>{money(spendableInfo.available_spendable_advance)}</b>
              {spendableInfo.pending_refund_hold_paise > 0
                ? ` (Held by pending refunds: ${money(spendableInfo.pending_refund_hold)})`
                : ""}
            </p>
            <form className="form-grid" onSubmit={handleApplyAdvanceSubmit}>
              <label>
                <span>Source Sale</span>
                <select
                  aria-label="Advance Source Sale"
                  value={advSourceId}
                  onChange={(e) => setAdvSourceId(e.target.value)}
                >
                  {spendableInfo.sources.map((src) => (
                    <option key={src.sale_id} value={src.sale_id}>
                      {src.reference_id} (avail: {money(src.credit_retained_advance)})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>Amount</span>
                <input
                  required
                  inputMode="decimal"
                  aria-label="Advance Amount"
                  value={advAmount}
                  onChange={(e) => setAdvAmount(e.target.value)}
                />
              </label>
              <button type="submit" className="secondary-button" disabled={applyingAdv}>
                {applyingAdv ? "Applying..." : "Apply Advance"}
              </button>
            </form>
          </section>
        )}

      {/* Items table */}
      <section className="panel">
        <h3>Billed Items ({(sale.items || []).length})</h3>
        <div className="statement-table-wrap">
          <table className="statement-table">
            <thead>
              <tr>
                <th>Product</th>
                <th>Qty</th>
                <th>Returned</th>
                <th>Remaining</th>
                <th>Rate</th>
                <th>Line Disc.</th>
                <th>Line Total</th>
                <th>Movement</th>
              </tr>
            </thead>
            <tbody>
              {(sale.items || []).map((item) => (
                <tr key={item.id}>
                  <td>
                    <b>{item.product_name_snapshot}</b>
                    <span className="code-badge">{item.product_code_snapshot}</span>
                  </td>
                  <td>
                    {item.quantity} {item.unit_code || item.unit_name_snapshot}
                  </td>
                  <td>{item.returned_quantity ?? 0}</td>
                  <td>
                    <b>{item.remaining_quantity ?? item.quantity}</b>
                  </td>
                  <td>{money(item.unit_selling_price)}</td>
                  <td>{money(item.line_discount)}</td>
                  <td>
                    <b>{money(item.line_total)}</b>
                  </td>
                  <td>{item.stock_movement_reference || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="section-grid">
        {/* Payments table */}
        <section className="panel">
          <h3>Payments & Audit Records ({(sale.payments || []).length})</h3>
          {(sale.payments || []).length === 0 ? (
            <div className="empty">No cash/UPI/card payment records (full credit sale).</div>
          ) : (
            <div className="statement-table-wrap">
              <table className="statement-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Type</th>
                    <th>Method</th>
                    <th>Amount</th>
                    <th>Available Refund</th>
                    <th>Ledger TX</th>
                  </tr>
                </thead>
                <tbody>
                  {sale.payments.map((p) => (
                    <tr key={p.id}>
                      <td>#{p.id}</td>
                      <td>
                        <span className={`type-badge pay-${p.payment_type}`}>{p.payment_type}</span>
                      </td>
                      <td>{p.method.toUpperCase()}</td>
                      <td>
                        <b>{money(p.amount)}</b>
                      </td>
                      <td>
                        {p.payment_type === "refund_audit" ? "—" : money(p.available_refundable)}
                      </td>
                      <td>{p.ledger_transaction_id ? `#${p.ledger_transaction_id}` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Refunds lifecycle table */}
        <section className="panel">
          <h3>Refunds Lifecycle ({(sale.refunds || []).length})</h3>
          {(sale.refunds || []).length === 0 ? (
            <div className="empty">No refunds initiated for this sale.</div>
          ) : (
            <div className="statement-table-wrap">
              <table className="statement-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Method</th>
                    <th>Amount</th>
                    <th>Status</th>
                    <th>Reason</th>
                    {canReverseOrRefund && <th>Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {sale.refunds.map((r) => (
                    <tr key={r.id}>
                      <td>#{r.id}</td>
                      <td>{r.method.toUpperCase()}</td>
                      <td>
                        <b>{money(r.amount)}</b>
                      </td>
                      <td>
                        <span className={`refund-badge status-${r.status}`}>{r.status}</span>
                      </td>
                      <td>{r.failure_reason || r.reason}</td>
                      {canReverseOrRefund && (
                        <td>
                          <div className="pill-row">
                            {r.status === "pending" && (
                              <>
                                <button
                                  type="button"
                                  className="option-chip"
                                  disabled={actionBusyId === r.id}
                                  onClick={() => handleRefundAction(r.id, "confirm")}
                                >
                                  <CheckCircle2 size={13} /> Confirm
                                </button>
                                <button
                                  type="button"
                                  className="option-chip"
                                  disabled={actionBusyId === r.id}
                                  onClick={() => handleRefundAction(r.id, "fail")}
                                >
                                  Fail
                                </button>
                                <button
                                  type="button"
                                  className="option-chip"
                                  disabled={actionBusyId === r.id}
                                  onClick={() => handleRefundAction(r.id, "cancel")}
                                >
                                  <XCircle size={13} /> Cancel
                                </button>
                              </>
                            )}
                            {r.status === "failed" && (
                              <>
                                <button
                                  type="button"
                                  className="option-chip"
                                  disabled={actionBusyId === r.id}
                                  onClick={() => handleRefundAction(r.id, "retry")}
                                >
                                  Retry
                                </button>
                                <button
                                  type="button"
                                  className="option-chip"
                                  disabled={actionBusyId === r.id}
                                  onClick={() => handleRefundAction(r.id, "cancel")}
                                >
                                  Cancel
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <section className="panel" data-testid="partial-returns-history">
        <h3>Partial Returns History ({(sale.returns || []).length})</h3>
        {(sale.returns || []).length === 0 ? (
          <div className="empty">No partial returns recorded on this sale.</div>
        ) : (
          <div className="statement-table-wrap">
            <table className="statement-table">
              <thead>
                <tr>
                  <th>Return Ref</th>
                  <th>Outcome</th>
                  <th>Returned Total</th>
                  <th>Credit Reduced</th>
                  <th>Adv. Restored / Retained</th>
                  <th>Refund</th>
                  <th>Items &amp; Conditions</th>
                </tr>
              </thead>
              <tbody>
                {sale.returns.map((ret) => (
                  <tr key={ret.id}>
                    <td>
                      <b>{ret.reference_id}</b>
                      <div>
                        <small>{ret.reason}</small>
                      </div>
                    </td>
                    <td>{ret.outcome}</td>
                    <td>
                      <b>{money(ret.returned_total)}</b>
                    </td>
                    <td>{money(ret.credit_reduced)}</td>
                    <td>
                      {money((ret.advance_restored || 0) + (ret.advance_retained || 0))}
                    </td>
                    <td>{money(ret.refund_amount)}</td>
                    <td>
                      {(ret.items || [])
                        .map(
                          (ri) =>
                            `${ri.quantity} (${ri.return_condition})`
                        )
                        .join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <RefundModal
        open={Boolean(modalMode)}
        mode={modalMode || "refund"}
        sale={sale}
        money={money}
        submitting={modalBusy}
        error={modalError}
        onClose={() => setModalMode(null)}
        onSubmitRefund={handleModalRefund}
        onSubmitReverse={handleModalReverse}
      />

      <PartialReturnModal
        open={partialReturnOpen}
        sale={sale}
        eligibility={eligibility}
        money={money}
        submitting={modalBusy}
        error={modalError}
        onClose={() => setPartialReturnOpen(false)}
        onSubmit={handlePartialReturnSubmit}
      />
    </div>
  );
}
