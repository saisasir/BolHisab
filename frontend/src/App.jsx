import React, { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { Mic, MicOff, Volume2, VolumeX, Wallet, Users, Receipt, ArrowUpRight, ArrowDownLeft, Check, X, Sparkles, Search, ChevronRight, Activity, CircleHelp } from "lucide-react";
import {
  getCustomers,
  getDashboard,
  getHealth,
  getTransactions,
  interpretText,
  saveTransaction,
  undoTransaction,
} from "./api";
import {
  reviewReducer,
  initialState,
  newIdempotencyKey,
  validateDraftEdit,
  STATUS,
  UNDO_WINDOW_MS,
} from "./reviewMachine";
import { createVoiceSession } from "./voice";
import { spokenRupees, browserSpeaker } from "./speech";

const IST = "Asia/Kolkata";
const KIND_LABEL = { credit: "Credit added", payment: "Payment received", expense: "Business expense" };
const EXAMPLES = ['"Ramesh credit 500"', '"Ramesh paid 300"', '"Record 250 expense for vegetables"'];
const VOICE_UNAVAILABLE_LABEL = "Voice is unavailable in this browser. Typing or Wispr Flow dictation into the command box works.";

const money = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });

/** Times from the API. Round 2 rows have no offset, so they are read as IST. */
function formatIstTime(createdAt) {
  let value = String(createdAt);
  if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(value)) value += "+05:30";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit" }).format(date);
}

function draftSpeech(draft) {
  const amount = spokenRupees(draft.amount ?? draft.amountText);
  if (draft.kind === "expense") return `Record an expense of ${amount}. Please confirm on screen.`;
  if (draft.kind === "payment") return `Record ${amount} received from ${draft.customer}. Please confirm on screen.`;
  return `Add ${amount} credit to ${draft.customer}. Please confirm on screen.`;
}

function savedSpeech(draft, result) {
  if (draft.kind === "expense") return `Your expense of ${spokenRupees(result.amount)} has been recorded.`;
  return `${draft.customer}'s account is updated. The new balance is ${spokenRupees(result.balance)}.`;
}

function projectedBalance(draft, customers) {
  if (!draft || draft.kind === "expense") return null;
  const name = String(draft.customer || "").trim().toLowerCase();
  const found = customers.find((c) => c.name.toLowerCase() === name);
  const base = found ? found.balance : 0;
  const amount = Number(draft.amountText);
  if (!Number.isFinite(amount)) return null;
  return draft.kind === "credit" ? base + amount : base - amount;
}

