import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Home, Plus, Search, Tag, Trash2, User } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  addCustomerAlias,
  createCustomer,
  deleteCustomerAlias,
  getCustomerDetail,
  getCustomerStatement,
  saveTransaction,
  searchCustomers,
  updateCustomer,
} from "../api";
import { newIdempotencyKey } from "../reviewMachine";
import ReminderBox from "./ReminderBox";
import StatementView from "./StatementView";

function BalanceTag({ item, money, t }) {
  if (Number(item.advance || 0) > 0) {
    return (
      <span className="status-pill paid-pill">
        {t("customers:advanceCredit")}: {money(item.advance)}
      </span>
    );
  }
  if (Number(item.outstanding || item.balance || 0) > 0) {
    return (
      <span className="status-pill due-pill">
        {money(item.outstanding ?? item.balance)}
      </span>
    );
  }
  return <span className="status-pill settled-pill">{t("customers:settled")}</span>;
}

export default function CustomersPage({
  money,
  locale,
  voiceResponseLocale,
  initialCustomerId = null,
  onLedgerChanged,
}) {
  const { t } = useTranslation(["customers", "transactions", "common"]);
  const navigate = useNavigate();

  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [page, setPage] = useState(1);
  const [listData, setListData] = useState({ items: [], total: 0, page: 1, page_size: 20 });
  const [loadingList, setLoadingList] = useState(false);

  const [selectedId, setSelectedId] = useState(initialCustomerId);
  const [detail, setDetail] = useState(null);
  const [phoneInput, setPhoneInput] = useState("");
  const [statement, setStatement] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [stmtFilter, setStmtFilter] = useState({ startDate: "", endDate: "" });

  const [showAdd, setShowAdd] = useState(false);
  const [newForm, setNewForm] = useState({
    name: "",
    phone: "",
    alternate_phone: "",
    address: "",
    notes: "",
    account_type: "individual",
  });
  const [dupCandidates, setDupCandidates] = useState([]);
  const [formError, setFormError] = useState("");
  const [actionMsg, setActionMsg] = useState("");

  const [aliasInput, setAliasInput] = useState("");
  const [txForm, setTxForm] = useState({ kind: "payment", amount: "", description: "" });
  const [editingStatus, setEditingStatus] = useState(false);

  useEffect(() => {
    setSelectedId(initialCustomerId);
  }, [initialCustomerId]);

  const loadList = useCallback(async () => {
    setLoadingList(true);
    try {
      const res = await searchCustomers({
        q: query,
        status: statusFilter,
        page,
        pageSize: 20,
      });
      if (Array.isArray(res)) {
        setListData({ items: res, total: res.length, page: 1, page_size: 20 });
      } else {
        setListData(res);
      }
    } catch (err) {
      setFormError(err.message);
    } finally {
      setLoadingList(false);
    }
  }, [query, statusFilter, page]);

  useEffect(() => {
    loadList();
  }, [loadList]);

  const loadDetail = useCallback(
    async (cid, filters = stmtFilter) => {
      if (!cid) return;
      setLoadingDetail(true);
      try {
        const [d, st] = await Promise.all([
          getCustomerDetail(cid),
          getCustomerStatement(cid, filters),
        ]);
        setDetail(d);
        setStatement(st);
      } catch (err) {
        setActionMsg(err.message);
      } finally {
        setLoadingDetail(false);
      }
    },
    [stmtFilter]
  );

  useEffect(() => {
    if (selectedId) {
      loadDetail(selectedId, stmtFilter);
    } else {
      setDetail(null);
      setStatement(null);
    }
  }, [selectedId, loadDetail, stmtFilter]);

  async function handleCreateCustomer(confirmDuplicate = false) {
    setFormError("");
    setActionMsg("");
    try {
      const created = await createCustomer({
        ...newForm,
        confirm_duplicate: confirmDuplicate,
      });
      setShowAdd(false);
      setDupCandidates([]);
      setNewForm({
        name: "",
        phone: "",
        alternate_phone: "",
        address: "",
        notes: "",
        account_type: "individual",
      });
      await loadList();
      if (onLedgerChanged) await onLedgerChanged();
      setSelectedId(created.id);
      navigate(`/customers/${created.id}`);
    } catch (err) {
      if (err.status === 409 && err.data?.code === "duplicate_customer") {
        setDupCandidates(err.data.duplicates || []);
        return;
      }
      setFormError(err.message);
    }
  }

  async function handleSavePhone(e) {
    e.preventDefault();
    if (!detail) return;
    setActionMsg("");
    try {
      await updateCustomer(detail.id, { phone: phoneInput.trim() });
      setPhoneInput("");
      await loadDetail(detail.id);
      await loadList();
    } catch (err) {
      setActionMsg(err.message);
    }
  }

  async function handleAddAlias(e) {
    e.preventDefault();
    if (!aliasInput.trim() || !detail) return;
    setActionMsg("");
    try {
      await addCustomerAlias(detail.id, { alias: aliasInput.trim(), locale });
      setAliasInput("");
      await loadDetail(detail.id);
      await loadList();
    } catch (err) {
      setActionMsg(err.message);
    }
  }

  async function handleDeleteAlias(aliasId) {
    if (!detail) return;
    try {
      await deleteCustomerAlias(detail.id, aliasId);
      await loadDetail(detail.id);
    } catch (err) {
      setActionMsg(err.message);
    }
  }

  async function handleQuickTransaction(e) {
    e.preventDefault();
    if (!detail) return;
    const amt = Number(txForm.amount);
    if (!Number.isFinite(amt) || amt <= 0) {
      setActionMsg("Enter a valid positive amount.");
      return;
    }
    setActionMsg("");
    const isNonPrimaryMember =
      Boolean(detail.household_id) &&
      detail.household_primary_customer_id &&
      detail.household_primary_customer_id !== detail.id;
    const payload = isNonPrimaryMember
      ? {
          kind: txForm.kind,
          amount: amt,
          household_id: detail.household_id,
          purchased_by_customer_id: txForm.kind === "credit" ? detail.id : undefined,
          paid_by_customer_id: txForm.kind === "payment" ? detail.id : undefined,
          description: txForm.description.trim() || undefined,
          note: txForm.description.trim(),
          response_language: voiceResponseLocale || "en-IN",
        }
      : {
          kind: txForm.kind,
          amount: amt,
          customer: detail.name,
          customer_id: detail.id,
          household_id: detail.household_id || undefined,
          description: txForm.description.trim() || undefined,
          note: txForm.description.trim(),
          response_language: voiceResponseLocale || "en-IN",
        };
    try {
      const res = await saveTransaction(payload, newIdempotencyKey());
      setActionMsg(res.message);
      setTxForm({ ...txForm, amount: "", description: "" });
      await loadDetail(detail.id);
      await loadList();
      if (onLedgerChanged) await onLedgerChanged();
    } catch (err) {
      setActionMsg(err.message);
    }
  }

  async function toggleCustomerStatus() {
    if (!detail) return;
    setEditingStatus(true);
    try {
      const nextStatus = detail.status === "active" ? "inactive" : "active";
      await updateCustomer(detail.id, { status: nextStatus });
      await loadDetail(detail.id);
      await loadList();
    } catch (err) {
      setActionMsg(err.message);
    } finally {
      setEditingStatus(false);
    }
  }

  if (selectedId && detail) {
    const isHousehold = Boolean(detail.household_id);
    return (
      <section className="panel full-panel" data-testid="customer-detail-page">
        <div className="detail-topbar">
          <button
            type="button"
            className="text-button back-btn"
            onClick={() => {
              setSelectedId(null);
              navigate("/customers");
            }}
          >
            <ArrowLeft size={16} /> {t("customers:backToList")}
          </button>
          <div className="detail-badges">
            <span className="code-badge">{detail.customer_code}</span>
            <span className={isHousehold ? "type-badge household" : "type-badge individual"}>
              {isHousehold ? <Home size={13} /> : <User size={13} />}
              {isHousehold
                ? t("customers:householdBadge", { name: detail.household_name })
                : t("customers:individualBadge")}
            </span>
            {isHousehold && (
              <button
                type="button"
                className="text-button"
                onClick={() => navigate(`/households/${detail.household_id}`)}
              >
                Open household
              </button>
            )}
            <button
              type="button"
              className="secondary-btn"
              disabled={editingStatus}
              onClick={toggleCustomerStatus}
            >
              {detail.status === "active" ? "Mark inactive" : "Reactivate"}
            </button>
          </div>
        </div>

        <div className="detail-hero">
          <div>
            <h2>{detail.name}</h2>
            <p>
              {detail.phone || "No phone"}
              {detail.alternate_phone ? ` · Alt: ${detail.alternate_phone}` : ""}
              {detail.address ? ` · ${detail.address}` : ""}
            </p>
            {detail.notes && <small>{detail.notes}</small>}
            <form className="inline-alias-form" onSubmit={handleSavePhone} style={{ marginTop: 8 }}>
              <input
                aria-label="Phone number"
                type="tel"
                value={phoneInput}
                onChange={(e) => setPhoneInput(e.target.value)}
                placeholder={detail.phone ? "Change phone number" : "Add phone number"}
              />
              <button type="submit" className="secondary-btn" disabled={!phoneInput.trim()}>
                Save phone
              </button>
            </form>
          </div>
          <div className="detail-balance-box">
            <small>
              {Number(detail.advance || 0) > 0
                ? t("customers:advanceCredit")
                : t("customers:outstanding")}
            </small>
            <strong className={Number(detail.advance || 0) > 0 ? "paid" : Number(detail.outstanding || 0) > 0 ? "due" : ""}>
              {Number(detail.advance || 0) > 0
                ? money(detail.advance)
                : money(detail.outstanding ?? detail.balance)}
            </strong>
          </div>
        </div>

        {actionMsg && <p className="banner-notice">{actionMsg}</p>}

        <div className="two-col-detail">
          <form className="subcard" onSubmit={handleQuickTransaction}>
            <h4>Record purchase or payment</h4>
            <div className="inline-form-grid">
              <label>
                <small>Type</small>
                <select
                  value={txForm.kind}
                  onChange={(e) => setTxForm({ ...txForm, kind: e.target.value })}
                >
                  <option value="credit">{t("customers:recordPurchase")}</option>
                  <option value="payment">{t("customers:recordPayment")}</option>
                </select>
              </label>
              <label>
                <small>{t("customers:amountLabel")}</small>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={txForm.amount}
                  onChange={(e) => setTxForm({ ...txForm, amount: e.target.value })}
                  placeholder="250"
                />
              </label>
              <label>
                <small>{t("customers:descriptionLabel")}</small>
                <input
                  value={txForm.description}
                  onChange={(e) => setTxForm({ ...txForm, description: e.target.value })}
                  placeholder="Groceries / UPI payment"
                />
              </label>
            </div>
            <button type="submit" className="save-button" style={{ marginTop: 10 }}>
              Save entry
            </button>
          </form>

          <div className="subcard">
            <h4>
              <Tag size={15} /> {t("customers:aliasesTitle")}
            </h4>
            <div className="alias-chips">
              {(detail.aliases || []).length === 0 ? (
                <small>No voice aliases added yet.</small>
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
                placeholder={t("customers:aliasPlaceholder")}
              />
              <button type="submit" className="secondary-btn">
                {t("customers:addAlias")}
              </button>
            </form>
          </div>
        </div>

        {Number(detail.outstanding || 0) > 0 ? <ReminderBox customerId={detail.id} /> : null}

        <StatementView
          statement={statement}
          loading={loadingDetail}
          money={money}
          locale={locale}
          onFilterChange={(f) => setStmtFilter(f)}
        />
      </section>
    );
  }

  return (
    <section className="panel full-panel" data-testid="customers-page">
      <div className="panel-heading">
        <div>
          <h3>{t("customers:title")}</h3>
          <p>{t("customers:subtitle")}</p>
        </div>
        <div className="toolbar-row">
          <div className="search-box">
            <Search size={16} />
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
              placeholder={t("customers:searchPlaceholder")}
            />
          </div>
          <select
            className="filter-select"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            aria-label="Status filter"
          >
            <option value="active">{t("customers:statusFilterActive")}</option>
            <option value="inactive">{t("customers:statusFilterInactive")}</option>
            <option value="all">{t("customers:statusFilterAll")}</option>
          </select>
          <button
            type="button"
            className="save-button"
            onClick={() => {
              setShowAdd((v) => !v);
              setDupCandidates([]);
              setFormError("");
            }}
          >
            <Plus size={16} /> {t("customers:addCustomer")}
          </button>
        </div>
      </div>

      {showAdd && (
        <div className="subcard create-card" data-testid="add-customer-form">
          <h4>{t("customers:createCustomer")}</h4>
          {formError && <p className="field-error">{formError}</p>}
          <div className="inline-form-grid">
            <label>
              <small>{t("customers:nameLabel")}</small>
              <input
                required
                value={newForm.name}
                onChange={(e) => setNewForm({ ...newForm, name: e.target.value })}
                placeholder="Ramesh Kumar"
              />
            </label>
            <label>
              <small>{t("customers:phoneLabel")}</small>
              <input
                value={newForm.phone}
                onChange={(e) => setNewForm({ ...newForm, phone: e.target.value })}
                placeholder="9876543210"
              />
            </label>
            <label>
              <small>{t("customers:addressLabel")}</small>
              <input
                value={newForm.address}
                onChange={(e) => setNewForm({ ...newForm, address: e.target.value })}
                placeholder="Street / Colony"
              />
            </label>
          </div>

          {dupCandidates.length > 0 && (
            <div className="duplicate-warning" role="alert">
              <strong>{t("customers:duplicateTitle")}</strong>
              <p>{t("customers:duplicateDesc")}</p>
              <ul>
                {dupCandidates.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => {
                        setShowAdd(false);
                        setDupCandidates([]);
                        setSelectedId(c.id);
                        navigate(`/customers/${c.id}`);
                      }}
                    >
                      Open {c.name} ({c.customer_code} {c.phone ? `· ${c.phone}` : ""})
                    </button>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className="save-button"
                onClick={() => handleCreateCustomer(true)}
              >
                {t("customers:confirmCreateDuplicate")}
              </button>
            </div>
          )}

          <div className="form-actions">
            <button type="button" className="cancel-button" onClick={() => setShowAdd(false)}>
              {t("customers:cancel")}
            </button>
            <button
              type="button"
              className="save-button"
              onClick={() => handleCreateCustomer(false)}
            >
              {t("customers:createCustomer")}
            </button>
          </div>
        </div>
      )}

      {loadingList && listData.items.length === 0 ? (
        <p className="empty-state">{t("common:loading")}</p>
      ) : listData.items.length === 0 ? (
        <p className="empty-state">{t("customers:empty")}</p>
      ) : (
        <div className="list">
          {listData.items.map((c) => (
            <div
              key={c.id}
              className="list-row clickable-row"
              onClick={() => {
                setSelectedId(c.id);
                navigate(`/customers/${c.id}`);
              }}
            >
              <div className="avatar">{c.name[0]}</div>
              <div className="row-main">
                <b>
                  {c.name} <code className="code-badge">{c.customer_code}</code>
                </b>
                <small>
                  {c.household_id
                    ? t("customers:householdBadge", { name: c.household_name })
                    : t("customers:individualBadge")}
                  {c.phone ? ` · ${c.phone}` : ""}
                </small>
              </div>
              <div className="row-amount">
                <BalanceTag item={c} money={money} t={t} />
              </div>
            </div>
          ))}
        </div>
      )}

      {listData.total > listData.page_size && (
        <div className="pagination-row">
          <button
            type="button"
            className="secondary-btn"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            Previous
          </button>
          <small>
            Page {listData.page} of {Math.ceil(listData.total / listData.page_size)}
          </small>
          <button
            type="button"
            className="secondary-btn"
            disabled={page * listData.page_size >= listData.total}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
        </div>
      )}
    </section>
  );
}
