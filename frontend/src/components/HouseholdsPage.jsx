import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Home, Plus, Shield, UserCheck, UserMinus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  addHouseholdMember,
  createHousehold,
  getCustomers,
  getHouseholdDetail,
  getHouseholds,
  getHouseholdStatement,
  removeHouseholdMember,
  saveTransaction,
  updateHouseholdMember,
} from "../api";
import { newIdempotencyKey } from "../reviewMachine";
import StatementView from "./StatementView";

export default function HouseholdsPage({
  money,
  locale,
  voiceResponseLocale,
  initialHouseholdId = null,
  onLedgerChanged,
}) {
  const { t } = useTranslation(["customers", "common"]);
  const navigate = useNavigate();

  const [households, setHouseholds] = useState([]);
  const [allCustomers, setAllCustomers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState(initialHouseholdId);
  const [detail, setDetail] = useState(null);
  const [statement, setStatement] = useState(null);
  const [stmtFilter, setStmtFilter] = useState({ startDate: "", endDate: "" });

  const [showCreate, setShowCreate] = useState(false);
  const [hhForm, setHhForm] = useState({
    primary_customer_id: "",
    household_name: "",
    notes: "",
  });
  const [memberForm, setMemberForm] = useState({
    customer_id: "",
    relationship: "family",
    role: "family_member",
    can_make_purchases: true,
    can_make_payments: true,
  });
  const [txForm, setTxForm] = useState({
    kind: "credit",
    actor_customer_id: "",
    amount: "",
    description: "",
  });
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setSelectedId(initialHouseholdId);
  }, [initialHouseholdId]);

  const loadHouseholds = useCallback(async () => {
    setLoading(true);
    try {
      const [hhs, custs] = await Promise.all([getHouseholds(), getCustomers()]);
      setHouseholds(hhs);
      setAllCustomers(custs);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadHouseholds();
  }, [loadHouseholds]);

  const loadDetail = useCallback(
    async (hid, filters = stmtFilter) => {
      if (!hid) return;
      try {
        const [d, st] = await Promise.all([
          getHouseholdDetail(hid),
          getHouseholdStatement(hid, filters),
        ]);
        setDetail(d);
        setStatement(st);
      } catch (err) {
        setNotice(err.message);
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

  async function handleCreateHousehold(e) {
    e.preventDefault();
    setNotice("");
    try {
      const created = await createHousehold({
        primary_customer_id: Number(hhForm.primary_customer_id),
        household_name: hhForm.household_name,
        notes: hhForm.notes,
      });
      setShowCreate(false);
      setHhForm({ primary_customer_id: "", household_name: "", notes: "" });
      await loadHouseholds();
      if (onLedgerChanged) await onLedgerChanged();
      setSelectedId(created.id);
      navigate(`/households/${created.id}`);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleAddMember(e) {
    e.preventDefault();
    if (!detail || !memberForm.customer_id) return;
    setNotice("");
    try {
      await addHouseholdMember(detail.id, {
        ...memberForm,
        customer_id: Number(memberForm.customer_id),
      });
      setMemberForm({
        customer_id: "",
        relationship: "family",
        role: "family_member",
        can_make_purchases: true,
        can_make_payments: true,
      });
      await loadDetail(detail.id);
      await loadHouseholds();
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleTogglePermission(member, field) {
    if (!detail) return;
    setNotice("");
    try {
      await updateHouseholdMember(detail.id, member.id, {
        [field]: !member[field],
      });
      await loadDetail(detail.id);
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleDeactivateMember(member) {
    if (!detail) return;
    setNotice("");
    try {
      await removeHouseholdMember(detail.id, member.id);
      await loadDetail(detail.id);
      await loadHouseholds();
    } catch (err) {
      setNotice(err.message);
    }
  }

  async function handleHouseholdTransaction(e) {
    e.preventDefault();
    if (!detail) return;
    const amt = Number(txForm.amount);
    if (!Number.isFinite(amt) || amt <= 0) {
      setNotice("Enter a valid positive amount.");
      return;
    }
    setNotice("");
    const actorId = txForm.actor_customer_id ? Number(txForm.actor_customer_id) : undefined;
    try {
      const res = await saveTransaction(
        {
          kind: txForm.kind,
          amount: amt,
          household_id: detail.id,
          purchased_by_customer_id: txForm.kind === "credit" ? actorId : undefined,
          paid_by_customer_id: txForm.kind === "payment" ? actorId : undefined,
          description: txForm.description.trim() || undefined,
          note: txForm.description.trim(),
          response_language: voiceResponseLocale || "en-IN",
        },
        newIdempotencyKey()
      );
      setNotice(res.message);
      setTxForm({ ...txForm, amount: "", description: "" });
      await loadDetail(detail.id);
      await loadHouseholds();
      if (onLedgerChanged) await onLedgerChanged();
    } catch (err) {
      setNotice(err.message);
    }
  }

  if (selectedId && detail) {
    const activeMembers = (detail.members || []).filter((m) => m.status === "active");
    const availableCustomers = allCustomers.filter(
      (c) => !activeMembers.some((m) => m.customer_id === c.id)
    );

    return (
      <section className="panel full-panel" data-testid="household-detail-page">
        <div className="detail-topbar">
          <button
            type="button"
            className="text-button back-btn"
            onClick={() => {
              setSelectedId(null);
              navigate("/households");
            }}
          >
            <ArrowLeft size={16} /> Back to households
          </button>
          <span className="type-badge household">
            <Home size={13} /> Primary: {detail.primary_customer_name} ({detail.primary_customer_code})
          </span>
        </div>

        <div className="detail-hero">
          <div>
            <h2>{detail.household_name}</h2>
            <p>
              {detail.member_count} active members · Primary holder: {detail.primary_customer_name}
            </p>
            {detail.notes && <small>{detail.notes}</small>}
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

        {notice && <p className="banner-notice">{notice}</p>}

        <div className="two-col-detail">
          <form className="subcard" onSubmit={handleHouseholdTransaction}>
            <h4>Record family purchase or payment</h4>
            <div className="inline-form-grid">
              <label>
                <small>Transaction</small>
                <select
                  value={txForm.kind}
                  onChange={(e) => setTxForm({ ...txForm, kind: e.target.value })}
                >
                  <option value="credit">{t("customers:recordPurchase")}</option>
                  <option value="payment">{t("customers:recordPayment")}</option>
                </select>
              </label>
              <label>
                <small>
                  {txForm.kind === "credit"
                    ? t("customers:purchasedByLabel")
                    : t("customers:paidByLabel")}
                </small>
                <select
                  value={txForm.actor_customer_id}
                  onChange={(e) => setTxForm({ ...txForm, actor_customer_id: e.target.value })}
                >
                  <option value="">{detail.primary_customer_name} (Primary)</option>
                  {activeMembers.map((m) => (
                    <option key={m.id} value={m.customer_id}>
                      {m.customer_name} ({m.relationship})
                    </option>
                  ))}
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
                  placeholder="300"
                />
              </label>
              <label>
                <small>{t("customers:descriptionLabel")}</small>
                <input
                  value={txForm.description}
                  onChange={(e) => setTxForm({ ...txForm, description: e.target.value })}
                  placeholder="Groceries / Cash payment"
                />
              </label>
            </div>
            <button type="submit" className="save-button" style={{ marginTop: 10 }}>
              Save to household ledger
            </button>
          </form>

          <form className="subcard" onSubmit={handleAddMember}>
            <h4>
              <UserCheck size={15} /> {t("customers:addMember")}
            </h4>
            <div className="inline-form-grid">
              <label>
                <small>Customer</small>
                <select
                  required
                  value={memberForm.customer_id}
                  onChange={(e) => setMemberForm({ ...memberForm, customer_id: e.target.value })}
                >
                  <option value="">Select customer...</option>
                  {availableCustomers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.customer_code || `#${c.id}`})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <small>{t("customers:relationshipLabel")}</small>
                <input
                  value={memberForm.relationship}
                  onChange={(e) => setMemberForm({ ...memberForm, relationship: e.target.value })}
                  placeholder="son / daughter / spouse"
                />
              </label>
              <label>
                <small>{t("customers:roleLabel")}</small>
                <select
                  value={memberForm.role}
                  onChange={(e) => setMemberForm({ ...memberForm, role: e.target.value })}
                >
                  <option value="family_member">Family member</option>
                  <option value="authorized_purchaser">Authorized purchaser</option>
                  <option value="authorized_payer">Authorized payer</option>
                </select>
              </label>
            </div>
            <div className="checkbox-row">
              <label>
                <input
                  type="checkbox"
                  checked={memberForm.can_make_purchases}
                  onChange={(e) =>
                    setMemberForm({ ...memberForm, can_make_purchases: e.target.checked })
                  }
                />
                {t("customers:canPurchase")}
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={memberForm.can_make_payments}
                  onChange={(e) =>
                    setMemberForm({ ...memberForm, can_make_payments: e.target.checked })
                  }
                />
                {t("customers:canPay")}
              </label>
            </div>
            <button type="submit" className="secondary-btn" style={{ marginTop: 8 }}>
              {t("customers:addMember")}
            </button>
          </form>
        </div>

        <div className="subcard">
          <h4>
            <Shield size={15} /> {t("customers:familyMembersTitle")}
          </h4>
          <div className="list">
            {(detail.members || []).map((m) => (
              <div key={m.id} className="list-row">
                <div className="avatar">{m.customer_name[0]}</div>
                <div className="row-main">
                  <b>
                    {m.customer_name}{" "}
                    <span className="code-badge">{m.relationship}</span>{" "}
                    <span className="code-badge">{m.role}</span>
                  </b>
                  <small>
                    {m.status === "inactive"
                      ? t("customers:memberInactive")
                      : `${m.can_make_purchases ? "Purchases allowed" : "No purchases"} · ${
                          m.can_make_payments ? "Payments allowed" : "No payments"
                        }`}
                  </small>
                </div>
                {m.status === "active" && (
                  <div className="member-actions">
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => handleTogglePermission(m, "can_make_purchases")}
                    >
                      {m.can_make_purchases ? "Purchase: ON" : "Purchase: OFF"}
                    </button>
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => handleTogglePermission(m, "can_make_payments")}
                    >
                      {m.can_make_payments ? "Pay: ON" : "Pay: OFF"}
                    </button>
                    {m.customer_id !== detail.primary_customer_id && (
                      <button
                        type="button"
                        className="cancel-button"
                        onClick={() => handleDeactivateMember(m)}
                      >
                        <UserMinus size={14} /> {t("customers:deactivateMember")}
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        <StatementView
          statement={statement}
          loading={false}
          money={money}
          locale={locale}
          onFilterChange={(f) => setStmtFilter(f)}
        />
      </section>
    );
  }

  return (
    <section className="panel full-panel" data-testid="households-page">
      <div className="panel-heading">
        <div>
          <h3>{t("customers:householdSection")}</h3>
          <p>{t("customers:householdSubtitle")}</p>
        </div>
        <button type="button" className="save-button" onClick={() => setShowCreate((v) => !v)}>
          <Plus size={16} /> {t("customers:createHousehold")}
        </button>
      </div>

      {notice && <p className="banner-notice">{notice}</p>}

      {showCreate && (
        <form className="subcard create-card" onSubmit={handleCreateHousehold}>
          <h4>{t("customers:createHousehold")}</h4>
          <div className="inline-form-grid">
            <label>
              <small>{t("customers:primaryHolderLabel")}</small>
              <select
                required
                value={hhForm.primary_customer_id}
                onChange={(e) => setHhForm({ ...hhForm, primary_customer_id: e.target.value })}
              >
                <option value="">Select primary customer...</option>
                {allCustomers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.customer_code || `#${c.id}`})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <small>{t("customers:householdNameLabel")}</small>
              <input
                required
                value={hhForm.household_name}
                onChange={(e) => setHhForm({ ...hhForm, household_name: e.target.value })}
                placeholder="Ramesh Family"
              />
            </label>
            <label>
              <small>{t("customers:notesLabel")}</small>
              <input
                value={hhForm.notes}
                onChange={(e) => setHhForm({ ...hhForm, notes: e.target.value })}
                placeholder="Monthly household account"
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="button" className="cancel-button" onClick={() => setShowCreate(false)}>
              {t("customers:cancel")}
            </button>
            <button type="submit" className="save-button">
              {t("customers:createHousehold")}
            </button>
          </div>
        </form>
      )}

      {loading && households.length === 0 ? (
        <p className="empty-state">{t("common:loading")}</p>
      ) : households.length === 0 ? (
        <p className="empty-state">No households yet. Create one to group family accounts.</p>
      ) : (
        <div className="list">
          {households.map((hh) => (
            <div
              key={hh.id}
              className="list-row clickable-row"
              onClick={() => {
                setSelectedId(hh.id);
                navigate(`/households/${hh.id}`);
              }}
            >
              <div className="avatar">
                <Home size={16} />
              </div>
              <div className="row-main">
                <b>{hh.household_name}</b>
                <small>
                  Primary: {hh.primary_customer_name} · {hh.member_count} members
                </small>
              </div>
              <div className="row-amount">
                <span className={Number(hh.outstanding || 0) > 0 ? "status-pill due-pill" : "status-pill paid-pill"}>
                  {Number(hh.advance || 0) > 0
                    ? `${t("customers:advanceCredit")}: ${money(hh.advance)}`
                    : money(hh.outstanding ?? hh.balance)}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
