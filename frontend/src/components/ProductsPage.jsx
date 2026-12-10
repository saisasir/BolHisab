import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, FolderTree, Package, Plus, Scale, Search, Tag, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  addProductAlias,
  addProductConversion,
  createCategory,
  createProduct,
  createUnit,
  deleteProductAlias,
  getCategories,
  getInventoryMovements,
  getProductDetail,
  getProducts,
  getUnits,
  updateCategory,
  updateProduct,
} from "../api";
import { formatDateIST, formatTimeIST } from "../i18n/locales";

function StockBadge({ item }) {
  if (item.stock_status === "out_of_stock") {
    return <span className="status-pill due-pill">Out of stock</span>;
  }
  if (item.stock_status === "low_stock") {
    return <span className="status-pill warn-pill">Low stock</span>;
  }
  return <span className="status-pill paid-pill">In stock</span>;
}

export default function ProductsPage({
  money,
  locale,
  initialProductId = null,
  onInventoryChanged,
}) {
  const { t } = useTranslation(["inventory", "common"]);
  const navigate = useNavigate();

  const [query, setQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [stockFilter, setStockFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [pageData, setPageData] = useState({ items: [], total: 0, page: 1, page_size: 50 });
  const [categories, setCategories] = useState([]);
  const [units, setUnits] = useState([]);
  const [loading, setLoading] = useState(false);

  const [selectedId, setSelectedId] = useState(initialProductId);
  const [detail, setDetail] = useState(null);
  const [prodMovements, setProdMovements] = useState([]);

  const [showAddProduct, setShowAddProduct] = useState(false);
  const [showCategories, setShowCategories] = useState(false);
  const [showUnits, setShowUnits] = useState(false);

  const [prodForm, setProdForm] = useState({
    name: "",
    category_id: "",
    brand: "",
    primary_unit_id: "",
    purchase_price: "",
    selling_price: "",
    opening_stock: "0",
    reorder_level: "0",
    sku: "",
    barcode: "",
    description: "",
  });

  const [catForm, setCatForm] = useState({ name: "", description: "", parent_id: "" });
  const [unitForm, setUnitForm] = useState({ name: "", code: "", is_fractional_allowed: true });

  const [editForm, setEditForm] = useState(null);
  const [aliasInput, setAliasInput] = useState("");
  const [convForm, setConvForm] = useState({ unit_id: "", multiplier: "" });
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setSelectedId(initialProductId);
  }, [initialProductId]);

  const loadMetaAndProducts = useCallback(async () => {
    setLoading(true);
    try {
      const [prods, cats, unitList] = await Promise.all([
        getProducts({
          q: query,
          categoryId: categoryFilter,
          status: statusFilter,
          stockFilter,
          page: 1,
          pageSize: 50,
        }),
        getCategories("all"),
        getUnits(),
      ]);
      setPageData(prods);
      setCategories(cats);
      setUnits(unitList);
      setProdForm((prev) =>
        prev.primary_unit_id || !unitList.length
          ? prev
          : { ...prev, primary_unit_id: String(unitList[0].id) }
      );
    } catch (err) {
      setNotice(err.message);
    } finally {
      setLoading(false);
    }
  }, [query, categoryFilter, statusFilter, stockFilter]);

  useEffect(() => {
    loadMetaAndProducts();
  }, [loadMetaAndProducts]);

  const loadDetail = useCallback(async (pid) => {
    if (!pid) return;
    try {
      const [p, movs] = await Promise.all([
        getProductDetail(pid),
        getInventoryMovements({ productId: pid, limit: 30 }),
      ]);
      setDetail(p);
      setProdMovements(movs);
      setEditForm({
        name: p.name,
        category_id: p.category_id ? String(p.category_id) : "",
        brand: p.brand || "",
        purchase_price: String(p.purchase_price),
        selling_price: String(p.selling_price),
        reorder_level: String(p.reorder_level),
        sku: p.sku || "",
        barcode: p.barcode || "",
        status: p.status,
      });
    } catch (err) {
      setNotice(err.message);
    }
  }, []);

  useEffect(() => {
    if (selectedId) loadDetail(selectedId);
    else {
      setDetail(null);
      setProdMovements([]);
    }
  }, [selectedId, loadDetail]);

  async function handleCreateProduct(e) {
    e.preventDefault();
    setNotice("");
    try {
      const created = await createProduct({
        name: prodForm.name,
        category_id: prodForm.category_id ? Number(prodForm.category_id) : null,
        brand: prodForm.brand,
        primary_unit_id: Number(prodForm.primary_unit_id),
        purchase_price: Number(prodForm.purchase_price || 0),
        selling_price: Number(prodForm.selling_price || 0),
        opening_stock: Number(prodForm.opening_stock || 0),
        reorder_level: Number(prodForm.reorder_level || 0),
        sku: prodForm.sku.trim() || null,
        barcode: prodForm.barcode.trim() || null,
        description: prodForm.description,
      });
      setShowAddProduct(false);
      setProdForm((p) => ({
        ...p,
        name: "",
        brand: "",
        purchase_price: "",
        selling_price: "",
        opening_stock: "0",
        reorder_level: "0",
        sku: "",
        barcode: "",
        description: "",
      }));
      await loadMetaAndProducts();
      if (onInventoryChanged) await onInventoryChanged();
      setSelectedId(created.id);
      navigate(`/products/${created.id}`);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleUpdateProduct(e) {
    e.preventDefault();
    if (!detail || !editForm) return;
    setNotice("");
    try {
      await updateProduct(detail.id, {
        name: editForm.name,
        category_id: editForm.category_id ? Number(editForm.category_id) : null,
        brand: editForm.brand,
        purchase_price: Number(editForm.purchase_price || 0),
        selling_price: Number(editForm.selling_price || 0),
        reorder_level: Number(editForm.reorder_level || 0),
        sku: editForm.sku.trim() || null,
        barcode: editForm.barcode.trim() || null,
        status: editForm.status,
      });
      setNotice("Product updated.");
      await loadDetail(detail.id);
      await loadMetaAndProducts();
      if (onInventoryChanged) await onInventoryChanged();
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleAddAlias(e) {
    e.preventDefault();
    if (!detail || !aliasInput.trim()) return;
    setNotice("");
    try {
      await addProductAlias(detail.id, { alias: aliasInput.trim(), locale });
      setAliasInput("");
      await loadDetail(detail.id);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleDeleteAlias(aliasId) {
    if (!detail) return;
    try {
      await deleteProductAlias(detail.id, aliasId);
      await loadDetail(detail.id);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleAddConversion(e) {
    e.preventDefault();
    if (!detail || !convForm.unit_id || !convForm.multiplier) return;
    setNotice("");
    try {
      await addProductConversion(detail.id, {
        unit_id: Number(convForm.unit_id),
        multiplier: Number(convForm.multiplier),
      });
      setConvForm({ unit_id: "", multiplier: "" });
      await loadDetail(detail.id);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleCreateCategory(e) {
    e.preventDefault();
    setNotice("");
    try {
      await createCategory({
        name: catForm.name,
        description: catForm.description,
        parent_id: catForm.parent_id ? Number(catForm.parent_id) : null,
      });
      setCatForm({ name: "", description: "", parent_id: "" });
      await loadMetaAndProducts();
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleToggleCategory(cat) {
    setNotice("");
    try {
      await updateCategory(cat.id, {
        status: cat.status === "active" ? "inactive" : "active",
      });
      await loadMetaAndProducts();
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleCreateUnit(e) {
    e.preventDefault();
    setNotice("");
    try {
      await createUnit({
        name: unitForm.name,
        code: unitForm.code,
        unit_family: "custom",
        canonical_num: 0,
        canonical_den: 1,
        is_fractional_allowed: unitForm.is_fractional_allowed,
      });
      setUnitForm({ name: "", code: "", is_fractional_allowed: true });
      await loadMetaAndProducts();
    } catch (err) {
      setNotice(err.message);
    }
  }

  if (selectedId && detail) {
    const convUnits = units.filter((u) => u.id !== detail.primary_unit_id);
    return (
      <section className="panel full-panel" data-testid="product-detail-page">
        <div className="detail-topbar">
          <button
            type="button"
            className="text-button back-btn"
            onClick={() => {
              setSelectedId(null);
              navigate("/products");
            }}
          >
            <ArrowLeft size={16} /> All products
          </button>
          <div className="detail-badges">
            <span className="code-badge">{detail.product_code}</span>
            {detail.category_name && <span className="type-badge individual">{detail.category_name}</span>}
            <StockBadge item={detail} />
          </div>
        </div>

        <div className="detail-hero">
          <div>
            <h2>{detail.name}</h2>
            <p>
              Unit: {detail.primary_unit_name} ({detail.primary_unit_code})
              {detail.brand ? ` · Brand: ${detail.brand}` : ""}
              {detail.sku ? ` · SKU: ${detail.sku}` : ""}
              {detail.barcode ? ` · Barcode: ${detail.barcode}` : ""}
            </p>
            <small>
              Purchase: {money(detail.purchase_price)} · Selling: {money(detail.selling_price)} · Reorder at:{" "}
              {detail.reorder_level} {detail.primary_unit_code}
            </small>
          </div>
          <div className="detail-balance-box">
            <small>Current stock</small>
            <strong>
              {detail.current_stock} {detail.primary_unit_code}
            </strong>
          </div>
        </div>

        {notice && <p className="banner-notice">{notice}</p>}

        {editForm && (
          <form className="subcard" onSubmit={handleUpdateProduct}>
            <h4>Edit product details</h4>
            <div className="inline-form-grid">
              <label>
                <small>Product name</small>
                <input
                  required
                  value={editForm.name}
                  onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                />
              </label>
              <label>
                <small>Category</small>
                <select
                  value={editForm.category_id}
                  onChange={(e) => setEditForm({ ...editForm, category_id: e.target.value })}
                >
                  <option value="">Uncategorized</option>
                  {categories.filter((c) => c.status === "active").map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <small>Purchase price (₹)</small>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={editForm.purchase_price}
                  onChange={(e) => setEditForm({ ...editForm, purchase_price: e.target.value })}
                />
              </label>
              <label>
                <small>Selling price (₹)</small>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={editForm.selling_price}
                  onChange={(e) => setEditForm({ ...editForm, selling_price: e.target.value })}
                />
              </label>
              <label>
                <small>Reorder level</small>
                <input
                  type="number"
                  step="0.001"
                  min="0"
                  value={editForm.reorder_level}
                  onChange={(e) => setEditForm({ ...editForm, reorder_level: e.target.value })}
                />
              </label>
              <label>
                <small>SKU</small>
                <input
                  value={editForm.sku}
                  onChange={(e) => setEditForm({ ...editForm, sku: e.target.value })}
                />
              </label>
              <label>
                <small>Barcode</small>
                <input
                  value={editForm.barcode}
                  onChange={(e) => setEditForm({ ...editForm, barcode: e.target.value })}
                />
              </label>
              <label>
                <small>Status</small>
                <select
                  value={editForm.status}
                  onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}
                >
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </label>
            </div>
            <button type="submit" className="save-button" style={{ marginTop: 10 }}>
              Save product changes
            </button>
          </form>
        )}

        <div className="two-col-detail">
          <div className="subcard">
            <h4>
              <Tag size={15} /> Product aliases (regional & voice)
            </h4>
            <div className="alias-chips">
              {(detail.aliases || []).length === 0 ? (
                <small>No aliases yet.</small>
              ) : (
                detail.aliases.map((a) => (
                  <span key={a.id} className="alias-chip">
                    {a.alias}
                    <button
                      type="button"
                      aria-label={`Remove ${a.alias}`}
                      onClick={() => handleDeleteAlias(a.id)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </span>
                ))
              )}
            </div>
            <form className="inline-alias-form" onSubmit={handleAddAlias}>
              <input
                value={aliasInput}
                onChange={(e) => setAliasInput(e.target.value)}
                placeholder="e.g. Basmati biyyam / బాస్మతి"
              />
              <button type="submit" className="secondary-btn">
                Add alias
              </button>
            </form>
          </div>

          <div className="subcard">
            <h4>
              <Scale size={15} /> Packaging & unit conversions
            </h4>
            <div className="alias-chips">
              {(detail.unit_conversions || []).length === 0 ? (
                <small>No packaging conversions configured.</small>
              ) : (
                detail.unit_conversions.map((c) => (
                  <span key={c.id} className="code-badge">
                    1 {c.unit_name} ({c.unit_code}) = {c.multiplier} {detail.primary_unit_code}
                  </span>
                ))
              )}
            </div>
            <form className="inline-alias-form" onSubmit={handleAddConversion}>
              <select
                value={convForm.unit_id}
                onChange={(e) => setConvForm({ ...convForm, unit_id: e.target.value })}
              >
                <option value="">Select packaging unit...</option>
                {convUnits.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.code})
                  </option>
                ))}
              </select>
              <input
                type="number"
                step="0.001"
                min="0.001"
                value={convForm.multiplier}
                onChange={(e) => setConvForm({ ...convForm, multiplier: e.target.value })}
                placeholder={`Qty in ${detail.primary_unit_code}`}
              />
              <button type="submit" className="secondary-btn">
                Save conversion
              </button>
            </form>
          </div>
        </div>

        <div className="subcard">
          <h4>Recent stock movements</h4>
          {prodMovements.length === 0 ? (
            <p className="empty-state">No stock movements recorded yet.</p>
          ) : (
            <div className="statement-table-wrap">
              <table className="statement-table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Ref</th>
                    <th>Type</th>
                    <th>Quantity</th>
                    <th>Base Delta</th>
                    <th>Reason</th>
                    <th>Recorded By</th>
                  </tr>
                </thead>
                <tbody>
                  {prodMovements.map((m) => (
                    <tr key={m.id}>
                      <td>
                        {formatDateIST(m.created_at, locale)} {formatTimeIST(m.created_at, locale)}
                      </td>
                      <td>
                        <code>{m.reference_id}</code>
                      </td>
                      <td>{m.movement_type}</td>
                      <td>
                        {m.quantity} {m.unit_code}
                      </td>
                      <td className={m.direction === "in" ? "paid" : "due"}>
                        {m.signed_quantity_base >= 0 ? "+" : ""}
                        {m.signed_quantity_base} {detail.primary_unit_code}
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

  return (
    <section className="panel full-panel" data-testid="products-page">
      <div className="panel-heading">
        <div>
          <h3>{t("inventory:productsTitle")}</h3>
          <p>{t("inventory:productsSubtitle")}</p>
        </div>
        <div className="toolbar-row">
          <div className="search-box">
            <Search size={16} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t("inventory:searchProductsPlaceholder")}
            />
          </div>
          <select
            className="filter-select"
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <select
            className="filter-select"
            aria-label="Filter by stock status"
            value={stockFilter}
            onChange={(e) => setStockFilter(e.target.value)}
          >
            <option value="">All stock levels</option>
            <option value="low_stock">Low stock</option>
            <option value="out_of_stock">Out of stock</option>
          </select>
          <select
            className="filter-select"
            aria-label="Filter by active status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="active">Active only</option>
            <option value="inactive">Inactive only</option>
            <option value="all">All statuses</option>
          </select>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => setShowCategories((v) => !v)}
          >
            <FolderTree size={15} /> {t("inventory:categoriesTitle")}
          </button>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => setShowUnits((v) => !v)}
          >
            <Scale size={15} /> {t("inventory:unitsTitle")}
          </button>
          <button
            type="button"
            className="save-button"
            onClick={() => setShowAddProduct((v) => !v)}
          >
            <Plus size={16} /> {t("inventory:addProduct")}
          </button>
        </div>
      </div>

      {notice && <p className="banner-notice">{notice}</p>}

      {showCategories && (
        <div className="subcard" data-testid="categories-panel">
          <h4>{t("inventory:categoriesTitle")}</h4>
          <form className="inline-form-grid" onSubmit={handleCreateCategory}>
            <label>
              <small>Category name</small>
              <input
                required
                value={catForm.name}
                onChange={(e) => setCatForm({ ...catForm, name: e.target.value })}
                placeholder="Rice and Grains"
              />
            </label>
            <label>
              <small>Parent category (optional)</small>
              <select
                value={catForm.parent_id}
                onChange={(e) => setCatForm({ ...catForm, parent_id: e.target.value })}
              >
                <option value="">None (top-level)</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Description</small>
              <input
                value={catForm.description}
                onChange={(e) => setCatForm({ ...catForm, description: e.target.value })}
                placeholder="Staple grains and rice"
              />
            </label>
            <div style={{ display: "flex", alignItems: "flex-end" }}>
              <button type="submit" className="save-button">
                Add category
              </button>
            </div>
          </form>
          <div className="list" style={{ marginTop: 12 }}>
            {categories.map((cat) => (
              <div key={cat.id} className="list-row">
                <div className="row-main">
                  <b>
                    {cat.name} <span className="code-badge">{cat.status}</span>
                  </b>
                  <small>
                    {cat.parent_name ? `Parent: ${cat.parent_name} · ` : ""}
                    {cat.active_product_count} active products
                  </small>
                </div>
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => handleToggleCategory(cat)}
                >
                  {cat.status === "active" ? "Deactivate" : "Activate"}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {showUnits && (
        <div className="subcard" data-testid="units-panel">
          <h4>{t("inventory:unitsTitle")}</h4>
          <div className="alias-chips">
            {units.map((u) => (
              <span key={u.id} className="code-badge">
                {u.name} ({u.code})
              </span>
            ))}
          </div>
          <form className="inline-form-grid" onSubmit={handleCreateUnit}>
            <label>
              <small>Custom unit name</small>
              <input
                required
                value={unitForm.name}
                onChange={(e) => setUnitForm({ ...unitForm, name: e.target.value })}
                placeholder="Tin"
              />
            </label>
            <label>
              <small>Unit code</small>
              <input
                required
                value={unitForm.code}
                onChange={(e) => setUnitForm({ ...unitForm, code: e.target.value })}
                placeholder="tin"
              />
            </label>
            <div style={{ display: "flex", alignItems: "flex-end" }}>
              <button type="submit" className="secondary-btn">
                Add custom unit
              </button>
            </div>
          </form>
        </div>
      )}

      {showAddProduct && (
        <form className="subcard create-card" onSubmit={handleCreateProduct} data-testid="add-product-form">
          <h4>Create product</h4>
          <div className="inline-form-grid">
            <label>
              <small>Product name</small>
              <input
                required
                value={prodForm.name}
                onChange={(e) => setProdForm({ ...prodForm, name: e.target.value })}
                placeholder="Basmati Rice"
              />
            </label>
            <label>
              <small>Category</small>
              <select
                value={prodForm.category_id}
                onChange={(e) => setProdForm({ ...prodForm, category_id: e.target.value })}
              >
                <option value="">Uncategorized</option>
                {categories.filter((c) => c.status === "active").map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Primary unit</small>
              <select
                required
                value={prodForm.primary_unit_id}
                onChange={(e) => setProdForm({ ...prodForm, primary_unit_id: e.target.value })}
              >
                {units.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.code})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>Brand</small>
              <input
                value={prodForm.brand}
                onChange={(e) => setProdForm({ ...prodForm, brand: e.target.value })}
                placeholder="India Gate"
              />
            </label>
            <label>
              <small>Purchase price (₹)</small>
              <input
                type="number"
                step="0.01"
                min="0"
                value={prodForm.purchase_price}
                onChange={(e) => setProdForm({ ...prodForm, purchase_price: e.target.value })}
                placeholder="85"
              />
            </label>
            <label>
              <small>Selling price (₹)</small>
              <input
                type="number"
                step="0.01"
                min="0"
                value={prodForm.selling_price}
                onChange={(e) => setProdForm({ ...prodForm, selling_price: e.target.value })}
                placeholder="100"
              />
            </label>
            <label>
              <small>Opening stock</small>
              <input
                type="number"
                step="0.001"
                min="0"
                value={prodForm.opening_stock}
                onChange={(e) => setProdForm({ ...prodForm, opening_stock: e.target.value })}
              />
            </label>
            <label>
              <small>Reorder level</small>
              <input
                type="number"
                step="0.001"
                min="0"
                value={prodForm.reorder_level}
                onChange={(e) => setProdForm({ ...prodForm, reorder_level: e.target.value })}
              />
            </label>
            <label>
              <small>SKU</small>
              <input
                value={prodForm.sku}
                onChange={(e) => setProdForm({ ...prodForm, sku: e.target.value })}
                placeholder="SKU-RICE-01"
              />
            </label>
            <label>
              <small>Barcode</small>
              <input
                value={prodForm.barcode}
                onChange={(e) => setProdForm({ ...prodForm, barcode: e.target.value })}
                placeholder="8901234567890"
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="button" className="cancel-button" onClick={() => setShowAddProduct(false)}>
              Cancel
            </button>
            <button type="submit" className="save-button">
              Create product
            </button>
          </div>
        </form>
      )}

      {loading && pageData.items.length === 0 ? (
        <p className="empty-state">{t("common:loading")}</p>
      ) : pageData.items.length === 0 ? (
        <p className="empty-state">No products found.</p>
      ) : (
        <div className="list">
          {pageData.items.map((p) => (
            <div
              key={p.id}
              className="list-row clickable-row"
              onClick={() => {
                setSelectedId(p.id);
                navigate(`/products/${p.id}`);
              }}
            >
              <div className="avatar">
                <Package size={16} />
              </div>
              <div className="row-main">
                <b>
                  {p.name} <code className="code-badge">{p.product_code}</code>
                </b>
                <small>
                  {p.category_name || "Uncategorized"} · Buy {money(p.purchase_price)} / Sell{" "}
                  {money(p.selling_price)}
                  {p.sku ? ` · SKU ${p.sku}` : ""}
                </small>
              </div>
              <div className="row-amount" style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <strong>
                  {p.current_stock} {p.primary_unit_code}
                </strong>
                <StockBadge item={p} />
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
