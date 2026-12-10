import React, { useCallback, useEffect, useRef, useState } from "react";
import { Plus, Receipt, Search, ShoppingCart, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { createSale, getHouseholds, getProducts, getUnits, searchCustomers } from "../api";
import { newIdempotencyKey } from "../reviewMachine";
import CheckoutModal from "./CheckoutModal";

export default function BillingPage({
  money,
  role = "owner",
  voiceSaleSeed = null,
  onClearVoiceSaleSeed,
  onSaleCreated,
  onOpenSaleDetail,
  onOpenReceipt,
}) {
  const { t } = useTranslation(["sales", "common"]);
  const canDiscount = role === "owner" || role === "manager";
  const canOverridePrice = role === "owner";

  const [query, setQuery] = useState("");
  const [products, setProducts] = useState([]);
  const [units, setUnits] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [households, setHouseholds] = useState([]);
  const [loading, setLoading] = useState(false);

  const [cart, setCart] = useState([]);
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());
  const [submitting, setSubmitting] = useState(false);
  const checkoutInFlight = useRef(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [lastSale, setLastSale] = useState(null);
  const [seedMeta, setSeedMeta] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [prodRes, unitList, custList, hhList] = await Promise.all([
        getProducts({ status: "active", page: 1, pageSize: 200 }),
        getUnits(),
        searchCustomers({ status: "active", page: 1, pageSize: 200 }),
        getHouseholds({ status: "active" }),
      ]);
      setProducts(prodRes.items || []);
      setUnits(Array.isArray(unitList) ? unitList : []);
      setCustomers(Array.isArray(custList) ? custList : custList?.items || []);
      setHouseholds(Array.isArray(hhList) ? hhList : hhList?.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const buildProductUnits = useCallback(
    (prod) => {
      if (!prod) return [];
      const primary = units.find((u) => u.id === prod.primary_unit_id) || {
        id: prod.primary_unit_id,
        code: prod.primary_unit_code,
        name: prod.primary_unit_name,
        multiplier: 1,
      };
      const convs = (prod.unit_conversions || []).map((c) => ({
        id: c.unit_id,
        code: c.unit_code,
        name: c.unit_name,
        multiplier: c.multiplier,
      }));
      const seen = new Set([primary.id]);
      const list = [{ ...primary, multiplier: 1 }];
      for (const c of convs) {
        if (!seen.has(c.id)) {
          seen.add(c.id);
          list.push(c);
        }
      }
      return list;
    },
    [units]
  );

  useEffect(() => {
    if (!voiceSaleSeed || products.length === 0) return;
    const seededCart = (voiceSaleSeed.items || []).map((it) => {
      const prod = products.find((p) => p.id === it.product_id);
      return {
        lineKey: `${it.product_id}-${Date.now()}-${Math.random()}`,
        product_id: it.product_id,
        product_name: it.product_name || prod?.name || `#${it.product_id}`,
        product_code: it.product_code || prod?.product_code || "",
        unit_id: it.unit_id || prod?.primary_unit_id,
        quantity: String(it.quantity ?? 1),
        catalog_selling_price: Number(it.selling_price ?? prod?.selling_price ?? 0),
        unit_selling_price: null,
        line_discount: String(it.line_discount || "0"),
        available_units: buildProductUnits(prod),
      };
    });
    setCart(seededCart);
    setSeedMeta({
      customerId: voiceSaleSeed.customer_id || "",
      householdId: voiceSaleSeed.household_id || "",
      purchasedById: voiceSaleSeed.purchased_by_customer_id || "",
      payments: voiceSaleSeed.payments || [],
      discount: String(voiceSaleSeed.discount || "0"),
      notes: voiceSaleSeed.notes || "",
    });
    if (onClearVoiceSaleSeed) onClearVoiceSaleSeed();
  }, [voiceSaleSeed, products, onClearVoiceSaleSeed, buildProductUnits]);

  const filteredProducts = products.filter((p) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    const aliasMatch = (p.aliases || []).some((a) => a.alias.toLowerCase().includes(q));
    return (
      p.name.toLowerCase().includes(q) ||
      p.product_code.toLowerCase().includes(q) ||
      String(p.sku || "").toLowerCase().includes(q) ||
      String(p.barcode || "").toLowerCase().includes(q) ||
      aliasMatch
    );
  });

  function addProductToCart(prod) {
    setError("");
    setNotice("");
    const availUnits = buildProductUnits(prod);
    setCart((prev) => [
      ...prev,
      {
        lineKey: `${prod.id}-${Date.now()}-${Math.random()}`,
        product_id: prod.id,
        product_name: prod.name,
        product_code: prod.product_code,
        unit_id: prod.primary_unit_id,
        quantity: "1",
        catalog_selling_price: Number(prod.selling_price || 0),
        unit_selling_price: null,
        line_discount: "0",
        available_units: availUnits,
      },
    ]);
  }

  function updateCartLine(lineKey, patch) {
    setCart((prev) => prev.map((row) => (row.lineKey === lineKey ? { ...row, ...patch } : row)));
  }

  function removeCartLine(lineKey) {
    setCart((prev) => prev.filter((row) => row.lineKey !== lineKey));
  }

  function effectiveUnitPrice(line) {
    if (canOverridePrice && line.unit_selling_price !== null && line.unit_selling_price !== "") {
      return Math.max(0, Number(line.unit_selling_price));
    }
    const unitInfo = line.available_units.find((u) => String(u.id) === String(line.unit_id));
    const mult = unitInfo ? Number(unitInfo.multiplier || 1) : 1;
    return Number((line.catalog_selling_price * mult).toFixed(2));
  }

  function lineTotal(line) {
    const qty = Math.max(0, Number(line.quantity || 0));
    const discPaise = canDiscount ? Math.round(Math.max(0, Number(line.line_discount || 0)) * 100) : 0;
    let grossPaise;
    if (canOverridePrice && line.unit_selling_price !== null && line.unit_selling_price !== "") {
      const overridePaise = Math.round(Math.max(0, Number(line.unit_selling_price)) * 100);
      grossPaise = Math.round(qty * overridePaise);
    } else {
      const unitInfo = line.available_units.find((u) => String(u.id) === String(line.unit_id));
      const mult = unitInfo ? Number(unitInfo.multiplier || 1) : 1;
      const catalogPaise = Math.round(Number(line.catalog_selling_price || 0) * 100);
      grossPaise = Math.round(qty * mult * catalogPaise);
    }
    return Math.max(0, (grossPaise - discPaise) / 100);
  }

  const cartSubtotal = Number(cart.reduce((acc, row) => acc + lineTotal(row), 0).toFixed(2));

  // Aggregate base quantities per product across repeated lines to warn cashier early
  const baseQtyByProduct = cart.reduce((acc, line) => {
    const unitInfo = line.available_units.find((u) => String(u.id) === String(line.unit_id));
    const mult = unitInfo ? Number(unitInfo.multiplier || 1) : 1;
    acc[line.product_id] = (acc[line.product_id] || 0) + Number(line.quantity || 0) * mult;
    return acc;
  }, {});

  const stockWarning = Object.entries(baseQtyByProduct).some(([pid, req]) => {
    const prod = products.find((p) => String(p.id) === String(pid));
    return prod && req > Number(prod.current_stock || 0);
  });

  async function handleCheckoutConfirm(checkoutPayload) {
    if (checkoutInFlight.current) return;
    checkoutInFlight.current = true;
    setSubmitting(true);
    setError("");
    try {
      const apiItems = cart.map((row) => ({
        product_id: row.product_id,
        quantity: String(row.quantity),
        unit_id: Number(row.unit_id),
        ...(canOverridePrice && row.unit_selling_price !== null && row.unit_selling_price !== ""
          ? { unit_selling_price: Number(row.unit_selling_price).toFixed(2) }
          : {}),
        line_discount: canDiscount ? Number(row.line_discount || 0).toFixed(2) : "0",
      }));
      const saved = await createSale({ ...checkoutPayload, items: apiItems }, idemKey);
      setLastSale(saved);
      setCart([]);
      setSeedMeta(null);
      setCheckoutOpen(false);
      setIdemKey(newIdempotencyKey());
      setNotice(
        `Sale ${saved.reference_id} saved (${money(saved.total)} · Credit: ${money(
          saved.outstanding_credit
        )}).`
      );
      await loadData();
      if (onSaleCreated) await onSaleCreated(saved);
    } catch (err) {
      setError(err.message);
    } finally {
      checkoutInFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <div className="billing-layout" data-testid="billing-page">
      <div className="welcome-row">
        <div>
          <h1>{t("sales:billingTitle")}</h1>
          <p>{t("sales:billingSubtitle")}</p>
        </div>
      </div>

      {notice && (
        <div className="saved-card" role="status">
          <span>{notice}</span>
          {lastSale && (
            <div className="pill-row">
              <button type="button" onClick={() => onOpenSaleDetail?.(lastSale.id)}>
                View Detail
              </button>
              <button type="button" onClick={() => onOpenReceipt?.(lastSale.id)}>
                <Receipt size={14} /> {t("sales:viewReceipt")}
              </button>
            </div>
          )}
        </div>
      )}

      <div className="section-grid">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h3>Product Catalogue</h3>
              <p>Click any active product to add a line to the bill</p>
            </div>
            <div className="search-box">
              <Search size={14} />
              <input
                aria-label="Search products for billing"
                placeholder="Search name, code, alias..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          </div>

          {loading ? (
            <div className="empty">{t("common:loading")}</div>
          ) : (
            <div className="billing-product-grid">
              {filteredProducts.map((prod) => (
                <button
                  key={prod.id}
                  type="button"
                  className="billing-prod-tile"
                  disabled={Number(prod.current_stock || 0) <= 0}
                  onClick={() => addProductToCart(prod)}
                >
                  <div>
                    <strong>{prod.name}</strong>
                    <small>
                      {prod.product_code} · Stock: {prod.current_stock} {prod.primary_unit_code}
                    </small>
                  </div>
                  <span>
                    {money(prod.selling_price)}/{prod.primary_unit_code}
                    <Plus size={14} />
                  </span>
                </button>
              ))}
              {filteredProducts.length === 0 && <div className="empty">No matching active products.</div>}
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-heading">
            <div>
              <h3>
                <ShoppingCart size={17} /> Current Bill ({cart.length})
              </h3>
              <p>Multiple lines for the same item are aggregated for stock verification</p>
            </div>
          </div>

          {cart.length === 0 ? (
            <div className="empty">{t("sales:emptyCart")}</div>
          ) : (
            <div className="cart-lines">
              {cart.map((line) => (
                <div key={line.lineKey} className="cart-line-card">
                  <div className="cart-line-top">
                    <div>
                      <b>{line.product_name}</b>
                      <small>{line.product_code}</small>
                    </div>
                    <strong>{money(lineTotal(line))}</strong>
                  </div>
                  <div className="cart-line-controls">
                    <label>
                      <small>Qty</small>
                      <input
                        aria-label={`Qty ${line.product_name}`}
                        inputMode="decimal"
                        value={line.quantity}
                        onChange={(e) => updateCartLine(line.lineKey, { quantity: e.target.value })}
                      />
                    </label>
                    <label>
                      <small>Unit</small>
                      <select
                        aria-label={`Unit ${line.product_name}`}
                        value={line.unit_id}
                        onChange={(e) => updateCartLine(line.lineKey, { unit_id: e.target.value })}
                      >
                        {line.available_units.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.code}
                          </option>
                        ))}
                      </select>
                    </label>
                    {canOverridePrice ? (
                      <label>
                        <small>Price Override</small>
                        <input
                          aria-label={`Price ${line.product_name}`}
                          inputMode="decimal"
                          placeholder={String(effectiveUnitPrice(line))}
                          value={line.unit_selling_price ?? ""}
                          onChange={(e) =>
                            updateCartLine(line.lineKey, {
                              unit_selling_price: e.target.value === "" ? null : e.target.value,
                            })
                          }
                        />
                      </label>
                    ) : (
                      <div>
                        <small>Rate</small>
                        <b>{money(effectiveUnitPrice(line))}</b>
                      </div>
                    )}
                    {canDiscount && (
                      <label>
                        <small>Line Disc.</small>
                        <input
                          aria-label={`Discount ${line.product_name}`}
                          inputMode="decimal"
                          value={line.line_discount}
                          onChange={(e) =>
                            updateCartLine(line.lineKey, { line_discount: e.target.value })
                          }
                        />
                      </label>
                    )}
                    <button
                      type="button"
                      className="icon-ghost-btn"
                      aria-label={`Remove ${line.product_name}`}
                      onClick={() => removeCartLine(line.lineKey)}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
              ))}

              {stockWarning && (
                <p className="field-error">
                  Cart quantity exceeds current available stock for at least one item.
                </p>
              )}

              <div className="cart-footer">
                <div>
                  <small>{t("sales:subtotal")}</small>
                  <strong>{money(cartSubtotal)}</strong>
                </div>
                <button
                  type="button"
                  className="save-button"
                  disabled={cart.length === 0 || cartSubtotal <= 0}
                  onClick={() => {
                    setError("");
                    setCheckoutOpen(true);
                  }}
                >
                  {t("sales:checkout")}
                </button>
              </div>
            </div>
          )}
        </section>
      </div>

      <CheckoutModal
        open={checkoutOpen}
        items={cart}
        subtotal={cartSubtotal}
        role={role}
        customers={customers}
        households={households}
        initialCustomerId={seedMeta?.customerId || ""}
        initialHouseholdId={seedMeta?.householdId || ""}
        initialPurchasedById={seedMeta?.purchasedById || ""}
        initialPayments={seedMeta?.payments || null}
        initialDiscount={seedMeta?.discount || "0"}
        initialNotes={seedMeta?.notes || ""}
        money={money}
        submitting={submitting}
        error={error}
        onClose={() => setCheckoutOpen(false)}
        onConfirm={handleCheckoutConfirm}
      />
    </div>
  );
}
