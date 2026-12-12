import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, ArrowDownUp, Boxes, Plus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  createInventoryAdjustment,
  getInventoryMovements,
  getInventoryOverview,
  getProducts,
  getUnits,
} from "../api";
import { formatDateIST, formatTimeIST } from "../i18n/locales";

export default function InventoryPage({ money, locale, onInventoryChanged }) {
  const { t } = useTranslation(["inventory", "common"]);
  const navigate = useNavigate();

  const [overview, setOverview] = useState(null);
  const [products, setProducts] = useState([]);
  const [units, setUnits] = useState([]);
  const [movements, setMovements] = useState([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");

  const [filters, setFilters] = useState({
    productId: "",
    movementType: "all",
    startDate: "",
    endDate: "",
  });

  const [showAdj, setShowAdj] = useState(false);
  const [adjForm, setAdjForm] = useState({
    product_id: "",
    movement_type: "damaged_stock",
    direction: "out",
    quantity: "",
    unit_id: "",
    reason: "",
  });

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, prods, unitList, movs] = await Promise.all([
        getInventoryOverview(),
        getProducts({ status: "active", page: 1, pageSize: 200 }),
        getUnits(),
        getInventoryMovements(filters),
      ]);
      setOverview(ov);
      setProducts(prods.items || []);
      setUnits(unitList);
      setMovements(movs);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleAdjustment(e) {
    e.preventDefault();
    setNotice("");
    try {
      const res = await createInventoryAdjustment({
        product_id: Number(adjForm.product_id),
        movement_type: adjForm.movement_type,
        direction: adjForm.movement_type === "stock_correction" ? adjForm.direction : undefined,
        quantity: Number(adjForm.quantity),
        unit_id: adjForm.unit_id ? Number(adjForm.unit_id) : undefined,
        reason: adjForm.reason.trim(),
      });
      setNotice(
        `Adjusted ${res.product.name}: stock is now ${res.new_stock} ${res.product.primary_unit_code} (${res.reference_id}).`
      );
      setShowAdj(false);
      setAdjForm({
        product_id: "",
        movement_type: "damaged_stock",
        direction: "out",
        quantity: "",
        unit_id: "",
        reason: "",
      });
      await loadAll();
      if (onInventoryChanged) await onInventoryChanged();
    } catch (err) {
      setNotice(err.message);
    }
  }

  return (
    <section className="panel full-panel" data-testid="inventory-page">
      <div className="panel-heading">
        <div>
          <h3>{t("inventory:inventoryTitle")}</h3>
          <p>{t("inventory:inventorySubtitle")}</p>
        </div>
        <div className="toolbar-row">
          <button
            type="button"
            className="secondary-btn"
            onClick={() => navigate("/stock-arrivals")}
          >
            Record stock arrival
          </button>
          <button
            type="button"
            className="save-button"
            onClick={() => setShowAdj((v) => !v)}
          >
            <Plus size={16} /> {t("inventory:recordAdjustment")}
          </button>
        </div>
      </div>

      {notice && <p className="banner-notice">{notice}</p>}

      {overview && (
        <div className="statement-summary-grid" data-testid="inventory-metrics">
          <div className="summary-tile">
            <small>Active products</small>
            <strong>{overview.total_active_products}</strong>
          </div>
          <div className="summary-tile">
            <small>Total stock units</small>
            <strong>{overview.total_stock_quantity}</strong>
          </div>
          <div className="summary-tile">
            <small>Low-stock alerts</small>
            <strong className={overview.low_stock_count > 0 ? "due" : "paid"}>
              {overview.low_stock_count}
            </strong>
          </div>
          <div className="summary-tile">
            <small>Out-of-stock</small>
            <strong className={overview.out_of_stock_count > 0 ? "due" : "paid"}>
              {overview.out_of_stock_count}
            </strong>
          </div>
          <div className="summary-tile">
            <small>Purchase cost value</small>
            <strong>{money(overview.cost_valuation)}</strong>
          </div>
          <div className="summary-tile">
            <small>Selling price value</small>
            <strong>{money(overview.selling_valuation)}</strong>
          </div>
        </div>
      )}

      {showAdj && (
        <form className="subcard create-card" onSubmit={handleAdjustment} data-testid="adjustment-form">
          <h4>{t("inventory:recordAdjustment")}</h4>
          <div className="inline-form-grid">
            <label>
              <small>Product</small>
              <select
                required
                value={adjForm.product_id}
                onChange={(e) => setAdjForm({ ...adjForm, product_id: e.target.value })}
              >
                <option value="">Select product...</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.current_stock} {p.primary_unit_code})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Adjustment type</small>
              <select
                value={adjForm.movement_type}
                onChange={(e) => setAdjForm({ ...adjForm, movement_type: e.target.value })}
              >
                <option value="damaged_stock">Damaged stock (Out)</option>
                <option value="lost_stock">Lost stock (Out)</option>
                <option value="stock_adjustment_in">Stock adjustment (In)</option>
                <option value="stock_adjustment_out">Stock adjustment (Out)</option>
                <option value="stock_correction">Physical stock correction</option>
                <option value="opening_stock">Opening stock</option>
              </select>
            </label>
            {adjForm.movement_type === "stock_correction" && (
              <label>
                <small>Correction direction</small>
                <select
                  value={adjForm.direction}
                  onChange={(e) => setAdjForm({ ...adjForm, direction: e.target.value })}
                >
                  <option value="in">Increase (+)</option>
                  <option value="out">Decrease (-)</option>
                </select>
              </label>
            )}
            <label>
              <small>Quantity</small>
              <input
                type="number"
                step="0.001"
                min="0.001"
                required
                value={adjForm.quantity}
                onChange={(e) => setAdjForm({ ...adjForm, quantity: e.target.value })}
                placeholder="2"
              />
            </label>
            <label>
              <small>Unit</small>
              <select
                value={adjForm.unit_id}
                onChange={(e) => setAdjForm({ ...adjForm, unit_id: e.target.value })}
              >
                <option value="">Product primary unit</option>
                {units.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.code})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Reason</small>
              <input
                required
                minLength={2}
                value={adjForm.reason}
                onChange={(e) => setAdjForm({ ...adjForm, reason: e.target.value })}
                placeholder="Water damage in godown"
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="button" className="cancel-button" onClick={() => setShowAdj(false)}>
              Cancel
            </button>
            <button type="submit" className="save-button">
              Confirm adjustment
            </button>
          </div>
        </form>
      )}

      {overview && overview.low_stock_products.length > 0 && (
        <div className="subcard" data-testid="low-stock-section">
          <h4>
            <AlertTriangle size={15} /> Low-stock & out-of-stock alerts
          </h4>
          <div className="statement-table-wrap">
            <table className="statement-table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Status</th>
                  <th>Current stock</th>
                  <th>Reorder level</th>
                  <th>Suggested reorder</th>
                </tr>
              </thead>
              <tbody>
                {overview.low_stock_products.map((p) => (
                  <tr
                    key={p.id}
                    className="clickable-row"
                    onClick={() => navigate(`/products/${p.id}`)}
                  >
                    <td>
                      <b>{p.name}</b> <code className="code-badge">{p.product_code}</code>
                    </td>
                    <td>
                      <span
                        className={
                          p.stock_status === "out_of_stock"
                            ? "status-pill due-pill"
                            : "status-pill warn-pill"
                        }
                      >
                        {p.stock_status === "out_of_stock" ? "Out of stock" : "Low stock"}
                      </span>
                    </td>
                    <td>
                      {p.current_stock} {p.primary_unit_code}
                    </td>
                    <td>
                      {p.reorder_level} {p.primary_unit_code}
                    </td>
                    <td>
                      {p.suggested_reorder_qty > 0
                        ? `${p.suggested_reorder_qty} ${p.primary_unit_code}`
                        : "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="subcard" data-testid="movements-history-section">
        <div className="statement-header">
          <h4>
            <ArrowDownUp size={15} /> Stock movement history
          </h4>
          <div className="statement-filters">
            <label>
              <small>Product</small>
              <select
                value={filters.productId}
                onChange={(e) => setFilters({ ...filters, productId: e.target.value })}
              >
                <option value="">All products</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Type</small>
              <select
                value={filters.movementType}
                onChange={(e) => setFilters({ ...filters, movementType: e.target.value })}
              >
                <option value="all">All types</option>
                <option value="opening_stock">Opening stock</option>
                <option value="stock_in">Stock arrival (in)</option>
                <option value="stock_adjustment_in">Adjustment (in)</option>
                <option value="stock_adjustment_out">Adjustment (out)</option>
                <option value="damaged_stock">Damaged stock</option>
                <option value="lost_stock">Lost stock</option>
                <option value="stock_correction">Correction</option>
                <option value="sale_stock_out">POS sale (out)</option>
                <option value="sale_reversal_stock_in">Sale reversal (in)</option>
                <option value="arrival_reversal">Arrival reversal</option>
              </select>
            </label>
            <label>
              <small>From</small>
              <input
                type="date"
                value={filters.startDate}
                onChange={(e) => setFilters({ ...filters, startDate: e.target.value })}
              />
            </label>
            <label>
              <small>To</small>
              <input
                type="date"
                value={filters.endDate}
                onChange={(e) => setFilters({ ...filters, endDate: e.target.value })}
              />
            </label>
          </div>
        </div>

        {loading && movements.length === 0 ? (
          <p className="empty-state">{t("common:loading")}</p>
        ) : movements.length === 0 ? (
          <p className="empty-state">No stock movements match these filters.</p>
        ) : (
          <div className="statement-table-wrap">
            <table className="statement-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Ref</th>
                  <th>Product</th>
                  <th>Type</th>
                  <th>Qty</th>
                  <th>Base Delta</th>
                  <th>Reason</th>
                  <th>Recorded By</th>
                </tr>
              </thead>
              <tbody>
                {movements.map((m) => (
                  <tr key={m.id}>
                    <td>
                      {formatDateIST(m.created_at, locale)} {formatTimeIST(m.created_at, locale)}
                    </td>
                    <td>
                      <code>{m.reference_id}</code>
                    </td>
                    <td>
                      {m.product_name}
                      {m.product_status && m.product_status !== "active" ? " (inactive)" : ""}
                    </td>
                    <td>{m.movement_type}</td>
                    <td>
                      {m.quantity} {m.unit_code}
                    </td>
                    <td className={m.direction === "in" ? "paid" : "due"}>
                      {m.signed_quantity_base >= 0 ? "+" : ""}
                      {m.signed_quantity_base}
                    </td>
                    <td>{m.reason || "-"}</td>
                    <td>{m.recorded_by_name || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

void Boxes;
