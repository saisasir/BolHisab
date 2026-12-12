import React, { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Sparkles, ArrowRight, Mic, MicOff } from "lucide-react";
import { useAuth } from "../AuthContext";
import { SUPPORTED_LOCALES } from "../i18n/locales";
import { browserSpeaker } from "../speech";
import { executeVoiceCommand, resolveVoiceCommand } from "../voiceCommands";
import { createVoiceSession } from "../voice";

export default function AuthScreen() {
  const { t, i18n } = useTranslation(["settings", "common"]);
  const { login, register } = useAuth();
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [storeName, setStoreName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("");
  const pendingVoiceAction = useRef(null);
  const voiceHandler = useRef(null);
  const speaker = useMemo(() => browserSpeaker(() => false, i18n.language), [i18n.language]);
  const voice = useMemo(
    () => createVoiceSession((event) => voiceHandler.current?.(event), { lang: i18n.language || "auto" }),
    []
  );

  useEffect(() => () => {
    voice.stop();
    speaker.cancel();
  }, [voice, speaker]);

  useEffect(() => {
    voice.setLang(i18n.language || "auto");
  }, [voice, i18n.language]);

  voiceHandler.current = (event) => {
    if (event.type === "listening") {
      setListening(true);
      setVoiceStatus("Listening. Say a field value, or tell me which button to activate.");
      return;
    }
    if (event.type === "ended") setListening(false);
    if (event.type === "error" || event.type === "unavailable") {
      setListening(false);
      setVoiceStatus(event.message || "Voice input is unavailable.");
      return;
    }
    if (event.type !== "final") return;

    const text = String(event.text || "").trim();
    const lower = text.toLocaleLowerCase().replace(/[.!?]+$/, "");
    if (pendingVoiceAction.current && /^(yes|confirm|do it|go ahead)$/.test(lower)) {
      const action = pendingVoiceAction.current;
      pendingVoiceAction.current = null;
      const done = executeVoiceCommand({ ...action, type: "click" });
      const response = done ? `${action.name} activated.` : "That control is no longer available.";
      setVoiceStatus(response);
      speaker.speak(response);
      return;
    }
    if (pendingVoiceAction.current && /^(no|cancel|never mind|nevermind)$/.test(lower)) {
      pendingVoiceAction.current = null;
      setVoiceStatus("Cancelled.");
      speaker.speak("Cancelled.");
      return;
    }

    pendingVoiceAction.current = null;
    const action = resolveVoiceCommand(text);
    if (action.type === "fill") {
      const response = executeVoiceCommand(action) ? "Field updated." : "I couldn't update that field.";
      setVoiceStatus(response);
      speaker.speak(response);
    } else if (action.type === "confirm-click") {
      pendingVoiceAction.current = action;
      const response = `I found ${action.name}. Say yes to activate it, or no to cancel.`;
      setVoiceStatus(response);
      speaker.speak(response);
    } else if (action.type === "ambiguous") {
      setVoiceStatus(action.message);
      speaker.speak(action.message);
    } else {
      const response = "Try saying: type your email into email, or click sign in.";
      setVoiceStatus(response);
      speaker.speak(response);
    }
  };

  async function handleSubmit(e) {
    e.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (mode === "login") {
        await login({ email, password });
      } else {
        await register({
          name,
          email,
          password,
          store_name: storeName.trim() || null,
        });
      }
    } catch (err) {
      setError(err?.message || "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-header">
          <div className="brand auth-brand">
            <div className="brand-mark">B</div>
            <div>
              <strong>{t("common:brandName")}</strong>
              <span>{t("common:brandTagline")}</span>
            </div>
          </div>
          <select
            aria-label={t("settings:displayLanguageLabel")}
            className="auth-lang-select"
            value={i18n.language}
            onChange={(e) => i18n.changeLanguage(e.target.value)}
          >
            {SUPPORTED_LOCALES.map((loc) => (
              <option key={loc.code} value={loc.code}>
                {loc.nativeLabel}
              </option>
            ))}
          </select>
          <button
            type="button"
            className={`voice-global-button${listening ? " listening" : ""}`}
            disabled={!voice.supported}
            aria-label={listening ? "Stop voice input" : "Start voice input"}
            onClick={() => {
              if (listening) {
                voice.stop();
                setListening(false);
              } else {
                speaker.cancel();
                voice.start();
              }
            }}
          >
            {listening ? <MicOff size={16} /> : <Mic size={16} />}
            <span>{listening ? "Listening" : "Use voice"}</span>
          </button>
        </div>

        {voiceStatus && <div className="global-voice-feedback auth-voice-feedback" role="status">{voiceStatus}</div>}

        <div className="auth-hero">
          <span className="voice-kicker">
            <Sparkles size={13} /> {t("common:brandName")}
          </span>
          <h1>{mode === "login" ? t("settings:loginTitle") : t("settings:registerTitle")}</h1>
          <p>{mode === "login" ? t("settings:loginSubtitle") : t("settings:registerSubtitle")}</p>
        </div>

        {error && (
          <div className="auth-error" role="alert">
            {error}
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit}>
          {mode === "register" && (
            <label>
              <span>{t("settings:nameLabel")}</span>
              <input
                type="text"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={busy}
              />
            </label>
          )}

          <label>
            <span>{t("settings:emailLabel")}</span>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={busy}
            />
          </label>

          <label>
            <span>{t("settings:passwordLabel")}</span>
            <input
              type="password"
              required
              minLength={mode === "register" ? 6 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={busy}
            />
          </label>

          {mode === "register" && (
            <label>
              <span>{t("settings:newStoreNameLabel")}</span>
              <input
                type="text"
                value={storeName}
                onChange={(e) => setStoreName(e.target.value)}
                disabled={busy}
              />
            </label>
          )}

          <button type="submit" className="save-button auth-submit" disabled={busy}>
            {busy
              ? t("common:loading")
              : mode === "login"
                ? t("settings:signIn")
                : t("settings:createAccount")}
            <ArrowRight size={15} />
          </button>
        </form>

        <button
          type="button"
          className="text-button auth-toggle"
          onClick={() => {
            setError("");
            setMode(mode === "login" ? "register" : "login");
          }}
        >
          {mode === "login" ? t("settings:switchToRegister") : t("settings:switchToLogin")}
        </button>
      </div>
    </div>
  );
}
