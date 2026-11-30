import React, { useEffect, useMemo, useRef, useState } from "react";
import { Mic, MicOff, Volume2, VolumeX, Wallet, TrendingUp, Users, Receipt, ArrowUpRight, ArrowDownLeft, Plus, Check, X, Sparkles, Search, ChevronRight, Activity, CircleHelp } from "lucide-react";

const money = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const API = "";

export default function App() {
  const [dashboard,setDashboard] = useState({total_outstanding:0,collected_today:0,credit_today:0,expenses_today:0});
  const [customers,setCustomers] = useState([]);
  const [transactions,setTransactions] = useState([]);
  const [command,setCommand] = useState("");
  const [draft,setDraft] = useState(null);
  const [message,setMessage] = useState("Good morning! Tell me what happened in your shop.");
  const [listening,setListening] = useState(false);
  const [voiceMuted,setVoiceMuted] = useState(false);
  const [busy,setBusy] = useState(false);
  const [tab,setTab] = useState("overview");
  const [query,setQuery] = useState("");
  const recognition = useRef(null);
  const voiceMutedRef = useRef(false);
  const listenSession = useRef(0);
  const interimCaptured = useRef(false);

  async function load() {
    try {
      const [d,c,t] = await Promise.all([
        fetch(`${API}/api/dashboard`).then(r=>r.json()),
        fetch(`${API}/api/customers`).then(r=>r.json()),
        fetch(`${API}/api/transactions`).then(r=>r.json())
      ]);
      setDashboard(d); setCustomers(c); setTransactions(t);
    } catch(e) { setMessage("Can't reach the local ledger. Check that the app is running."); }
  }
  function stopSpeech() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }

  function abortRecognition() {
    listenSession.current += 1;
    const rec = recognition.current;
    recognition.current = null;
    if (!rec) return;
    rec.onresult = null;
    rec.onerror = null;
    rec.onend = null;
    try {
      rec.abort();
    } catch (e) {
      try { rec.stop(); } catch (_) {}
    }
  }

  useEffect(()=>{
    load();
    return () => {
      abortRecognition();
      stopSpeech();
    };
  },[]);

  function speak(text) {
    if (voiceMutedRef.current || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-IN";
    utterance.rate = 0.96;
    window.speechSynthesis.speak(utterance);
  }

  function toggleVoiceMute() {
    const next = !voiceMutedRef.current;
    voiceMutedRef.current = next;
    setVoiceMuted(next);
    if (next) stopSpeech();
  }

  function stopListening(silent = false) {
    abortRecognition();
    stopSpeech();
    setListening(false);
    if (interimCaptured.current) {
      interimCaptured.current = false;
      setCommand("");
    }
    if (!silent) {
      setMessage("Microphone stopped.");
    }
  }

  function startListening() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setMessage("Voice recognition isn't available in this browser. Try Chrome, or type a command below.");
      speak("Voice recognition is not available in this browser. You can type your command instead.");
      return;
    }
    if (recognition.current) {
      stopListening(true);
    }
    stopSpeech();
    interimCaptured.current = false;
    const sessionId = ++listenSession.current;
    const rec = new SpeechRecognition();
    rec.lang = "en-IN";
    rec.interimResults = true;
    rec.continuous = false;
    recognition.current = rec;
    setListening(true);
    setMessage("I'm listening. Speak naturally…");
    rec.onresult = (event) => {
      if (recognition.current !== rec || listenSession.current !== sessionId) return;
      let finalText = "";
      for (let i=event.resultIndex;i<event.results.length;i++) {
        const transcript = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalText += transcript;
        else {
          interimCaptured.current = true;
          setCommand(transcript);
        }
      }
      if (finalText) {
        interimCaptured.current = false;
        setCommand(finalText);
        prepare(finalText, sessionId);
      }
    };
    rec.onerror = (event) => {
      if (recognition.current !== rec || listenSession.current !== sessionId) return;
      recognition.current = null;
      setListening(false);
      if (event.error === "aborted") return;
      setMessage(event.error === "not-allowed" ? "Microphone permission is blocked. Allow microphone access in your browser." : "I couldn't hear that clearly. Please try again or type your command.");
    };
    rec.onend = () => {
      if (recognition.current !== rec || listenSession.current !== sessionId) return;
      recognition.current = null;
      setListening(false);
    };
    try { rec.start(); } catch(e) { recognition.current = null; setListening(false); setMessage("Microphone is already active. Please try again."); }
  }

  async function prepare(text = command, voiceSessionId = null) {
    if (!text.trim()) return;
    const isStaleVoice = () => voiceSessionId !== null && listenSession.current !== voiceSessionId;
    if (isStaleVoice()) return;
    setBusy(true); setDraft(null);
    try {
      const response = await fetch(`${API}/api/interpret`, {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({text})
      });
      const data = await response.json();
      if (isStaleVoice()) return;
      if (!response.ok) throw new Error(data.detail || "I couldn't understand that command.");
      if (data.action === "summary") {
        const s = await fetch(`${API}/api/summary`).then(r=>r.json());
        if (isStaleVoice()) return;
        const spoken = `Today's collections are ${s.collected_today} rupees. New credit is ${s.credit_today} rupees. Expenses are ${s.expenses_today} rupees. Total outstanding is ${s.total_outstanding} rupees.`;
        setMessage(spoken); speak(spoken); setTab("overview");
      } else if (data.action === "balance") {
        const name = customers.find(c=>text.toLowerCase().includes(c.name.toLowerCase()))?.name;
        if (!name) throw new Error("Please say the customer's name, for example: What is Ramesh's balance?");
        const person = customers.find(c=>c.name.toLowerCase()===name.toLowerCase());
        const spoken = `${name} has an outstanding balance of ${money(person?.balance)}.`;
        setMessage(spoken); speak(spoken);
      } else {
        setDraft(data);
        setMessage("Please check the details. I will save this only after you confirm.");
        speak(data.message + " Please confirm on screen.");
      }
    } catch(e) {
      if (isStaleVoice()) return;
      setMessage(e.message);
      speak(e.message);
    } finally { setBusy(false); }
  }

  async function confirmTransaction() {
    if (!draft) return;
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/transactions`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({customer:draft.customer,kind:draft.kind,amount:draft.amount,note:draft.note || ""})
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save transaction.");
      const result = draft.customer
        ? `${draft.customer}'s account is updated. The new outstanding balance is ${money(data.balance)}.`
        : `Your expense of ${money(draft.amount)} has been recorded.`;
      setDraft(null); setCommand(""); setMessage(result); speak(result); await load();
    } catch(e) { setMessage(e.message); }
    finally { setBusy(false); }
  }

  const filteredCustomers = useMemo(()=>customers.filter(c=>c.name.toLowerCase().includes(query.toLowerCase())),[customers,query]);
  const greeting = new Date().getHours()<12 ? "Good morning" : new Date().getHours()<17 ? "Good afternoon" : "Good evening";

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
      <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> {tab[0].toUpperCase()+tab.slice(1)}</div><div className="top-actions"><span className="today-label">{new Date().toLocaleDateString("en-IN",{weekday:"short",day:"numeric",month:"short",year:"numeric"})}</span><div className="status-pill"><i/> Ledger synced</div></div></header>
      <div className="content">
        <section className="welcome-row"><div><div className="eyebrow">YOUR BUSINESS AT A GLANCE</div><h1>{greeting}, shopkeeper <span>✦</span></h1><p>Here's what's happening with your business today.</p></div><button className="secondary-button" onClick={load}><Activity size={16}/> Refresh data</button></section>

        <section className="voice-card">
          <div className="voice-copy"><div className="voice-kicker"><Sparkles size={14}/> YOUR VOICE ASSISTANT</div><h2>Say it. <em>We'll handle it.</em></h2><p>Record credit, collect payments or check balances — just speak naturally.</p>
            <div className="voice-status"><span className={listening?"pulse-dot":""}/>{message}</div>
            <div className="command-row"><input value={command} onChange={e=>{interimCaptured.current=false;setCommand(e.target.value);}} onKeyDown={e=>e.key==="Enter"&&prepare()} placeholder='Try "Ramesh credit 500" or "Ramesh paid 300"'/><button onClick={()=>prepare()} disabled={busy || !command.trim()}>{busy?"Working…":"Process command"} <ArrowUpRight size={16}/></button></div>
          </div>
          <div className="mic-area"><div className={`sound-ring ${listening?"listening":""}`}><div className="sound-ring-inner"><button type="button" className="mic-button" onClick={listening?()=>stopListening():startListening} aria-label={listening?"Stop listening":"Start voice input"}>{listening?<MicOff size={29}/>:<Mic size={29}/>}</button></div></div><b>{listening?"Listening…":"Tap to speak"}</b><small>English · en-IN</small><div className="voice-wave"><i/><i/><i/><i/><i/><i/><i/><i/><i/></div><button type="button" className={`voice-mute-button ${voiceMuted?"muted":""}`} onClick={toggleVoiceMute} aria-pressed={voiceMuted} aria-label={voiceMuted?"Unmute voice replies":"Mute voice replies"}>{voiceMuted?<VolumeX size={13}/>:<Volume2 size={13}/>} {voiceMuted?"Voice muted":"Mute voice"}</button></div>
        </section>

        {draft && <section className="confirm-card"><div className="confirm-heading"><div className="confirm-icon"><Receipt size={19}/></div><div><b>Review before saving</b><small>Check the details carefully. Nothing is saved yet.</small></div><span className="pending-tag">PENDING</span></div><div className="confirm-details"><div><small>TRANSACTION</small><b>{draft.kind==="credit"?"Credit added":draft.kind==="payment"?"Payment received":"Business expense"}</b></div><div><small>{draft.customer?"CUSTOMER":"AMOUNT"}</small><b>{draft.customer || "Shop expense"}</b></div><div><small>AMOUNT</small><strong>{money(draft.amount)}</strong></div>{draft.customer&&<div><small>NEW BALANCE</small><strong>{money(draft.new_balance)}</strong></div>}</div><div className="confirm-actions"><button className="cancel-button" onClick={()=>{setDraft(null);setMessage("Cancelled. No changes were made.");}}><X size={16}/> Cancel</button><button className="save-button" onClick={confirmTransaction} disabled={busy}><Check size={17}/> {busy?"Saving…":"Confirm & save"}</button></div></section>}

        {tab==="overview" && <>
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

function Stat({icon,label,value,note,tone}) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}>{icon}</div><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-note">{note}</div></div>;
}
function CustomerList({customers,detailed=false}) {
  if(!customers.length) return <div className="empty">No customers found.</div>;
  return <div className="customer-list">{customers.map((c,i)=><div className="customer-row" key={c.id}><div className={`customer-avatar avatar-${i%5}`}>{c.name.slice(0,1)}</div><div className="customer-info"><b>{c.name}</b><small>{detailed?"Customer account":"Regular customer"}</small></div><div className="customer-balance"><b>{money(c.balance)}</b><small>Outstanding</small></div>{detailed&&<span className="account-label">ACTIVE</span>}</div>)}</div>;
}
function TransactionList({transactions,detailed=false}) {
  if(!transactions.length) return <div className="empty">No transactions yet. Try recording one by voice.</div>;
  return <div className="transaction-list">{transactions.map(t=><div className="transaction-row" key={t.id}><div className={`transaction-icon ${t.kind}`}>{t.kind==="credit"?<ArrowUpRight size={17}/>:t.kind==="payment"?<ArrowDownLeft size={17}/>:<Receipt size={17}/>}</div><div className="transaction-info"><b>{t.customer_name || "Shop expense"}</b><small>{t.note || t.kind} · {new Date(t.created_at).toLocaleTimeString("en-IN",{hour:"2-digit",minute:"2-digit"})}</small></div><div className={`transaction-amount ${t.kind}`}>{t.kind==="credit"?"+":t.kind==="payment"?"−":"−"}{money(t.amount)}</div>{detailed&&<span className="kind-label">{t.kind}</span>}</div>)}</div>;
}
