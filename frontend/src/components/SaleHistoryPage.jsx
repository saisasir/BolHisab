import React, { useCallback, useEffect, useState } from "react";
import { Eye, Plus, Receipt, Search } from "lucide-react";
import { useTranslation } from "react-i18next";
import { getSales } from "../api";
import { formatDateIST, formatTimeIST } from "../i18n/locales";
import ReceiptView from "./ReceiptView";
import SaleDetailView from "./SaleDetailView";

export default function SaleHistoryPage({
  money,
  locale,
  role = "owner",
  initialSaleId = null,
  initialMode = "detail", // "detail" | "receipt"
  onNewSale,
  onSelectSaleId,
  onSelectReceiptId,
  onBackToList,
  onSalesChanged,
}) {
  const { t } = useTranslation(["sales", "common"]);
  const [selectedId, setSelectedId] = useState(initialSaleId);
  const [viewMode, setViewMode] = useState(initialMode);

  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [paymentMethod, setPaymentMethod] = useState("all");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setSelectedId(initialSaleId);
    setViewMode(initialMode || "detail");
  }, [initialSaleId, initialMode]);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getSales({
        q,
        status,
        paymentMethod,
        startDate,
        endDate,
        page: 1,
        pageSize: 50,
      });
      setRows(res.items || []);
      setTotal(Number(res.total || 0));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [q, status, paymentMethod, startDate, endDate]);

  useEffect(() => {
    if (!selectedId) {
      loadList();
    }
  }, [selectedId, loadList]);

  if (selectedId && viewMode === "receipt") {
    return (
      <ReceiptView
        saleId={selectedId}
        money={money}
        locale={locale}
        onBack={() => {
          setViewMode("detail");
          onSelectSaleId?.(selectedId);
        }}
      />
    );
  }

  if (selectedId) {
    return (
      <SaleDetailView
        saleId={selectedId}
        money={money}
        locale={locale}
        role={role}
        onBack={() => {
          setSelectedId(null);
          if (onBackToList) onBackToList();
        }}
        onOpenReceipt={(id) => {
          setViewMode("receipt");
          onSelectReceiptId?.(id);
        }}
        onSalesChanged={async () => {
          await loadList();
          await onSalesChanged?.();
        }}
      />
    );
  }

  return (
    <div className="sales-history-stack" data-testid="sales-history-page">
      <div className="welcome-row">
        <div>
          <h1>{t("sales:salesTitle")}</h1>
          <p>{t("sales:salesSubtitle")}</p>
        </div>
        {onNewSale && (
          <button type="button" className="save-button" onClick={onNewSale}>
            <Plus size={15} /> New Bill
          </button>
        )}
      </div>

      <section className="panel">
        <div className="sales-filter-bar">
          <div className="search-box">
            <Search size={14} />
            <input
              aria-label="Search sales"
              placeholder="Bill #, customer, notes..."
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <select aria-label="Filter sale status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="all">All Statuses</option>
            <option value="posted">Posted</option>
            <option value="reversed">Reversed</option>
          </select>
          <select
            aria-label="Filter payment method"
            value={paymentMethod}
            onChange={(e) => setPaymentMethod(e.target.value)}
          >
            <option value="all">All Payment Types</option>
            <option value="cash">Cash</option>
            <option value="upi">UPI</option>
            <option value="card">Card</option>
            <option value="credit">Credit Sales</option>
          </select>
          <input
            aria-label="Start date"
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
          />
          <input
            aria-label="End date"
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
          />
          <span className="count-pill">{total} bills</span>
        </div>

        {error && <p className="notice">{error}</p>}

        {loading ? (
          <div className="empty">{t("common:loading")}</div>
        ) : rows.length === 0 ? (
          <div className="empty">No sales match these filters yet.</div>
        ) : (
          <div className="statement-table-wrap">
            <table className="statement-table">
              <thead>
                <tr>
                  <th>Bill #</th>
                  <th>Date</th>
                  <th>Account</th>
                  <th>Total</th>
                  <th>Paid</th>
                  <th>Outstanding</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className={row.is_reversed ? "row-reversed" : ""}>
                    <td>
                      <b>{row.reference_id}</b>
                    </td>
                    <td>
                      {formatDateIST(row.created_at, locale)} · {formatTimeIST(row.created_at, locale)}
                    </td>
                    <td>{row.household_name || row.customer_name || "Walk-in"}</td>
                    <td>
                      <b>{money(row.total)}</b>
                    </td>
                    <td>
                      {money(
                        row.net_completed_payments ??
                          Number(row.initial_paid || 0) +
                            Number(row.credit_collected || 0) -
                            Number(row.credit_refunded || 0)
                      )}
                    </td>
                    <td>
                      {row.sale_advance_paise > 0
                        ? `Adv ${money(row.sale_advance)}`
                        : money(row.outstanding_credit)}
                    </td>
                    <td>
                      <span className={`type-badge ${row.is_reversed ? "reversed-badge" : "individual"}`}>
                        {row.status}
                      </span>
                    </td>
                    <td>
                      <div className="pill-row">
                        <button
                          type="button"
                          className="option-chip"
                          onClick={() => {
                            setSelectedId(row.id);
                            setViewMode("detail");
                            onSelectSaleId?.(row.id);
                          }}
                        >
                          <Eye size={13} /> Detail
                        </button>
                        <button
                          type="button"
                          className="option-chip"
                          onClick={() => {
                            setSelectedId(row.id);
                            setViewMode("receipt");
                            onSelectReceiptId?.(row.id);
                          }}
                        >
                          <Receipt size={13} /> Receipt
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
