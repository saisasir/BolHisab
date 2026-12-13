import React, { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import {
  Activity,
  ArrowDownLeft,
  ArrowUpRight,
  Boxes,
  Check,
  CircleHelp,
  Home,
  LogOut,
  Mic,
  MicOff,
  Package,
  Receipt,
  Search,
  Settings,
  ShoppingCart,
  Sparkles,
  Truck,
  Users,
  Volume2,
  VolumeX,
  Wallet,
  ChevronRight,
} from "lucide-react";
import {
  MemoryRouter,
  Navigate,
  Route,
  Routes,
  useInRouterContext,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import { useTranslation } from "react-i18next";
import "./i18n";
import {
  createInventoryAdjustment,
  createPartialReturn,
  createSale,
  createStockArrival,
  getCustomers,
  getDashboard,
  getHealth,
  getTransactions,
  interpretText,
  saveTransaction,
  undoTransaction,
} from "./api";
import { AuthProvider, useAuth } from "./AuthContext";
import AuthScreen from "./components/AuthScreen";
import BillingPage from "./components/BillingPage";
import CustomersPage from "./components/CustomersPage";
import DuesCard from "./components/DuesCard";
import SummaryCard from "./components/SummaryCard";
import HouseholdsPage from "./components/HouseholdsPage";
import InventoryPage from "./components/InventoryPage";
import ProductsPage from "./components/ProductsPage";
import SaleHistoryPage from "./components/SaleHistoryPage";
import SettingsPage from "./components/SettingsPage";
import StockArrivalsPage from "./components/StockArrivalsPage";
import {
  formatCurrencyINR,
  formatDateIST,
  formatTimeIST,
  SUPPORTED_LOCALES,
} from "./i18n/locales";
import {
  initialState,
  newIdempotencyKey,
  reviewReducer,
  STATUS,
  UNDO_WINDOW_MS,
  validateDraftEdit,
} from "./reviewMachine";
import { browserSpeaker, spokenRupees } from "./speech";
import { createVoiceSession } from "./voice";
import { executeVoiceCommand, resolveVoiceCommand } from "./voiceCommands";
import {
  parseAmountCorrection,
  parseCustomerCorrection,
  parsePaymentCorrection,
  parseQuantityCorrection,
  resolveCustomerName,
  saleSpeech,
  saleTotalPaise,
} from "./draftCorrection";

const EXAMPLES = ['"Ramesh credit 500"', '"Ramesh paid 300"', '"Record 250 expense for vegetables"'];

function draftSpeech(draft, responseLang) {
  if (responseLang && responseLang !== "en-IN" && draft.message) {
    return draft.message;
  }
  const amount = spokenRupees(draft.amount ?? draft.amountText);
  if (draft.kind === "expense") return `Record an expense of ${amount}. Say yes to save, or no to cancel.`;
  if (draft.kind === "payment") return `Record ${amount} received from ${draft.customer}. Say yes to save, or no to cancel.`;
  return `Add ${amount} credit to ${draft.customer}. Say yes to save, or no to cancel.`;
}

function savedSpeech(draft, result, responseLang) {
  if (responseLang && responseLang !== "en-IN" && result.message) {
    return result.message;
  }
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

function WorkspaceShell() {
  const { t, i18n } = useTranslation([
    "common",
    "navigation",
    "dashboard",
    "customers",
    "transactions",
    "inventory",
    "sales",
    "voice",
    "settings",
    "validation",
  ]);
  const { user, stores, activeStore, activeStoreId, switchStore, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const params = useParams();
  const routeCustomerId = params.customerId ? Number(params.customerId) : null;
  const routeHouseholdId = params.householdId ? Number(params.householdId) : null;
  const routeProductId = params.productId ? Number(params.productId) : null;
  const routeSaleId = params.saleId ? Number(params.saleId) : null;
  const saleReceiptMode = location.pathname.endsWith("/receipt") ? "receipt" : "detail";

  const displayLocale = i18n.language || user?.display_language || "en-IN";
  const voiceInputLocale = user?.voice_input_language || "auto";
  const voiceResponseLocale = user?.voice_response_language || "en-IN";

  const tab = useMemo(() => {
    if (location.pathname.startsWith("/billing")) return "billing";
    if (location.pathname.startsWith("/sales")) return "sales";
    if (location.pathname.startsWith("/customers")) return "customers";
    if (location.pathname.startsWith("/households")) return "households";
    if (location.pathname.startsWith("/products")) return "products";
    if (location.pathname.startsWith("/inventory")) return "inventory";
    if (location.pathname.startsWith("/stock-arrivals")) return "stock-arrivals";
    if (location.pathname.startsWith("/transactions")) return "transactions";
    if (location.pathname.startsWith("/settings")) return "settings";
    return "overview";
  }, [location.pathname]);

  const [dashboard, setDashboard] = useState({
    total_outstanding: 0,
    collected_today: 0,
    credit_today: 0,
    expenses_today: 0,
  });
  const [customers, setCustomers] = useState([]);
  const [transactions, setTransactions] = useState([]);
  const [dataState, setDataState] = useState("loading");
  const [dataError, setDataError] = useState("");
  const [storageMode, setStorageMode] = useState("persistent");
  const [flow, dispatch] = useReducer(reviewReducer, undefined, initialState);
  const [command, setCommand] = useState("");
  const lastCommand = useRef("");
  const [listening, setListening] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const [voiceFeedback, setVoiceFeedback] = useState("");
  const [pendingVoiceAction, setPendingVoiceAction] = useState(null);
  const [ttsNotice, setTtsNotice] = useState("");
  const [voiceMuted, setVoiceMuted] = useState(false);
  const [notice, setNotice] = useState("");
  const [invDraft, setInvDraft] = useState(null);
  const [invBusy, setInvBusy] = useState(false);
  const [saleDraft, setSaleDraft] = useState(null);
  const [saleBusy, setSaleBusy] = useState(false);
  const [returnDraft, setReturnDraft] = useState(null);
  const [returnBusy, setReturnBusy] = useState(false);
  const [billingVoiceSeed, setBillingVoiceSeed] = useState(null);
  const [nowTick, setNowTick] = useState(0);

  const inFlight = useRef(false);
  const saleInFlight = useRef(false);
  const returnInFlight = useRef(false);
  const mutedRef = useRef(false);
  const latest = useRef({});
  const money = useCallback((n) => formatCurrencyINR(n, displayLocale), [displayLocale]);

  const speaker = useMemo(() => browserSpeaker(() => mutedRef.current, "en-IN"), []);
  const voice = useMemo(
    () => createVoiceSession((event) => latest.current.onVoice(event), { lang: "auto" }),
    []
  );
  const voiceSupported = voice.supported;

  useEffect(() => {
    voice.setLang(voiceInputLocale);
  }, [voice, voiceInputLocale]);

  useEffect(() => {
    speaker.setLang(voiceResponseLocale);
  }, [speaker, voiceResponseLocale]);

  const load = useCallback(async () => {
    setDataState((previous) => (previous === "synced" ? previous : "loading"));
    const [d, c, txs] = await Promise.allSettled([
      getDashboard(),
      getCustomers(),
      getTransactions(20),
    ]);
    if (d.status === "fulfilled") setDashboard(d.value);
    if (c.status === "fulfilled") setCustomers(c.value);
    if (txs.status === "fulfilled") setTransactions(txs.value);

    const failures = [d, c, txs].filter((result) => result.status === "rejected");
    if (failures.length > 0) {
      setDataState("offline");
      setDataError(failures[0].reason?.message || t("validation:networkError"));
    } else {
      setDataState("synced");
      setDataError("");
    }
  }, [t]);

  useEffect(() => {
    load();
    getHealth()
      .then((health) => setStorageMode(health.storage_mode))
      .catch(() => {});
  }, [load, activeStoreId]);

  useEffect(() => {
    return () => {
      voice.stop();
      speaker.cancel();
    };
  }, [voice, speaker]);

  const reviewing = flow.status === STATUS.REVIEWING;
  useEffect(() => {
    if (reviewing) {
      getCustomers()
        .then(setCustomers)
        .catch(() => {});
    }
  }, [reviewing]);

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
    const status = speaker.speakWithStatus(text, voiceResponseLocale);
    if (!status.spoken && status.reason === "voice-unavailable") {
      setTtsNotice(t("voice:ttsUnavailableNotice", { locale: status.locale }));
    } else {
      setTtsNotice("");
    }
  }

  // Pressing an option chip re-runs the last real command with the chosen value filled in.
  function chooseOption(option, answer) {
    const original = lastCommand.current;
    const message = answer?.message || "";
    if (original && /more than one customer|did you mean/i.test(message)) {
      const name = option.replace(/\s*\(.*\)\s*$/, "").trim();
      const first = name.split(/\s+/)[0].replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const word = new RegExp(`\\b${first}\\b`, "i");
      if (!original.toLowerCase().includes(name.toLowerCase()) && word.test(original)) {
        const next = original.replace(word, name);
        setCommand(next);
        return submitCommand(next);
      }
    }
    if (original && /^what does/i.test(message)) {
      const unit = option.replace(/[\d.\s]+/, "").trim();
      if (unit) {
        const next = `${original.replace(/[.!?]+$/, "")} ${unit}`;
        setCommand(next);
        return submitCommand(next);
      }
    }
    setCommand(option);
  }

  async function submitCommand(raw) {
    const text = String(raw ?? "").trim();
    if (!text || inFlight.current) return;
    if (!/^(yes|no|cancel|never mind|nevermind)\b/i.test(text)) lastCommand.current = text;

    const lowerText = text.toLocaleLowerCase().replace(/[.!?]+$/, "");
    if (pendingVoiceAction && /^(yes|yes please|confirm|do it|go ahead)$/.test(lowerText)) {
      const pending = pendingVoiceAction;
      setPendingVoiceAction(null);
      const executed = executeVoiceCommand({ ...pending, type: "click" });
      const response = executed ? `Done. ${pending.name}.` : "That control is no longer available. Please try again.";
      setVoiceFeedback(response);
      speakMessage(response);
      return;
    }
    if (pendingVoiceAction && /^(no|cancel|never mind|nevermind)$/.test(lowerText)) {
      setPendingVoiceAction(null);
      setVoiceFeedback("Cancelled.");
      speakMessage("Cancelled.");
      return;
    }

    if (pendingVoiceAction) setPendingVoiceAction(null);

    if (/^(yes|yes please|confirm|do it|go ahead)$/.test(lowerText)) {
      if (returnDraft) return confirmReturnDraft();
      if (saleDraft) return confirmSaleDraft();
      if (invDraft) return confirmInventoryDraft();
      if (flow.status === STATUS.REVIEWING && flow.draft) return confirmDraft();
      const response = "There is no action waiting for confirmation.";
      setVoiceFeedback(response);
      speakMessage(response);
      return;
    }
    if (/^(no|cancel|never mind|nevermind)$/.test(lowerText)) {
      if (returnDraft) setReturnDraft(null);
      else if (saleDraft) setSaleDraft(null);
      else if (invDraft) setInvDraft(null);
      else if (flow.status === STATUS.REVIEWING) cancelDraft();
      else {
        setVoiceFeedback("There is nothing to cancel.");
        speakMessage("There is nothing to cancel.");
        return;
      }
      setVoiceFeedback("Cancelled. No changes were made.");
      speakMessage("Cancelled. No changes were made.");
      return;
    }

    if (saleDraft || (flow.status === STATUS.REVIEWING && flow.draft)) {
      const spokenName = parseCustomerCorrection(text);
      if (spokenName) return correctCustomer(spokenName);
    }
    if (saleDraft) {
      const payment = parsePaymentCorrection(text);
      if (payment) return correctSalePayment(payment);
      const correction = parseQuantityCorrection(text, saleDraft.items);
      if (correction) return correctSaleQuantity(correction);
    }
    if (flow.status === STATUS.REVIEWING && flow.draft) {
      const spokenAmount = parseAmountCorrection(text);
      if (spokenAmount) return correctDraftAmount(spokenAmount);
    }

    const uiAction = resolveVoiceCommand(text);
    if (uiAction.type === "help") {
      const help = "You can open a section, search for an item, type a value into a labeled field, or say click followed by a button name. I will ask before activating buttons. Say help to hear this again.";
      setVoiceFeedback(help);
      speakMessage(help);
      return;
    }
    if (uiAction.type === "navigate") {
      navigate(uiAction.path);
      const routeName = uiAction.path === "/" ? "overview" : uiAction.path.slice(1).replaceAll("-", " ");
      setVoiceFeedback(`Opening ${routeName}.`);
      speakMessage(`Opening ${routeName}.`);
      return;
    }
    if (uiAction.type === "back") {
      navigate(-1);
      setVoiceFeedback("Going back.");
      speakMessage("Going back.");
      return;
    }
    if (uiAction.type === "fill" || uiAction.type === "scroll") {
      const done = executeVoiceCommand(uiAction);
      const response = done ? (uiAction.type === "fill" ? "Updated." : "Done.") : "I couldn't update that control.";
      setVoiceFeedback(response);
      speakMessage(response);
      return;
    }
    if (uiAction.type === "confirm-click") {
      setPendingVoiceAction(uiAction);
      const prompt = `I found ${uiAction.name}. Say yes to activate it, or no to cancel.`;
      setVoiceFeedback(prompt);
      speakMessage(prompt);
      return;
    }
    if (uiAction.type === "ambiguous") {
      setVoiceFeedback(uiAction.message);
      speakMessage(uiAction.message);
      return;
    }

    inFlight.current = true;
    setNotice("");
    setVoiceFeedback("");
    setTtsNotice("");
    dispatch({ type: "SUBMIT", text });
    try {
      const result = await interpretText(text, {
        inputLanguage: voiceInputLocale,
        responseLanguage: voiceResponseLocale,
      });
      if (result.action === "return_draft") {
        setSaleDraft(null);
        setInvDraft(null);
        setReturnDraft({
          ...result,
          idempotencyKey: newIdempotencyKey(),
        });
        dispatch({ type: "INTERPRET_ERR", message: result.message });
        speakMessage(result.message);
        return;
      }
      if (result.action === "sale_draft") {
        setInvDraft(null);
        setReturnDraft(null);
        setSaleDraft({
          ...result,
          idempotencyKey: newIdempotencyKey(),
        });
        dispatch({ type: "INTERPRET_ERR", message: result.message });
        speakMessage(
          voiceResponseLocale && voiceResponseLocale !== "en-IN" ? result.message : saleSpeech(result)
        );
        return;
      }
      if (result.action === "inventory_draft") {
        setSaleDraft(null);
        setReturnDraft(null);
        setInvDraft({
          ...result,
          quantityText: String(result.quantity),
          idempotencyKey: newIdempotencyKey(),
        });
        dispatch({ type: "INTERPRET_ERR", message: result.message });
        speakMessage(result.message);
        return;
      }
      setSaleDraft(null);
      setInvDraft(null);
      setReturnDraft(null);
      dispatch({ type: "INTERPRET_OK", result, key: newIdempotencyKey() });
      if (result.action === "transaction") {
        speakMessage(draftSpeech(result, voiceResponseLocale));
      } else if (result.action === "balance") {
        const spoken = result.customers
          .map((c) => `${c.name} has an outstanding balance of ${spokenRupees(c.balance)}.`)
          .join(" ");
        speakMessage(spoken);
      } else if (result.action === "summary") {
        navigate("/");
        speakMessage(
          result.message ||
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

  async function correctSaleQuantity(correction) {
    if (inFlight.current) return;
    const say = (reply) => {
      setVoiceFeedback(reply);
      speakMessage(reply);
    };
    if (correction.error) {
      say("Which item? Say, for example: make rice two kilos.");
      return;
    }
    const item = saleDraft.items[correction.index];
    if (correction.unit && correction.unit !== String(item.unit_code).toLowerCase()) {
      say(`${item.product_name} is sold in ${item.unit_code}. Say the quantity in ${item.unit_code}.`);
      return;
    }
    inFlight.current = true;
    let reply = "I couldn't understand that quantity. Say it again, for example: make rice two kilos.";
    try {
      const parsed = await interpretText(`expense ${correction.phrase}`, { inputLanguage: voiceInputLocale });
      if (parsed.action === "transaction" && parsed.kind === "expense" && Number(parsed.amount) > 0) {
        const quantity = String(Number(parsed.amount));
        setSaleDraft((prev) => ({
          ...prev,
          items: prev.items.map((it, i) => (i === correction.index ? { ...it, quantity } : it)),
        }));
        const updated = {
          ...saleDraft,
          items: saleDraft.items.map((it, i) => (i === correction.index ? { ...it, quantity } : it)),
        };
        reply = `Changed ${item.product_name} to ${quantity} ${item.unit_code}. ${saleSpeech(updated)}`;
      }
    } catch (err) {
      reply = err.message;
    } finally {
      inFlight.current = false;
    }
    say(reply);
  }

  function correctCustomer(spoken) {
    const say = (reply) => {
      setVoiceFeedback(reply);
      speakMessage(reply);
    };
    const found = resolveCustomerName(spoken, customers);
    if (found.ambiguous) return say(`Which one: ${found.ambiguous.join(" or ")}? Say the full name.`);
    if (found.none) return say(`I don't know a customer named ${spoken}. Say the name again, or add them first.`);
    const { customer } = found;
    if (saleDraft) {
      setSaleDraft((prev) => ({
        ...prev,
        customer_id: customer.id,
        customer_name: customer.name,
        household_id: null,
        household_name: null,
        purchased_by_customer_id: null,
        purchased_by_name: null,
        paid_by_customer_id: null,
      }));
      return say(`Customer is now ${customer.name}. ${saleSpeech({ ...saleDraft, customer_name: customer.name })}`);
    }
    editDraft("customer", customer.name);
    editDraft("customerId", customer.id);
    say(`Customer is now ${customer.name}. Say yes to save, or no to cancel.`);
  }

  async function correctSalePayment({ method, phrase }) {
    if (inFlight.current) return;
    inFlight.current = true;
    let reply = "I couldn't understand that amount. Say it again, for example: change cash payment to 200.";
    try {
      const parsed = await interpretText(`expense ${phrase}`, { inputLanguage: voiceInputLocale });
      if (parsed.action === "transaction" && parsed.kind === "expense" && Number(parsed.amount) >= 0) {
        const others = (saleDraft.payments || []).filter((p) => p.method !== method);
        const payments = Number(parsed.amount) > 0 ? [...others, { method, amount: Number(parsed.amount) }] : others;
        const updated = { ...saleDraft, payments };
        const paidPaise = payments.reduce((sum, p) => sum + Math.round(Number(p.amount) * 100), 0);
        if (paidPaise > saleTotalPaise(saleDraft)) {
          reply = "That is more than the bill total. Say a smaller amount.";
        } else {
          setSaleDraft(updated);
          reply = `Changed ${method} payment. ${saleSpeech(updated)}`;
        }
      }
    } catch (err) {
      reply = err.message;
    } finally {
      inFlight.current = false;
    }
    setVoiceFeedback(reply);
    speakMessage(reply);
  }

  async function correctDraftAmount(spoken) {
    if (inFlight.current) return;
    inFlight.current = true;
    let reply = "I couldn't understand that amount. Say it again, for example: make it six hundred.";
    try {
      // "expense <amount>" reuses the server's number-word parser without a customer.
      const parsed = await interpretText(`expense ${spoken}`, { inputLanguage: voiceInputLocale });
      if (parsed.action === "transaction" && parsed.kind === "expense") {
        editDraft("amountText", Number(parsed.amount).toFixed(2));
        reply = `Changed to ${spokenRupees(parsed.amount)}. Say yes to save, or no to cancel.`;
      }
    } catch (err) {
      reply = err.message;
    } finally {
      inFlight.current = false;
    }
    setVoiceFeedback(reply);
    speakMessage(reply);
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
      ...(draft.kind !== "expense" && draft.customerId ? { customer_id: draft.customerId } : {}),
      ...(draft.kind !== "expense" && draft.householdId ? { household_id: draft.householdId } : {}),
      ...(draft.kind === "credit" && draft.purchasedByCustomerId
        ? { purchased_by_customer_id: draft.purchasedByCustomerId }
        : {}),
      ...(draft.kind === "payment" && draft.paidByCustomerId
        ? { paid_by_customer_id: draft.paidByCustomerId }
        : {}),
      note: draft.note || "",
      description: draft.note || "",
      response_language: voiceResponseLocale,
    };
    try {
      const result = await saveTransaction(body, draft.idempotencyKey);
      const message =
        voiceResponseLocale !== "en-IN" && result.message
          ? result.message
          : draft.kind === "expense"
            ? t("transactions:savedExpenseMsg", { amount: money(result.amount) })
            : t("transactions:savedCreditMsg", {
                customer: draft.customer,
                balance: money(result.balance),
              });
      dispatch({ type: "SAVE_OK", result, now: Date.now(), message });
      setCommand("");
      speakMessage(savedSpeech(draft, result, voiceResponseLocale));
      await load();
    } catch (err) {
      const discard = err.status === 409 && String(err.message).includes("already undone");
      let message = err.message;
      if (err.kind === "timeout") {
        message += ` ${t("validation:timeoutCheckLedger")}`;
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

  async function confirmSaleDraft() {
    if (!saleDraft || saleBusy || saleInFlight.current) return;
    const validItems = (saleDraft.items || []).filter((it) => Number(it.quantity) > 0);
    if (validItems.length === 0) {
      setNotice("Enter valid positive quantities before confirming the bill.");
      return;
    }
    saleInFlight.current = true;
    setSaleBusy(true);
    setNotice("");
    try {
      const created = await createSale(
        {
          customer_id: saleDraft.customer_id || null,
          household_id: saleDraft.household_id || null,
          purchased_by_customer_id: saleDraft.purchased_by_customer_id || null,
          paid_by_customer_id: saleDraft.paid_by_customer_id || null,
          discount: Number(saleDraft.discount || 0),
          notes: saleDraft.notes || "Voice POS sale",
          items: validItems.map((it) => ({
            product_id: it.product_id,
            unit_id: it.unit_id,
            quantity: Number(it.quantity),
            line_discount: Number(it.line_discount || 0),
          })),
          payments: (saleDraft.payments || [])
            .filter((p) => Number(p.amount) > 0)
            .map((p) => ({
              method: p.method,
              amount: Number(p.amount),
              reference_no: p.reference_no || null,
            })),
        },
        saleDraft.idempotencyKey
      );
      const msg = `${created.reference_id} saved — Total ${money(created.total)}, Credit ${money(created.outstanding_credit)}.`;
      setNotice(msg);
      speakMessage(msg);
      setSaleDraft(null);
      setCommand("");
      await load();
    } catch (err) {
      setNotice(err.message);
    } finally {
      saleInFlight.current = false;
      setSaleBusy(false);
    }
  }

  async function confirmReturnDraft() {
    if (!returnDraft || returnBusy || returnInFlight.current) return;
    const validItems = (returnDraft.items || []).filter((it) => Number(it.quantity) > 0);
    if (validItems.length === 0) {
      setNotice("Enter valid positive return quantities before confirming.");
      return;
    }
    returnInFlight.current = true;
    setReturnBusy(true);
    setNotice("");
    try {
      const created = await createPartialReturn(
        returnDraft.sale_id,
        {
          outcome: returnDraft.outcome || "credit_adjust",
          reason: returnDraft.notes || "Voice partial return",
          items: validItems.map((it) => ({
            sale_item_id: it.sale_item_id,
            quantity: Number(it.quantity),
            return_condition: it.return_condition || "resalable",
          })),
        },
        returnDraft.idempotencyKey
      );
      const msg = `${created.return_reference_id} recorded on ${returnDraft.sale_reference_id} — ${money(created.total_return_amount)}.`;
      setNotice(msg);
      speakMessage(msg);
      setReturnDraft(null);
      setCommand("");
      await load();
    } catch (err) {
      setNotice(err.message);
    } finally {
      returnInFlight.current = false;
      setReturnBusy(false);
    }
  }

  async function confirmInventoryDraft() {
    if (!invDraft || invBusy) return;
    const qty = Number(invDraft.quantityText);
    if (!Number.isFinite(qty) || qty <= 0) {
      setNotice("Enter a valid positive stock quantity.");
      return;
    }
    setInvBusy(true);
    setNotice("");
    try {
      if (invDraft.operation === "stock_in") {
        const arr = await createStockArrival(
          {
            notes: invDraft.reason || "Voice stock arrival",
            items: [
              {
                product_id: invDraft.product_id,
                quantity: qty,
                unit_id: invDraft.unit_id,
                purchase_price: Number(invDraft.purchase_price || 0),
              },
            ],
          },
          invDraft.idempotencyKey
        );
        const msg = `Stock updated via ${arr.reference_id}: +${qty} ${invDraft.unit_code} ${invDraft.product_name}.`;
        setNotice(msg);
        speakMessage(msg);
      } else {
        const adj = await createInventoryAdjustment({
          product_id: invDraft.product_id,
          movement_type: invDraft.movement_type,
          direction: invDraft.direction,
          quantity: qty,
          unit_id: invDraft.unit_id,
          reason: invDraft.reason || "Voice stock adjustment",
        });
        const msg = `Stock updated (${adj.reference_id}): ${adj.product.name} is now ${adj.new_stock} ${adj.product.primary_unit_code}.`;
        setNotice(msg);
        speakMessage(msg);
      }
      setInvDraft(null);
      setCommand("");
      await load();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setInvBusy(false);
    }
  }

  async function undoSave() {
    const saved = flow.saved;
    if (!saved || inFlight.current) return;
    inFlight.current = true;
    setNotice("");
    try {
      const result = await undoTransaction(saved.id);
      const message = saved.customer
        ? t("transactions:undoneCustomerMsg", {
            customer: saved.customer,
            balance: money(result.balance),
          })
        : t("transactions:undoneExpenseMsg");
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

  async function handleStoreSwitch(nextStoreId) {
    const id = Number(nextStoreId);
    if (!id || id === activeStoreId) return;
    await switchStore(id);
    await load();
  }

  const hour = new Date().getHours();
  const greeting =
    hour < 12
      ? t("dashboard:greetingMorning")
      : hour < 17
        ? t("dashboard:greetingAfternoon")
        : t("dashboard:greetingEvening");
  const welcome = t("voice:welcomePrompt", { greeting });
  const working = flow.status === STATUS.INTERPRETING || flow.status === STATUS.SAVING;
  const secondsLeft =
    flow.undoUntil && nowTick
      ? Math.max(0, Math.ceil((flow.undoUntil - nowTick) / 1000))
      : UNDO_WINDOW_MS / 1000;
  const ledgerEmpty =
    dataState === "synced" && customers.length === 0 && transactions.length === 0;

  const ownerLabel = user?.name || activeStore?.owner_name || "Shopkeeper";
  const initials = ownerLabel
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || "")
    .join("") || "BH";

  const roleLabel =
    activeStore?.role === "manager"
      ? t("common:roleManager")
      : activeStore?.role === "cashier"
        ? t("common:roleCashier")
        : t("common:roleOwner");

  const voiceInputLabel =
    voiceInputLocale === "auto"
      ? t("voice:autoModeLabel")
      : SUPPORTED_LOCALES.find((l) => l.code === voiceInputLocale)?.code || voiceInputLocale;

  const currentTabTitle = t(`navigation:${tab}`);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">B</div>
          <div>
            <strong>{t("common:brandName")}</strong>
            <span>{t("common:brandTagline")}</span>
          </div>
        </div>

        <div className="shop-switch">
          <div className="shop-avatar">
            {(activeStore?.name || "S").slice(0, 1).toUpperCase()}
          </div>
          <div className="shop-switch-meta">
            {stores.length > 1 ? (
              <select
                aria-label={t("navigation:switchStore")}
                className="store-select"
                value={activeStoreId || ""}
                onChange={(e) => handleStoreSwitch(e.target.value)}
              >
                {stores.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            ) : (
              <b>{activeStore?.name || "BolHisab Store"}</b>
            )}
            <small>{roleLabel}</small>
          </div>
          <button
            type="button"
            className="icon-ghost-btn"
            aria-label={t("navigation:activeStore")}
            onClick={() => navigate("/settings")}
          >
            <ChevronRight size={16} />
          </button>
        </div>

        <nav>
          <button data-voice-route="/" className={tab === "overview" ? "active" : ""} onClick={() => navigate("/")}>
            <Activity size={18} /> {t("navigation:overview")}
          </button>
          <button
            data-voice-route="/billing"
            className={tab === "billing" ? "active" : ""}
            onClick={() => navigate("/billing")}
          >
            <ShoppingCart size={18} /> {t("navigation:billing")}
          </button>
          <button data-voice-route="/sales" className={tab === "sales" ? "active" : ""} onClick={() => navigate("/sales")}>
            <Receipt size={18} /> {t("navigation:sales")}
          </button>
          <button
            data-voice-route="/customers"
            className={tab === "customers" ? "active" : ""}
            onClick={() => navigate("/customers")}
          >
            <Users size={18} /> {t("navigation:customers")}
          </button>
          <button
            data-voice-route="/households"
            className={tab === "households" ? "active" : ""}
            onClick={() => navigate("/households")}
          >
            <Home size={18} /> {t("navigation:households")}
          </button>
          <button
            data-voice-route="/products"
            className={tab === "products" ? "active" : ""}
            onClick={() => navigate("/products")}
          >
            <Package size={18} /> {t("navigation:products")}
          </button>
          <button
            data-voice-route="/inventory"
            className={tab === "inventory" ? "active" : ""}
            onClick={() => navigate("/inventory")}
          >
            <Boxes size={18} /> {t("navigation:inventory")}
          </button>
          <button
            data-voice-route="/stock-arrivals"
            className={tab === "stock-arrivals" ? "active" : ""}
            onClick={() => navigate("/stock-arrivals")}
          >
            <Truck size={18} /> {t("navigation:stockArrivals")}
          </button>
          <button
            data-voice-route="/transactions"
            className={tab === "transactions" ? "active" : ""}
            onClick={() => navigate("/transactions")}
          >
            <Receipt size={18} /> {t("navigation:transactions")}
          </button>
          <button
            data-voice-route="/settings"
            className={tab === "settings" ? "active" : ""}
            onClick={() => navigate("/settings")}
          >
            <Settings size={18} /> {t("navigation:settings")}
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="help-icon">
            <CircleHelp size={17} />
          </div>
          <div>
            <b>{t("navigation:needAHand")}</b>
            <small>{t("navigation:askByVoice")}</small>
          </div>
        </div>

        <div className="profile">
          <div className="profile-avatar">{initials}</div>
          <div>
            <b>{ownerLabel}</b>
            <small>{user?.email || roleLabel}</small>
          </div>
          <button
            type="button"
            className="icon-ghost-btn"
            aria-label={t("common:signOut")}
            title={t("common:signOut")}
            onClick={logout}
          >
            <LogOut size={15} />
          </button>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="breadcrumb">
            {t("common:workspace")} <span>/</span> {currentTabTitle}
          </div>
          <div className="top-actions">
            <button
              type="button"
              className={`voice-global-button${listening ? " listening" : ""}`}
              onClick={toggleListening}
              disabled={!voiceSupported}
              aria-label={t("voice:askByVoice")}
              aria-pressed={listening}
              title={listening ? t("voice:stopVoiceAria") : t("voice:startVoiceAria")}
            >
              {listening ? <MicOff size={17} /> : <Mic size={17} />}
              <span>{listening ? t("voice:listening") : t("voice:askByVoice")}</span>
            </button>
            <span className="today-label">{formatDateIST(new Date(), displayLocale)}</span>
            {dataState === "synced" ? (
              <div className="status-pill">
                <i /> {t("common:ledgerSynced")}
              </div>
            ) : dataState === "offline" ? (
              <div className="status-pill warning" role="status">
                <i /> {t("common:offlineWarning")}
              </div>
            ) : (
              <div className="status-pill">
                <i /> {t("common:loadingLedger")}
              </div>
            )}
          </div>
        </header>

        {(voiceFeedback || (voiceError && tab !== "overview")) && (
          <div className="global-voice-feedback" role="status">
            <span>{voiceFeedback || voiceError}</span>
            {pendingVoiceAction && <small>{t("voice:confirmVoiceAction")}</small>}
          </div>
        )}

        <div className="content">
          {dataState === "offline" && (
            <div className="data-banner" role="alert">
              <span>{dataError}</span>
              <button type="button" onClick={load}>
                {t("common:tryAgain")}
              </button>
            </div>
          )}
          {storageMode === "ephemeral" && (
            <div className="storage-notice" role="note">
              {t("common:ephemeralNotice")}
            </div>
          )}

          {tab !== "settings" && (
            <>
              <section className="welcome-row">
                <div>
                  <div className="eyebrow">{t("dashboard:eyebrow")}</div>
                  <h1>
                    {t("dashboard:greetingHeadline", {
                      greeting,
                      name: ownerLabel.split(" ")[0],
                    })}{" "}
                    <span>✦</span>
                  </h1>
                  <p>{t("dashboard:subtitle")}</p>
                </div>
                <button className="secondary-button" onClick={load}>
                  <Activity size={16} /> {t("common:refreshData")}
                </button>
              </section>

              <section className="voice-card">
                <div className="voice-copy">
                  <div className="voice-kicker">
                    <Sparkles size={14} /> {t("voice:kicker")}
                  </div>
                  <h2>
                    {t("voice:headlineStart")} <em>{t("voice:headlineAccent")}</em>
                  </h2>
                  <p>{t("voice:subtitle")}</p>
                  <div className="voice-status" role="status">
                    <span className={listening ? "pulse-dot" : ""} />
                    {flow.message || welcome}
                  </div>
                  {ttsNotice && (
                    <div className="voice-error" role="status">
                      <span>{ttsNotice}</span>
                    </div>
                  )}
                  {voiceError && (
                    <div className="voice-error" role="alert">
                      <span>{voiceError}</span>
                      {voiceSupported && (
                        <button type="button" onClick={startVoice}>
                          {t("common:tryAgain")}
                        </button>
                      )}
                    </div>
                  )}
                  <div className="command-row">
                    <input
                      aria-label={t("voice:commandAriaLabel")}
                      value={command}
                      onChange={(e) => setCommand(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") submitCommand(command);
                      }}
                      placeholder={t("voice:commandPlaceholder")}
                      disabled={working}
                    />
                    <button
                      type="button"
                      onClick={() => submitCommand(command)}
                      disabled={working || !command.trim()}
                    >
                      {flow.status === STATUS.INTERPRETING
                        ? t("voice:working")
                        : t("voice:processCommand")}{" "}
                      <ArrowUpRight size={16} />
                    </button>
                  </div>
                </div>
                <div className="mic-area">
                  <div className={`sound-ring ${listening ? "listening" : ""}`}>
                    <div className="sound-ring-inner">
                      <button
                        type="button"
                        className="mic-button"
                        onClick={toggleListening}
                        disabled={!voiceSupported}
                        aria-label={
                          !voiceSupported
                            ? t("voice:voiceUnavailable")
                            : listening
                              ? t("voice:stopVoiceAria")
                              : t("voice:startVoiceAria")
                        }
                      >
                        {listening ? <MicOff size={29} /> : <Mic size={29} />}
                      </button>
                    </div>
                  </div>
                  <b>
                    {listening
                      ? t("voice:listening")
                      : voiceSupported
                        ? t("voice:tapToSpeak")
                        : t("voice:voiceUnavailable")}
                  </b>
                  <small>
                    {voiceSupported
                      ? `${voiceInputLabel} → ${voiceResponseLocale}`
                      : t("voice:voiceUnavailableLabel")}
                  </small>
                  <div className="voice-wave">
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                  </div>
                  <button
                    type="button"
                    className={`voice-mute-button ${voiceMuted ? "muted" : ""}`}
                    onClick={toggleVoiceMute}
                    aria-pressed={voiceMuted}
                    aria-label={
                      voiceMuted ? t("voice:unmuteVoiceAria") : t("voice:muteVoiceAria")
                    }
                  >
                    {voiceMuted ? <VolumeX size={13} /> : <Volume2 size={13} />}{" "}
                    {voiceMuted ? t("voice:voiceMuted") : t("voice:muteVoice")}
                  </button>
                </div>
              </section>

              {notice && (
                <p className="notice" role="alert">
                  {notice}
                </p>
              )}

              {(flow.status === STATUS.REVIEWING || flow.status === STATUS.SAVING) &&
                flow.draft && (
                  <ReviewCard
                    draft={flow.draft}
                    busy={flow.status === STATUS.SAVING}
                    projected={projectedBalance(flow.draft, customers)}
                    money={money}
                    onEdit={editDraft}
                    onConfirm={confirmDraft}
                    onCancel={cancelDraft}
                  />
                )}

              {invDraft && (
                <InventoryReviewCard
                  draft={invDraft}
                  busy={invBusy}
                  onEdit={(patch) => setInvDraft((prev) => ({ ...prev, ...patch }))}
                  onConfirm={confirmInventoryDraft}
                  onCancel={() => {
                    setInvDraft(null);
                    speaker.cancel();
                  }}
                />
              )}

              {returnDraft && (
                <ReturnReviewCard
                  draft={returnDraft}
                  busy={returnBusy}
                  money={money}
                  canManage={activeStore?.role === "owner" || activeStore?.role === "manager"}
                  onEditItem={(idx, patch) =>
                    setReturnDraft((prev) => ({
                      ...prev,
                      items: prev.items.map((it, i) => (i === idx ? { ...it, ...patch } : it)),
                    }))
                  }
                  onEditOutcome={(outcome) => setReturnDraft((prev) => ({ ...prev, outcome }))}
                  onOpenSale={() => {
                    const sid = returnDraft.sale_id;
                    setReturnDraft(null);
                    navigate(`/sales/${sid}`);
                  }}
                  onConfirm={confirmReturnDraft}
                  onCancel={() => {
                    setReturnDraft(null);
                    speaker.cancel();
                  }}
                />
              )}

              {saleDraft && (
                <SaleReviewCard
                  draft={saleDraft}
                  busy={saleBusy}
                  money={money}
                  onEditItemQty={(idx, qtyVal) =>
                    setSaleDraft((prev) => ({
                      ...prev,
                      items: prev.items.map((it, i) =>
                        i === idx ? { ...it, quantity: qtyVal } : it
                      ),
                    }))
                  }
                  onOpenInBilling={() => {
                    setBillingVoiceSeed(saleDraft);
                    setSaleDraft(null);
                    navigate("/billing");
                  }}
                  onConfirm={confirmSaleDraft}
                  onCancel={() => {
                    setSaleDraft(null);
                    speaker.cancel();
                  }}
                />
              )}

              {flow.status === STATUS.SAVED && flow.saved && (
                <section className="saved-card" role="status">
                  <span>{t("common:entrySaved")}</span>
                  <button type="button" onClick={undoSave}>
                    {t("common:undoWithSeconds", { seconds: secondsLeft })}
                  </button>
                </section>
              )}

              {flow.answer && (
                <AnswerCard answer={flow.answer} money={money} onChoose={(option) => chooseOption(option, flow.answer)} />
              )}
            </>
          )}

          {tab === "overview" && (
            <>
              {ledgerEmpty && (
                <section className="empty-ledger">
                  <b>{t("dashboard:emptyLedgerTitle")}</b>
                  <p>{t("dashboard:emptyLedgerBody", { examples: EXAMPLES.join(", ") })}</p>
                </section>
              )}
              <section className="stats-grid">
                <Stat
                  icon={<Wallet />}
                  label={t("dashboard:totalOutstanding")}
                  value={money(dashboard.total_outstanding)}
                  note={t("dashboard:totalOutstandingNote")}
                  tone="green"
                />
                <Stat
                  icon={<ArrowDownLeft />}
                  label={t("dashboard:collectedToday")}
                  value={money(dashboard.collected_today)}
                  note={t("dashboard:collectedTodayNote")}
                  tone="blue"
                />
                <Stat
                  icon={<ArrowUpRight />}
                  label={t("dashboard:creditToday")}
                  value={money(dashboard.credit_today)}
                  note={t("dashboard:creditTodayNote")}
                  tone="amber"
                />
                <Stat
                  icon={<Receipt />}
                  label={t("dashboard:expensesToday")}
                  value={money(dashboard.expenses_today)}
                  note={t("dashboard:expensesTodayNote")}
                  tone="rose"
                />
              </section>
              <DuesCard money={money} refreshKey={customers} />
              <SummaryCard />
              <div className="section-grid">
                <section className="panel">
                  <div className="panel-heading">
                    <div>
                      <h3>{t("dashboard:recentTransactions")}</h3>
                      <p>{t("dashboard:recentTransactionsSub")}</p>
                    </div>
                    <button className="text-button" onClick={() => navigate("/transactions")}>
                      {t("dashboard:viewAll")} <ChevronRight size={15} />
                    </button>
                  </div>
                  <TransactionList
                    transactions={transactions.slice(0, 5)}
                    money={money}
                    locale={displayLocale}
                  />
                </section>
                <section className="panel">
                  <div className="panel-heading">
                    <div>
                      <h3>{t("dashboard:customerAccounts")}</h3>
                      <p>{t("dashboard:customerAccountsSub")}</p>
                    </div>
                    <button className="text-button" onClick={() => navigate("/customers")}>
                      {t("dashboard:allCustomers")} <ChevronRight size={15} />
                    </button>
                  </div>
                  <CustomerList customers={customers.slice(0, 5)} money={money} />
                </section>
              </div>
            </>
          )}

          {tab === "billing" && (
            <BillingPage
              money={money}
              role={activeStore?.role || "owner"}
              voiceSaleSeed={billingVoiceSeed}
              onClearVoiceSaleSeed={() => setBillingVoiceSeed(null)}
              onSaleCreated={load}
              onOpenSaleDetail={(id) => navigate(`/sales/${id}`)}
              onOpenReceipt={(id) => navigate(`/sales/${id}/receipt`)}
            />
          )}

          {tab === "sales" && (
            <SaleHistoryPage
              money={money}
              locale={displayLocale}
              role={activeStore?.role || "owner"}
              initialSaleId={routeSaleId}
              initialMode={saleReceiptMode}
              onNewSale={() => navigate("/billing")}
              onSelectSaleId={(id) => navigate(`/sales/${id}`)}
              onSelectReceiptId={(id) => navigate(`/sales/${id}/receipt`)}
              onBackToList={() => navigate("/sales")}
              onSalesChanged={load}
            />
          )}

          {tab === "customers" && (
            <CustomersPage
              money={money}
              locale={displayLocale}
              voiceResponseLocale={voiceResponseLocale}
              initialCustomerId={routeCustomerId}
              onLedgerChanged={load}
            />
          )}

          {tab === "households" && (
            <HouseholdsPage
              money={money}
              locale={displayLocale}
              voiceResponseLocale={voiceResponseLocale}
              initialHouseholdId={routeHouseholdId}
              onLedgerChanged={load}
            />
          )}

          {tab === "products" && (
            <ProductsPage
              money={money}
              locale={displayLocale}
              initialProductId={routeProductId}
              onInventoryChanged={load}
            />
          )}

          {tab === "inventory" && (
            <InventoryPage money={money} locale={displayLocale} onInventoryChanged={load} />
          )}

          {tab === "stock-arrivals" && (
            <StockArrivalsPage money={money} locale={displayLocale} onInventoryChanged={load} />
          )}

          {tab === "transactions" && (
            <section className="panel full-panel">
              <div className="panel-heading">
                <div>
                  <h3>{t("transactions:title")}</h3>
                  <p>{t("transactions:subtitle")}</p>
                </div>
                <span className="count-pill">
                  {t("transactions:recordsCount", { count: transactions.length })}
                </span>
              </div>
              <TransactionList
                transactions={transactions}
                money={money}
                locale={displayLocale}
                detailed
              />
            </section>
          )}

          {tab === "settings" && (
            <section>
              <div className="welcome-row">
                <div>
                  <h1>{t("settings:title")}</h1>
                  <p>{t("settings:subtitle")}</p>
                </div>
              </div>
              <SettingsPage onStoreChanged={load} />
            </section>
          )}

          <footer>{t("common:footer")}</footer>
        </div>
      </main>
    </div>
  );
}

function ReviewCard({ draft, busy, projected, money, onEdit, onConfirm, onCancel }) {
  const { t } = useTranslation(["transactions", "common"]);
  const check = validateDraftEdit(draft);
  const needsCustomer = draft.kind === "credit" || draft.kind === "payment";
  const isNew = Boolean(draft.customerIsNew) && needsCustomer;

  return (
    <section className="confirm-card" aria-label={t("transactions:reviewTitle")}>
      <div className="confirm-heading">
        <div className="confirm-icon">
          <Receipt size={19} />
        </div>
        <div>
          <b>{t("transactions:reviewTitle")}</b>
          <small>{t("transactions:reviewSubtitle")}</small>
        </div>
        <span className="pending-tag">{t("transactions:pendingTag")}</span>
      </div>
      {draft.transcript && (
        <p className="transcript">
          {t("transactions:youSaid", { transcript: draft.transcript })}
        </p>
      )}
      <div className="confirm-details">
        <label>
          <small>{t("transactions:fieldTransaction")}</small>
          <select value={draft.kind} disabled={busy} onChange={(e) => onEdit("kind", e.target.value)}>
            <option value="credit">{t("transactions:kindCredit")}</option>
            <option value="payment">{t("transactions:kindPayment")}</option>
            <option value="expense">{t("transactions:kindExpense")}</option>
          </select>
        </label>
        {needsCustomer ? (
          <label>
            <small>{t("transactions:fieldCustomer")}</small>
            <input
              value={draft.customer}
              disabled={busy}
              onChange={(e) => onEdit("customer", e.target.value)}
              aria-invalid={Boolean(check.errors.customer)}
            />
            {isNew && <span className="new-customer-label">{t("transactions:newCustomer")}</span>}
            {check.errors.customer && <span className="field-error">{check.errors.customer}</span>}
          </label>
        ) : (
          <div>
            <small>{t("transactions:fieldType")}</small>
            <b>{t("transactions:kindExpense")}</b>
          </div>
        )}
        {needsCustomer && draft.householdName && (
          <div>
            <small>{t("transactions:fieldHousehold")}</small>
            <b>{draft.householdName}</b>
          </div>
        )}
        {draft.kind === "credit" && draft.purchasedByName && (
          <div>
            <small>{t("transactions:fieldPurchasedBy")}</small>
            <b>{draft.purchasedByName}</b>
          </div>
        )}
        {draft.kind === "payment" && draft.paidByName && (
          <div>
            <small>{t("transactions:fieldPaidBy")}</small>
            <b>{draft.paidByName}</b>
          </div>
        )}
        <label>
          <small>{t("transactions:fieldAmount")}</small>
          <input
            inputMode="decimal"
            value={draft.amountText}
            disabled={busy}
            onChange={(e) => onEdit("amountText", e.target.value)}
            aria-invalid={Boolean(check.errors.amount)}
          />
          {check.errors.amount && <span className="field-error">{check.errors.amount}</span>}
        </label>
        <label>
          <small>{t("transactions:fieldNote")}</small>
          <input
            value={draft.note}
            disabled={busy}
            maxLength={200}
            onChange={(e) => onEdit("note", e.target.value)}
          />
        </label>
      </div>
      {needsCustomer && projected !== null && (
        <p className="projection">
          {t("transactions:afterSaving")} <strong>{money(projected)}</strong>{" "}
          <small>{t("transactions:asOfRefresh")}</small>
        </p>
      )}
      <div className="confirm-actions">
        <button className="cancel-button" type="button" onClick={onCancel} disabled={busy}>
          <XIcon /> {t("common:cancel")}
        </button>
        <button
          className="save-button"
          type="button"
          onClick={onConfirm}
          disabled={busy || !check.canConfirm}
        >
          <Check size={17} /> {busy ? t("common:saving") : t("common:confirmAndSave")}
        </button>
      </div>
    </section>
  );
}

function InventoryReviewCard({ draft, busy, onEdit, onConfirm, onCancel }) {
  const { t } = useTranslation(["inventory", "common"]);
  const qty = Number(draft.quantityText);
  const canConfirm = Number.isFinite(qty) && qty > 0;

  return (
    <section
      className="confirm-card"
      aria-label={t("inventory:reviewInventoryTitle")}
      data-testid="inventory-review-card"
    >
      <div className="confirm-heading">
        <div className="confirm-icon">
          <Package size={19} />
        </div>
        <div>
          <b>{t("inventory:reviewInventoryTitle")}</b>
          <small>{t("inventory:reviewInventorySubtitle")}</small>
        </div>
        <span className="pending-tag">PENDING</span>
      </div>
      {draft.transcript && <p className="transcript">You said: “{draft.transcript}”</p>}
      <div className="confirm-details">
        <div>
          <small>PRODUCT</small>
          <b>
            {draft.product_name} ({draft.product_code})
          </b>
        </div>
        <div>
          <small>OPERATION</small>
          <b>
            {draft.operation === "stock_in"
              ? "Add incoming stock"
              : `${draft.movement_type} (${draft.direction})`}
          </b>
        </div>
        <label>
          <small>QUANTITY ({draft.unit_code})</small>
          <input
            inputMode="decimal"
            value={draft.quantityText}
            disabled={busy}
            onChange={(e) => onEdit({ quantityText: e.target.value })}
          />
        </label>
        <label>
          <small>REASON</small>
          <input
            value={draft.reason}
            disabled={busy}
            onChange={(e) => onEdit({ reason: e.target.value })}
          />
        </label>
      </div>
      <div className="confirm-actions">
        <button className="cancel-button" type="button" onClick={onCancel} disabled={busy}>
          <XIcon /> {t("common:cancel")}
        </button>
        <button
          className="save-button"
          type="button"
          onClick={onConfirm}
          disabled={busy || !canConfirm}
        >
          <Check size={17} /> {busy ? t("common:saving") : t("common:confirmAndSave")}
        </button>
      </div>
    </section>
  );
}

function SaleReviewCard({
  draft,
  busy,
  money,
  onEditItemQty,
  onOpenInBilling,
  onConfirm,
  onCancel,
}) {
  const { t } = useTranslation(["sales", "common"]);
  const items = draft.items || [];
  const estTotal =
    items.reduce(
      (sum, it) =>
        sum + Number(it.quantity || 0) * Number(it.selling_price || 0) - Number(it.line_discount || 0),
      0
    ) - Number(draft.discount || 0);
  const paidSum = (draft.payments || []).reduce((s, p) => s + Number(p.amount || 0), 0);
  const overpaid = paidSum - estTotal > 0.005;
  const canConfirm = items.length > 0 && items.every((it) => Number(it.quantity) > 0) && !overpaid;
  const estCredit = Math.max(0, estTotal - paidSum);

  return (
    <section
      className="confirm-card"
      aria-label={t("sales:reviewSaleTitle")}
      data-testid="sale-review-card"
    >
      <div className="confirm-heading">
        <div className="confirm-icon">
          <ShoppingCart size={19} />
        </div>
        <div>
          <b>{t("sales:reviewSaleTitle")}</b>
          <small>{t("sales:reviewSaleSubtitle")}</small>
        </div>
        <span className="pending-tag">PENDING</span>
      </div>
      {draft.transcript && <p className="transcript">You said: “{draft.transcript}”</p>}
      <div className="confirm-details">
        <div>
          <small>CUSTOMER / ACCOUNT</small>
          <b>
            {draft.customer_name || "Walk-in Cash Customer"}
            {draft.household_name ? ` (${draft.household_name})` : ""}
            {draft.purchased_by_name ? ` • By ${draft.purchased_by_name}` : ""}
          </b>
        </div>
        <div>
          <small>PAYMENT SPLIT</small>
          <b>
            {(draft.payments || []).length > 0
              ? draft.payments.map((p) => `${p.method.toUpperCase()} ${money(p.amount)}`).join(", ")
              : estCredit > 0
                ? "Full Credit (Udhaar)"
                : money(0)}
          </b>
        </div>
        {items.map((it, idx) => (
          <label key={`${it.product_id}-${idx}`}>
            <small>
              {it.product_name} ({it.unit_code} @ {money(it.selling_price)})
            </small>
            <input
              inputMode="decimal"
              value={String(it.quantity)}
              disabled={busy}
              onChange={(e) => onEditItemQty(idx, e.target.value)}
            />
          </label>
        ))}
        <div>
          <small>ESTIMATED TOTAL / CREDIT</small>
          <b>
            {money(Math.max(0, estTotal))} / Credit {money(estCredit)}
          </b>
        </div>
      </div>
      {overpaid && (
        <p className="field-error">
          Payment total exceeds updated bill total. Increase item quantities or click Edit in Billing.
        </p>
      )}
      <div className="confirm-actions">
        <button className="cancel-button" type="button" onClick={onCancel} disabled={busy}>
          <XIcon /> {t("common:cancel")}
        </button>
        <button className="secondary-button" type="button" onClick={onOpenInBilling} disabled={busy}>
          Edit in Billing
        </button>
        <button
          className="save-button"
          type="button"
          onClick={onConfirm}
          disabled={busy || !canConfirm}
        >
          <Check size={17} /> {busy ? t("common:saving") : t("common:confirmAndSave")}
        </button>
      </div>
    </section>
  );
}

function ReturnReviewCard({
  draft,
  busy,
  money,
  canManage,
  onEditItem,
  onEditOutcome,
  onOpenSale,
  onConfirm,
  onCancel,
}) {
  const items = draft.items || [];
  const validItems = items.every(
    (it) => Number(it.quantity) > 0 && Number(it.quantity) <= Number(it.max_returnable_quantity || it.quantity)
  );
  return (
    <section className="confirm-card" aria-label="Review Partial Return" data-testid="return-review-card">
      <div className="confirm-heading">
        <div className="confirm-icon">
          <Receipt size={19} />
        </div>
        <div>
          <b>Review Partial Return</b>
          <small>
            {draft.sale_reference_id}
            {draft.customer_name ? ` • ${draft.customer_name}` : ""}
          </small>
        </div>
        <span className="pending-tag">PENDING</span>
      </div>
      {draft.transcript && <p className="transcript">You said: “{draft.transcript}”</p>}
      <div className="confirm-details">
        {items.map((it, idx) => (
          <div key={`${it.sale_item_id}-${idx}`}>
            <small>
              {it.product_name} (max {it.max_returnable_quantity} {it.unit_code})
            </small>
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.25rem" }}>
              <input
                inputMode="decimal"
                aria-label={`Return quantity for ${it.product_name}`}
                value={String(it.quantity)}
                disabled={busy}
                onChange={(e) => onEditItem(idx, { quantity: e.target.value })}
              />
              <select
                aria-label={`Return condition for ${it.product_name}`}
                value={it.return_condition}
                disabled={busy}
                onChange={(e) => onEditItem(idx, { return_condition: e.target.value })}
              >
                <option value="resalable">Resalable</option>
                <option value="damaged">Damaged</option>
                <option value="expired">Expired</option>
                <option value="sample">Sample</option>
              </select>
            </div>
          </div>
        ))}
        <label>
          <small>OUTCOME</small>
          <select
            aria-label="Return outcome"
            value={draft.outcome}
            disabled={busy}
            onChange={(e) => onEditOutcome(e.target.value)}
          >
            <option value="credit_adjust">Reduce credit / retain advance</option>
            <option value="advance">Retain excess as advance</option>
            <option value="refund">Refund cash/UPI/card</option>
          </select>
        </label>
        <div>
          <small>ESTIMATED RETURN VALUE</small>
          <b>{money(draft.estimated_total_refund || 0)}</b>
        </div>
      </div>
      {!canManage && (
        <p className="field-error">Only owners and managers can confirm partial returns.</p>
      )}
      <div className="confirm-actions">
        <button className="cancel-button" type="button" onClick={onCancel} disabled={busy}>
          <XIcon /> Cancel
        </button>
        <button className="secondary-button" type="button" onClick={onOpenSale} disabled={busy}>
          View Sale
        </button>
        <button
          className="save-button"
          type="button"
          onClick={onConfirm}
          disabled={busy || !canManage || !validItems}
        >
          <Check size={17} /> {busy ? "Saving..." : "Confirm Return"}
        </button>
      </div>
    </section>
  );
}

function XIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  );
}

function AnswerCard({ answer, money, onChoose }) {
  const { t } = useTranslation("dashboard");
  if (answer.action === "balance") {
    return (
      <section className="answer-card">
        {answer.customers.map((c) => (
          <div key={c.name} className="answer-row">
            <b>{c.name}</b>
            <strong className={c.balance < 0 ? "paid" : ""}>
              {c.balance < 0
                ? `${money(Math.abs(c.balance))} (Advance credit)`
                : money(c.balance)}
            </strong>
          </div>
        ))}
      </section>
    );
  }
  if (answer.action === "stock_query") {
    return (
      <section className="answer-card" data-testid="stock-answer-card">
        {answer.products.map((p) => (
          <div key={p.id} className="answer-row">
            <b>{p.name}</b>
            <strong>
              {p.current_stock} {p.unit_code}
            </strong>
          </div>
        ))}
      </section>
    );
  }
  if (answer.action === "low_stock") {
    return (
      <section className="answer-card" data-testid="low-stock-answer-card">
        <p>{answer.message}</p>
        {answer.products.map((p) => (
          <div key={p.id} className="answer-row">
            <b>{p.name}</b>
            <strong className="due">
              {p.current_stock} {p.primary_unit_code} (reorder at {p.reorder_level})
            </strong>
          </div>
        ))}
      </section>
    );
  }
  if (answer.action === "summary") {
    return (
      <section className="answer-card">
        <div className="answer-row">
          <b>{t("collectedToday")}</b>
          <strong>{money(answer.collected_today)}</strong>
        </div>
        <div className="answer-row">
          <b>{t("creditToday")}</b>
          <strong>{money(answer.credit_today)}</strong>
        </div>
        <div className="answer-row">
          <b>{t("expensesToday")}</b>
          <strong>{money(answer.expenses_today)}</strong>
        </div>
        <div className="answer-row">
          <b>{t("totalOutstanding")}</b>
          <strong>{money(answer.total_outstanding)}</strong>
        </div>
      </section>
    );
  }
  if (answer.action === "clarify" && answer.options.length > 0) {
    return (
      <section className="answer-card">
        <p>{answer.message}</p>
        {answer.options.map((option) => (
          <button
            key={option}
            type="button"
            className="option-chip"
            onClick={() => onChoose(option)}
          >
            {option}
          </button>
        ))}
      </section>
    );
  }
  return null;
}

function Stat({ icon, label, value, note, tone }) {
  return (
    <div className="stat-card">
      <div className={`stat-icon ${tone}`}>{icon}</div>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-note">{note}</div>
    </div>
  );
}

function CustomerList({ customers, money, detailed = false }) {
  const { t } = useTranslation("customers");
  if (!customers.length) return <div className="empty">{t("empty")}</div>;
  return (
    <div className="customer-list">
      {customers.map((c, i) => (
        <div className="customer-row" key={c.id}>
          <div className={`customer-avatar avatar-${i % 5}`}>{c.name.slice(0, 1)}</div>
          <div className="customer-info">
            <b>{c.name}</b>
            <small>{detailed ? t("detailedAccount") : t("regularAccount")}</small>
          </div>
          <div className="customer-balance">
            {Number(c.balance) < 0 ? (
              <>
                <b className="paid">{money(Math.abs(c.balance))}</b>
                <small>{t("advanceCredit")}</small>
              </>
            ) : Number(c.balance) === 0 ? (
              <>
                <b>{money(0)}</b>
                <small>{t("settled")}</small>
              </>
            ) : (
              <>
                <b>{money(c.balance)}</b>
                <small>{t("outstanding")}</small>
              </>
            )}
          </div>
          {detailed && <span className="account-label">{t("activeBadge")}</span>}
        </div>
      ))}
    </div>
  );
}

function TransactionList({ transactions, money, locale, detailed = false }) {
  const { t } = useTranslation("transactions");
  if (!transactions.length) return <div className="empty">{t("empty")}</div>;
  return (
    <div className="transaction-list">
      {transactions.map((tx) => (
        <div className="transaction-row" key={tx.id}>
          <div className={`transaction-icon ${tx.kind}`}>
            {tx.kind === "credit" ? (
              <ArrowUpRight size={17} />
            ) : tx.kind === "payment" ? (
              <ArrowDownLeft size={17} />
            ) : (
              <Receipt size={17} />
            )}
          </div>
          <div className="transaction-info">
            <b>{tx.customer_name || t("shopExpense")}</b>
            <small>
              {tx.note || tx.kind} · {formatTimeIST(tx.created_at, locale)}
            </small>
          </div>
          <div className={`transaction-amount ${tx.kind}`}>
            {tx.kind === "credit" ? "+" : "−"}
            {money(tx.amount)}
          </div>
          {detailed && <span className="kind-label">{tx.kind}</span>}
        </div>
      ))}
    </div>
  );
}

function ProtectedRoute({ children }) {
  const { isAuthenticated, authLoading } = useAuth();
  const { t } = useTranslation("common");
  if (authLoading) {
    return (
      <div className="auth-shell">
        <div className="auth-card">{t("loading")}</div>
      </div>
    );
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function PublicOnlyRoute({ children }) {
  const { isAuthenticated, authLoading } = useAuth();
  if (authLoading) return null;
  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }
  return children;
}

function AppRoutes() {
  return (
    <Routes>
      <Route
        path="/login"
        element={
          <PublicOnlyRoute>
            <AuthScreen />
          </PublicOnlyRoute>
        }
      />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/customers"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/customers/:customerId"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/households"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/households/:householdId"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/products"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/products/:productId"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/inventory"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/billing"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/sales"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/sales/:saleId"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/sales/:saleId/receipt"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/stock-arrivals"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/transactions"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedRoute>
            <WorkspaceShell />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  const inRouter = useInRouterContext();
  const content = (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
  return inRouter ? content : <MemoryRouter>{content}</MemoryRouter>;
}
