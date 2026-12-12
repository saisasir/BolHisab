import React, { useCallback, useEffect, useState } from "react";
import { Plus, RotateCcw, Trash2, Truck } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  createStockArrival,
  getProducts,
  getStockArrivals,
  getUnits,
  reverseStockArrival,
} from "../api";
import { formatDateIST } from "../i18n/locales";
import { newIdempotencyKey } from "../reviewMachine";

export default function StockArrivalsPage({ money, locale, onInventoryChanged }) {
  const { t } = useTranslation(["inventory", "common"]);

  const [arrivals, setArrivals] = useState([]);
  const [products, setProducts] = useState([]);
  const [units, setUnits] = useState([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");

  const [form, setForm] = useState({
    supplier_reference: "",
    invoice_number: "",
    arrival_date: "",
    notes: "",
  });
  const [items, setItems] = useState([{ product_id: "", quantity: "1", unit_id: "", purchase_price: "0" }]);
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());
  const [submitting, setSubmitting] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [arrList, prods, unitList] = await Promise.all([
        getStockArrivals(50),
        getProducts({ status: "active", page: 1, pageSize: 200 }),
        getUnits(),
      ]);
      setArrivals(arrList);
      setProducts(prods.items || []);
      setUnits(unitList);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  function updateLine(idx, patch) {
    setItems((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const next = { ...row, ...patch };
        if (patch.product_id) {
          const prod = products.find((p) => String(p.id) === String(patch.product_id));
          if (prod) {
            next.unit_id = String(prod.primary_unit_id);
            next.purchase_price = String(prod.purchase_price || 0);
          }
        }
        return next;
      })
    );
  }

  function addLine() {
    setItems((prev) => [
      ...prev,
      { product_id: "", quantity: "1", unit_id: "", purchase_price: "0" },
    ]);
  }

  function removeLine(idx) {
    if (items.length <= 1) return;
    setItems((prev) => prev.filter((_, i) => i !== idx));
  }

  const estimatedTotal = items.reduce((sum, item) => {
    const qty = Number(item.quantity || 0);
    const price = Number(item.purchase_price || 0);
    if (!Number.isFinite(qty) || !Number.isFinite(price)) return sum;
    return sum + Math.round(qty * price * 100) / 100;
  }, 0);

  async function handleSubmit(e) {
    e.preventDefault();
    setNotice("");
    setSubmitting(true);
    try {
      const payload = {
        supplier_reference: form.supplier_reference.trim(),
        invoice_number: form.invoice_number.trim(),
        arrival_date: form.arrival_date || undefined,
        notes: form.notes.trim(),
        items: items.map((row) => ({
          product_id: Number(row.product_id),
          quantity: Number(row.quantity),
          unit_id: row.unit_id ? Number(row.unit_id) : undefined,
          purchase_price: Number(row.purchase_price || 0),
        })),
      };
      const saved = await createStockArrival(payload, idemKey);
      setNotice(
        `Recorded ${saved.reference_id} (${saved.item_count} item(s), total ${money(saved.total_cost)}). Stock updated.`
      );
      setForm({ supplier_reference: "", invoice_number: "", arrival_date: "", notes: "" });
      setItems([{ product_id: "", quantity: "1", unit_id: "", purchase_price: "0" }]);
      setIdemKey(newIdempotencyKey());
      await loadAll();
      if (onInventoryChanged) await onInventoryChanged();
    } catch (err) {
      setNotice(err.message);
      setIdemKey(newIdempotencyKey());
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReverse(arrival) {
    setNotice("");
    try {
      const rev = await reverseStockArrival(arrival.id, "Cancelled in stock arrivals");
      setNotice(`Reversed ${arrival.reference_id} via ${rev.reference_id}.`);
      await loadAll();
      if (onInventoryChanged) await onInventoryChanged();
    } catch (err) {
      setNotice(err.message);
    }
  }

  return (
    <section className="panel full-panel" data-testid="stock-arrivals-page">
      <div className="panel-heading">
        <div>
          <h3>{t("inventory:arrivalsTitle")}</h3>
          <p>{t("inventory:arrivalsSubtitle")}</p>
        </div>
      </div>

      {notice && <p className="banner-notice">{notice}</p>}

      <form className="subcard create-card" onSubmit={handleSubmit} data-testid="arrival-form">
        <h4>
          <Truck size={16} /> {t("inventory:newArrival")}
        </h4>
        <div className="inline-form-grid">
          <label>
            <small>Supplier reference (optional)</small>
            <input
              value={form.supplier_reference}
              onChange={(e) => setForm({ ...form, supplier_reference: e.target.value })}
              placeholder="Sri Balaji Distributors"
            />
          </label>
          <label>
            <small>Invoice number (optional)</small>
            <input
              value={form.invoice_number}
              onChange={(e) => setForm({ ...form, invoice_number: e.target.value })}
              placeholder="INV-1042"
            />
          </label>
          <label>
            <small>Arrival date</small>
            <input
              type="date"
              value={form.arrival_date}
              onChange={(e) => setForm({ ...form, arrival_date: e.target.value })}
            />
          </label>
          <label>
            <small>Notes</small>
            <input
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              placeholder="Morning delivery"
            />
          </label>
        </div>

        <div className="arrival-items-block">
          {items.map((row, idx) => (
            <div key={idx} className="inline-form-grid arrival-item-row">
              <label>
                <small>Product</small>
                <select
                  required
                  value={row.product_id}
                  onChange={(e) => updateLine(idx, { product_id: e.target.value })}
                >
                  <option value="">Select product...</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.primary_unit_code})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <small>Quantity</small>
                <input
                  type="number"
                  step="0.001"
                  min="0.001"
                  required
                  value={row.quantity}
                  onChange={(e) => updateLine(idx, { quantity: e.target.value })}
                />
              </label>
              <label>
                <small>Unit</small>
                <select
                  value={row.unit_id}
                  onChange={(e) => updateLine(idx, { unit_id: e.target.value })}
                >
                  <option value="">Default unit</option>
                  {units.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name} ({u.code})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <small>Purchase price per unit (₹)</small>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={row.purchase_price}
                  onChange={(e) => updateLine(idx, { purchase_price: e.target.value })}
                />
              </label>
              <div style={{ display: "flex", alignItems: "flex-end", gap: 8 }}>
                <span className="code-badge">
                  {money((Number(row.quantity || 0) * Number(row.purchase_price || 0)) || 0)}
                </span>
                {items.length > 1 && (
                  <button
                    type="button"
                    className="cancel-button"
                    aria-label="Remove item"
                    onClick={() => removeLine(idx)}
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>

        <div className="detail-topbar" style={{ marginTop: 14, marginBottom: 0 }}>
          <button type="button" className="secondary-btn" onClick={addLine}>
            <Plus size={14} /> Add another product
          </button>
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <strong>Total purchase cost: {money(estimatedTotal)}</strong>
            <button type="submit" className="save-button" disabled={submitting}>
              {submitting ? "Saving..." : "Confirm & save arrival"}
            </button>
          </div>
        </div>
      </form>

      <div className="subcard">
        <h4>Arrival history</h4>
        {loading && arrivals.length === 0 ? (
          <p className="empty-state">{t("common:loading")}</p>
        ) : arrivals.length === 0 ? (
          <p className="empty-state">No stock arrivals recorded yet.</p>
        ) : (
          <div className="list">
            {arrivals.map((arr) => {
              const original = arr.reverses_arrival_id
                ? arrivals.find((a) => a.id === arr.reverses_arrival_id)
                : null;
              return (
              <div key={arr.id} className="list-row">
                <div className="row-main">
                  <b>
                    {arr.reference_id}{" "}
                    <span
                      className={
                        arr.status === "reversed"
                          ? "status-pill due-pill"
                          : "status-pill paid-pill"
                      }
                    >
                      {arr.reverses_arrival_id ? "reversal" : arr.status}
                    </span>
                  </b>
                  <small>
                    {arr.reverses_arrival_id
                      ? `Cancels ${original ? original.reference_id : "an earlier arrival"} · `
                      : ""}
                    {formatDateIST(arr.arrival_date, locale)}
                    {arr.supplier_reference ? ` · ${arr.supplier_reference}` : ""}
                    {arr.invoice_number ? ` · Inv ${arr.invoice_number}` : ""}
                    {" · "}
                    {arr.items.map((it) => `${it.product_name} (${it.quantity} ${it.unit_code})`).join(", ")}
                  </small>
                </div>
                <div className="member-actions">
                  <strong>{money(arr.total_cost)}</strong>
                  {arr.status === "posted" && !arr.reverses_arrival_id && (
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => handleReverse(arr)}
                    >
                      <RotateCcw size={13} /> Reverse
                    </button>
                  )}
                </div>
              </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