export default function App() {
  const [dashboard, setDashboard] = useState({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
  const [customers, setCustomers] = useState([]);
  const [transactions, setTransactions] = useState([]);
  const [dataState, setDataState] = useState("loading");
  const [dataError, setDataError] = useState("");
  const [storageMode, setStorageMode] = useState("persistent");
  const [flow, dispatch] = useReducer(reviewReducer, undefined, initialState);
  const [command, setCommand] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const [voiceMuted, setVoiceMuted] = useState(false);
  const [notice, setNotice] = useState("");
  const [nowTick, setNowTick] = useState(0);
  const [tab, setTab] = useState("overview");
  const [query, setQuery] = useState("");

  const inFlight = useRef(false);
  const mutedRef = useRef(false);
  const latest = useRef({});

  const speaker = useMemo(() => browserSpeaker(() => mutedRef.current), []);
  const voice = useMemo(
    () => createVoiceSession((event) => latest.current.onVoice(event)),
    []
  );
  const voiceSupported = voice.supported;

  // Each request is checked on its own. A failed request keeps the last valid data.
  async function load() {
    setDataState((previous) => (previous === "synced" ? previous : "loading"));
    const [d, c, t] = await Promise.allSettled([getDashboard(), getCustomers(), getTransactions(20)]);
    if (d.status === "fulfilled") setDashboard(d.value);
    if (c.status === "fulfilled") setCustomers(c.value);
    if (t.status === "fulfilled") setTransactions(t.value);

    const failures = [d, c, t].filter((result) => result.status === "rejected");
    if (failures.length > 0) {
      setDataState("offline");
      setDataError(failures[0].reason?.message || "Could not load the ledger.");
    } else {
      setDataState("synced");
      setDataError("");
    }
  }

  useEffect(() => {
    load();
    getHealth()
      .then((health) => setStorageMode(health.storage_mode))
      .catch(() => {});
    return () => {
      voice.stop();
      speaker.cancel();
    };
    // Runs once on mount. `load`, `voice` and `speaker` are stable for the page lifetime.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Refresh customer balances whenever a review card opens, for the projected balance.
  const reviewing = flow.status === STATUS.REVIEWING;
  useEffect(() => {
    if (reviewing) {
      getCustomers()
        .then(setCustomers)
        .catch(() => {});
    }
  }, [reviewing]);

  // Countdown for the undo window. The reducer closes the window when it expires.
  useEffect(() => {
    if (flow.status !== STATUS.SAVED) return undefined;
    setNowTick(Date.now());
    const id = setInterval(() => {
      const current = Date.now();
      setNowTick(current);
      if (current >= flow.undoUntil) dispatch({ type: "UNDO_EXPIRED" });
    }, 1000);
    return () => clearInterval(id);
  }, [flow.status, flow.undoUntil]);

  function speakMessage(text) {
    speaker.speak(text);
  }

  async function submitCommand(raw) {
    const text = String(raw ?? "").trim();
    if (!text || inFlight.current) return;
    inFlight.current = true;
    setNotice("");
    dispatch({ type: "SUBMIT", text });
    try {
      const result = await interpretText(text);
      dispatch({ type: "INTERPRET_OK", result, key: newIdempotencyKey() });
      if (result.action === "transaction") {
        speakMessage(draftSpeech(result));
      } else if (result.action === "balance") {
        const spoken = result.customers
          .map((c) => `${c.name} has an outstanding balance of ${spokenRupees(c.balance)}.`)
          .join(" ");
        speakMessage(spoken);
      } else if (result.action === "summary") {
        setTab("overview");
        speakMessage(
          `Today's collections are ${spokenRupees(result.collected_today)}. New credit is ${spokenRupees(result.credit_today)}. Expenses are ${spokenRupees(result.expenses_today)}. Total outstanding is ${spokenRupees(result.total_outstanding)}.`
        );
      } else {
        speakMessage(result.message);
      }
    } catch (err) {
      dispatch({ type: "INTERPRET_ERR", message: err.message });
      speakMessage(err.message);
    } finally {
      inFlight.current = false;
    }
  }

  latest.current.submit = submitCommand;
  latest.current.onVoice = (event) => {
    switch (event.type) {
      case "listening":
        dispatch({ type: "VOICE_START", token: event.token });
        setListening(true);
        setVoiceError("");
        break;
      case "interim":
        setCommand(event.text);
        break;
      case "final":
        setListening(false);
        setCommand(event.text);
        latest.current.submit(event.text);
        break;
      case "error":
        setListening(false);
        setVoiceError(event.message);
        speakMessage(event.message);
        break;
      case "unavailable":
        setVoiceError(event.message);
        break;
      case "ended":
        setListening(false);
        break;
      default:
        break;
    }
  };

  function startVoice() {
    speaker.cancel();
    voice.start();
  }

  function toggleListening() {
    if (listening) {
      voice.stop();
      setListening(false);
      return;
    }
    startVoice();
  }

  function toggleVoiceMute() {
    const next = !mutedRef.current;
    mutedRef.current = next;
    setVoiceMuted(next);
    if (next) speaker.cancel();
  }

  function editDraft(field, value) {
    dispatch({ type: "EDIT", field, value, key: newIdempotencyKey() });
  }

  async function confirmDraft() {
    const draft = flow.draft;
    if (!draft || inFlight.current) return;
    const check = validateDraftEdit(draft);
    if (!check.canConfirm) return;
    inFlight.current = true;
    setNotice("");
    dispatch({ type: "CONFIRM" });
    const body = {
      kind: draft.kind,
      amount: check.amount,
      customer: draft.kind === "expense" ? null : draft.customer.trim(),
      note: draft.note || "",
    };
    try {
      const result = await saveTransaction(body, draft.idempotencyKey);
      const message = draft.kind === "expense"
        ? `Your expense of ${money(result.amount)} has been recorded.`
        : `${draft.customer}'s account is updated. The new balance is ${money(result.balance)}.`;
      dispatch({ type: "SAVE_OK", result, now: Date.now(), message });
      setCommand("");
      speakMessage(savedSpeech(draft, result));
      await load();
    } catch (err) {
      const discard = err.status === 409 && String(err.message).includes("already undone");
      let message = err.message;
      if (err.kind === "timeout") {
        message += " Check the transaction list before confirming again.";
      }
      dispatch({
        type: "SAVE_ERR",
        message,
        httpStatus: err.status ?? null,
        key: newIdempotencyKey(),
        discard,
      });
      speakMessage(message);
    } finally {
      inFlight.current = false;
    }
  }

  function cancelDraft() {
    dispatch({ type: "CANCEL" });
    speaker.cancel();
  }

  async function undoSave() {
    const saved = flow.saved;
    if (!saved || inFlight.current) return;
    inFlight.current = true;
    setNotice("");
    try {
      const result = await undoTransaction(saved.id);
      const message = saved.customer
        ? `Undone. ${saved.customer}'s balance is now ${money(result.balance)}.`
        : "Undone. The expense was removed.";
      dispatch({ type: "UNDO_OK", message, balance: result.balance });
      speakMessage(message);
      await load();
    } catch (err) {
      if (err.status === 404 || err.status === 409) dispatch({ type: "UNDO_EXPIRED" });
      setNotice(err.message);
    } finally {
      inFlight.current = false;
    }
  }

  const filteredCustomers = useMemo(
    () => customers.filter((c) => c.name.toLowerCase().includes(query.toLowerCase())),
    [customers, query]
  );
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const welcome = `${greeting}! Tell me what happened in your shop.`;
  const working = flow.status === STATUS.INTERPRETING || flow.status === STATUS.SAVING;
  const secondsLeft = flow.undoUntil && nowTick
    ? Math.max(0, Math.ceil((flow.undoUntil - nowTick) / 1000))
    : UNDO_WINDOW_MS / 1000;
  const ledgerEmpty = dataState === "synced" && customers.length === 0 && transactions.length === 0;

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">B</div><div><strong>BolHisab</strong><span>YOUR SHOP, IN YOUR WORDS</span></div></div>
      <div className="shop-switch"><div className="shop-avatar">S</div><div><b>Sai's General Store</b><small>Demo shop · India</small></div><ChevronRight size={16}/></div>
      <nav>
        <button className={tab==="overview"?"active":""} onClick={()=>setTab("overview")}><Activity size={18}/> Overview</button>
        <button className={tab==="customers"?"active":""} onClick={()=>setTab("customers")}><Users size={18}/> Customers</button>
        <button className={tab==="transactions"?"active":""} onClick={()=>setTab("transactions")}><Receipt size={18}/> Transactions</button>
      </nav>
      <div className="sidebar-bottom"><div className="help-icon"><CircleHelp size={17}/></div><div><b>Need a hand?</b><small>Just ask BolHisab by voice.</small></div></div>
      <div className="profile"><div className="profile-avatar">SK</div><div><b>Shop owner</b><small>Free prototype</small></div><span className="online-dot"/></div>
    </aside>

    <main className="main">
      <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> {tab[0].toUpperCase()+tab.slice(1)}</div><div className="top-actions"><span className="today-label">{new Date().toLocaleDateString("en-IN",{timeZone:IST,weekday:"short",day:"numeric",month:"short",year:"numeric"})}</span>{dataState === "synced" ? <div className="status-pill"><i/> Ledger synced</div> : dataState === "offline" ? <div className="status-pill warning" role="status"><i/> Offline – data may be out of date</div> : <div className="status-pill"><i/> Loading ledger…</div>}</div></header>
      <div className="content">
        {dataState === "offline" && <div className="data-banner" role="alert"><span>{dataError}</span><button type="button" onClick={load}>Try again</button></div>}
        {storageMode === "ephemeral" && <div className="storage-notice" role="note">Demo data may reset. This deployment keeps the ledger in temporary storage.</div>}
        <section className="welcome-row"><div><div className="eyebrow">YOUR BUSINESS AT A GLANCE</div><h1>{greeting}, shopkeeper <span>✦</span></h1><p>Here's what's happening with your business today.</p></div><button className="secondary-button" onClick={load}><Activity size={16}/> Refresh data</button></section>

        <section className="voice-card">
          <div className="voice-copy"><div className="voice-kicker"><Sparkles size={14}/> YOUR VOICE ASSISTANT</div><h2>Say it. <em>We'll handle it.</em></h2><p>Record credit, collect payments or check balances — just speak naturally.</p>
            <div className="voice-status" role="status"><span className={listening?"pulse-dot":""}/>{flow.message || welcome}</div>
            {voiceError && <div className="voice-error" role="alert"><span>{voiceError}</span>{voiceSupported && <button type="button" onClick={startVoice}>Try again</button>}</div>}
            <div className="command-row"><input aria-label="Command" value={command} onChange={e=>setCommand(e.target.value)} onKeyDown={e=>{ if (e.key==="Enter") submitCommand(command); }} placeholder='Try "Ramesh credit 500" or "Ramesh paid 300"' disabled={working}/><button type="button" onClick={()=>submitCommand(command)} disabled={working || !command.trim()}>{flow.status===STATUS.INTERPRETING?"Working…":"Process command"} <ArrowUpRight size={16}/></button></div>
          </div>
          <div className="mic-area"><div className={`sound-ring ${listening?"listening":""}`}><div className="sound-ring-inner"><button type="button" className="mic-button" onClick={toggleListening} disabled={!voiceSupported} aria-label={!voiceSupported?"Voice unavailable":listening?"Stop listening":"Start voice input"}>{listening?<MicOff size={29}/>:<Mic size={29}/>}</button></div></div><b>{listening?"Listening…":voiceSupported?"Tap to speak":"Voice unavailable"}</b><small>{voiceSupported?"English · en-IN":VOICE_UNAVAILABLE_LABEL}</small><div className="voice-wave"><i/><i/><i/><i/><i/><i/><i/><i/><i/></div><button type="button" className={`voice-mute-button ${voiceMuted?"muted":""}`} onClick={toggleVoiceMute} aria-pressed={voiceMuted} aria-label={voiceMuted?"Unmute voice replies":"Mute voice replies"}>{voiceMuted?<VolumeX size={13}/>:<Volume2 size={13}/>} {voiceMuted?"Voice muted":"Mute voice"}</button></div>
        </section>

        {notice && <p className="notice" role="alert">{notice}</p>}

        {(flow.status === STATUS.REVIEWING || flow.status === STATUS.SAVING) && flow.draft && (
          <ReviewCard
            draft={flow.draft}
            busy={flow.status === STATUS.SAVING}
            projected={projectedBalance(flow.draft, customers)}
            onEdit={editDraft}
            onConfirm={confirmDraft}
            onCancel={cancelDraft}
          />
        )}

        {flow.status === STATUS.SAVED && flow.saved && (
          <section className="saved-card" role="status">
            <span>Entry saved.</span>
            <button type="button" onClick={undoSave}>Undo ({secondsLeft}s)</button>
          </section>
        )}

        {flow.answer && <AnswerCard answer={flow.answer} onChoose={setCommand} />}

        {tab==="overview" && <>
          {ledgerEmpty && <section className="empty-ledger"><b>Your ledger is empty.</b><p>Try saying or typing one of these: {EXAMPLES.join(", ")}.</p></section>}
          <section className="stats-grid">
            <Stat icon={<Wallet/>} label="Total outstanding" value={money(dashboard.total_outstanding)} note="Across all customers" tone="green"/>
            <Stat icon={<ArrowDownLeft/>} label="Collected today" value={money(dashboard.collected_today)} note="Payments received" tone="blue"/>
            <Stat icon={<ArrowUpRight/>} label="New credit today" value={money(dashboard.credit_today)} note="Added to customer accounts" tone="amber"/>
            <Stat icon={<Receipt/>} label="Expenses today" value={money(dashboard.expenses_today)} note="Business spending" tone="rose"/>
          </section>
          <div className="section-grid"><section className="panel"><div className="panel-heading"><div><h3>Recent transactions</h3><p>Your latest business activity</p></div><button className="text-button" onClick={()=>setTab("transactions")}>View all <ChevronRight size={15}/></button></div><TransactionList transactions={transactions.slice(0,5)}/></section>
          <section className="panel"><div className="panel-heading"><div><h3>Customer accounts</h3><p>People who owe your shop</p></div><button className="text-button" onClick={()=>setTab("customers")}>All customers <ChevronRight size={15}/></button></div><CustomerList customers={customers.slice(0,5)}/></section></div>
        </>}
        {tab==="customers" && <section className="panel full-panel"><div className="panel-heading"><div><h3>Customer ledger</h3><p>Track every customer's outstanding balance</p></div><div className="search-box"><Search size={16}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search customers"/></div></div><CustomerList customers={filteredCustomers} detailed/></section>}
        {tab==="transactions" && <section className="panel full-panel"><div className="panel-heading"><div><h3>All transactions</h3><p>A clear record of credits, payments and expenses</p></div><span className="count-pill">{transactions.length} records</span></div><TransactionList transactions={transactions} detailed/></section>}
        <footer>BolHisab <span>·</span> Built for India's small businesses <span>·</span> Prototype v1.0</footer>
      </div>
    </main>
  </div>;
}

function ReviewCard({ draft, busy, projected, onEdit, onConfirm, onCancel }) {
  const check = validateDraftEdit(draft);
  const needsCustomer = draft.kind === "credit" || draft.kind === "payment";
  const isNew = Boolean(draft.customerIsNew) && needsCustomer;
  return <section className="confirm-card" aria-label="Review before saving">
    <div className="confirm-heading"><div className="confirm-icon"><Receipt size={19}/></div><div><b>Review before saving</b><small>Check the details carefully. Nothing is saved yet.</small></div><span className="pending-tag">PENDING</span></div>
    {draft.transcript && <p className="transcript">You said: “{draft.transcript}”</p>}
    <div className="confirm-details">
      <label><small>TRANSACTION</small>
        <select value={draft.kind} disabled={busy} onChange={e=>onEdit("kind", e.target.value)}>
          <option value="credit">Credit added</option>
          <option value="payment">Payment received</option>
          <option value="expense">Business expense</option>
        </select>
      </label>
      {needsCustomer ? <label><small>CUSTOMER</small>
          <input value={draft.customer} disabled={busy} onChange={e=>onEdit("customer", e.target.value)} aria-invalid={Boolean(check.errors.customer)}/>
          {isNew && <span className="new-customer-label">New customer</span>}
          {check.errors.customer && <span className="field-error">{check.errors.customer}</span>}
        </label>
        : <div><small>TYPE</small><b>{KIND_LABEL.expense}</b></div>}
      <label><small>AMOUNT</small>
        <input inputMode="decimal" value={draft.amountText} disabled={busy} onChange={e=>onEdit("amountText", e.target.value)} aria-invalid={Boolean(check.errors.amount)}/>
        {check.errors.amount && <span className="field-error">{check.errors.amount}</span>}
      </label>
      <label><small>NOTE</small>
        <input value={draft.note} disabled={busy} maxLength={200} onChange={e=>onEdit("note", e.target.value)}/>
      </label>
    </div>
    {needsCustomer && projected !== null && <p className="projection">After saving: <strong>{money(projected)}</strong> <small>(as of last refresh)</small></p>}
    <div className="confirm-actions">
      <button className="cancel-button" type="button" onClick={onCancel} disabled={busy}><X size={16}/> Cancel</button>
      <button className="save-button" type="button" onClick={onConfirm} disabled={busy || !check.canConfirm}><Check size={17}/> {busy?"Saving…":"Confirm & save"}</button>
    </div>
  </section>;
}

function AnswerCard({ answer, onChoose }) {
  if (answer.action === "balance") {
    return <section className="answer-card">{answer.customers.map((c)=><div key={c.name} className="answer-row"><b>{c.name}</b><strong>{money(c.balance)}</strong></div>)}</section>;
  }
  if (answer.action === "summary") {
    return <section className="answer-card">
      <div className="answer-row"><b>Collected today</b><strong>{money(answer.collected_today)}</strong></div>
      <div className="answer-row"><b>New credit</b><strong>{money(answer.credit_today)}</strong></div>
      <div className="answer-row"><b>Expenses</b><strong>{money(answer.expenses_today)}</strong></div>
      <div className="answer-row"><b>Total outstanding</b><strong>{money(answer.total_outstanding)}</strong></div>
    </section>;
  }
  if (answer.action === "clarify" && answer.options.length > 0) {
    return <section className="answer-card"><p>{answer.message}</p>{answer.options.map((option)=><button key={option} type="button" className="option-chip" onClick={()=>onChoose(option)}>{option}</button>)}</section>;
  }
  return null;
}

function Stat({icon,label,value,note,tone}) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}>{icon}</div><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-note">{note}</div></div>;
}
function CustomerList({customers,detailed=false}) {
  if(!customers.length) return <div className="empty">No customers found.</div>;
  return <div className="customer-list">{customers.map((c,i)=><div className="customer-row" key={c.id}><div className={`customer-avatar avatar-${i%5}`}>{c.name.slice(0,1)}</div><div className="customer-info"><b>{c.name}</b><small>{detailed?"Customer account":"Regular customer"}</small></div><div className="customer-balance"><b>{money(c.balance)}</b><small>Outstanding</small></div>{detailed&&<span className="account-label">ACTIVE</span>}</div>)}</div>;
}
function TransactionList({transactions,detailed=false}) {
  if(!transactions.length) return <div className="empty">No transactions yet. Try recording one by voice.</div>;
  return <div className="transaction-list">{transactions.map(t=><div className="transaction-row" key={t.id}><div className={`transaction-icon ${t.kind}`}>{t.kind==="credit"?<ArrowUpRight size={17}/>:t.kind==="payment"?<ArrowDownLeft size={17}/>:<Receipt size={17}/>}</div><div className="transaction-info"><b>{t.customer_name || "Shop expense"}</b><small>{t.note || t.kind} · {formatIstTime(t.created_at)}</small></div><div className={`transaction-amount ${t.kind}`}>{t.kind==="credit"?"+":"−"}{money(t.amount)}</div>{detailed&&<span className="kind-label">{t.kind}</span>}</div>)}</div>;
}
