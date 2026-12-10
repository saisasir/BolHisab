import React, { useState } from "react";
import { useTranslation } from "react-i18next";
import { Sparkles, ArrowRight } from "lucide-react";
import { useAuth } from "../AuthContext";
import { SUPPORTED_LOCALES } from "../i18n/locales";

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
        </div>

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
