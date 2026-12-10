import React, { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Check, Globe, Plus, Store } from "lucide-react";
import { useAuth } from "../AuthContext";
import { SUPPORTED_LOCALES, VOICE_INPUT_OPTIONS } from "../i18n/locales";

export default function SettingsPage({ onStoreChanged }) {
  const { t } = useTranslation(["settings", "common"]);
  const { user, activeStore, updatePreferences, updateStoreProfile, createStore } = useAuth();

  const [displayLanguage, setDisplayLanguage] = useState(user?.display_language || "en-IN");
  const [voiceInputLanguage, setVoiceInputLanguage] = useState(
    user?.voice_input_language || "auto"
  );
  const [voiceResponseLanguage, setVoiceResponseLanguage] = useState(
    user?.voice_response_language || "en-IN"
  );
  const [prefBusy, setPrefBusy] = useState(false);
  const [prefStatus, setPrefStatus] = useState("");
  const [prefError, setPrefError] = useState("");

  const [storeName, setStoreName] = useState(activeStore?.name || "");
  const [ownerName, setOwnerName] = useState(activeStore?.owner_name || "");
  const [phone, setPhone] = useState(activeStore?.phone || "");
  const [address, setAddress] = useState(activeStore?.address || "");
  const [gstin, setGstin] = useState(activeStore?.gstin || "");
  const [upiVpa, setUpiVpa] = useState(activeStore?.upi_vpa || "");
  const [storeBusy, setStoreBusy] = useState(false);
  const [storeStatus, setStoreStatus] = useState("");
  const [storeError, setStoreError] = useState("");

  const [newStoreName, setNewStoreName] = useState("");
  const [newStoreBusy, setNewStoreBusy] = useState(false);
  const [newStoreStatus, setNewStoreStatus] = useState("");

  useEffect(() => {
    if (user) {
      setDisplayLanguage(user.display_language || "en-IN");
      setVoiceInputLanguage(user.voice_input_language || "auto");
      setVoiceResponseLanguage(user.voice_response_language || "en-IN");
    }
  }, [user]);

  useEffect(() => {
    if (activeStore) {
      setStoreName(activeStore.name || "");
      setOwnerName(activeStore.owner_name || "");
      setPhone(activeStore.phone || "");
      setAddress(activeStore.address || "");
      setGstin(activeStore.gstin || "");
      setUpiVpa(activeStore.upi_vpa || "");
    }
  }, [activeStore]);

  const isOwner = activeStore?.role === "owner";

  async function handleSavePreferences(e) {
    e.preventDefault();
    setPrefBusy(true);
    setPrefStatus("");
    setPrefError("");
    try {
      await updatePreferences({
        display_language: displayLanguage,
        voice_input_language: voiceInputLanguage,
        voice_response_language: voiceResponseLanguage,
      });
      setPrefStatus(t("settings:preferencesSaved"));
    } catch (err) {
      setPrefError(err?.message || "Failed to save preferences.");
    } finally {
      setPrefBusy(false);
    }
  }

  async function handleSaveStore(e) {
    e.preventDefault();
    if (!activeStore || !isOwner) return;
    setStoreBusy(true);
    setStoreStatus("");
    setStoreError("");
    try {
      await updateStoreProfile(activeStore.id, {
        name: storeName,
        owner_name: ownerName,
        phone,
        address,
        gstin,
        upi_vpa: upiVpa,
      });
      setStoreStatus(t("settings:storeSaved"));
    } catch (err) {
      setStoreError(err?.message || "Failed to update store.");
    } finally {
      setStoreBusy(false);
    }
  }

  async function handleCreateStore(e) {
    e.preventDefault();
    if (!newStoreName.trim()) return;
    setNewStoreBusy(true);
    setNewStoreStatus("");
    try {
      await createStore({
        name: newStoreName.trim(),
        default_display_language: displayLanguage,
        default_voice_input_language: voiceInputLanguage,
        default_voice_response_language: voiceResponseLanguage,
      });
      setNewStoreName("");
      setNewStoreStatus(t("settings:storeCreated"));
      if (typeof onStoreChanged === "function") await onStoreChanged();
    } finally {
      setNewStoreBusy(false);
    }
  }

  return (
    <div className="settings-stack">
      <section className="panel full-panel">
        <div className="panel-heading">
          <div>
            <h3>
              <Globe size={15} /> {t("settings:languageSectionTitle")}
            </h3>
            <p>{t("settings:languageSectionSubtitle")}</p>
          </div>
        </div>
        <form className="settings-form" onSubmit={handleSavePreferences}>
          <div className="settings-grid">
            <label>
              <b>{t("settings:displayLanguageLabel")}</b>
              <small>{t("settings:displayLanguageHelp")}</small>
              <select
                aria-label={t("settings:displayLanguageLabel")}
                value={displayLanguage}
                onChange={(e) => setDisplayLanguage(e.target.value)}
                disabled={prefBusy}
              >
                {SUPPORTED_LOCALES.map((loc) => (
                  <option key={loc.code} value={loc.code}>
                    {loc.label} — {loc.nativeLabel} ({loc.code})
                  </option>
                ))}
              </select>
            </label>

            <label>
              <b>{t("settings:voiceInputLanguageLabel")}</b>
              <small>{t("settings:voiceInputLanguageHelp")}</small>
              <select
                aria-label={t("settings:voiceInputLanguageLabel")}
                value={voiceInputLanguage}
                onChange={(e) => setVoiceInputLanguage(e.target.value)}
                disabled={prefBusy}
              >
                {VOICE_INPUT_OPTIONS.map((code) => {
                  if (code === "auto") {
                    return (
                      <option key="auto" value="auto">
                        {t("settings:autoDetectOption")}
                      </option>
                    );
                  }
                  const loc = SUPPORTED_LOCALES.find((l) => l.code === code);
                  return (
                    <option key={code} value={code}>
                      {loc ? `${loc.label} — ${loc.nativeLabel} (${loc.code})` : code}
                    </option>
                  );
                })}
              </select>
            </label>

            <label>
              <b>{t("settings:voiceResponseLanguageLabel")}</b>
              <small>{t("settings:voiceResponseLanguageHelp")}</small>
              <select
                aria-label={t("settings:voiceResponseLanguageLabel")}
                value={voiceResponseLanguage}
                onChange={(e) => setVoiceResponseLanguage(e.target.value)}
                disabled={prefBusy}
              >
                {SUPPORTED_LOCALES.map((loc) => (
                  <option key={loc.code} value={loc.code}>
                    {loc.label} — {loc.nativeLabel} ({loc.code})
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="settings-actions">
            {prefStatus && <span className="settings-success">{prefStatus}</span>}
            {prefError && <span className="field-error">{prefError}</span>}
            <button type="submit" className="save-button" disabled={prefBusy}>
              <Check size={15} /> {t("settings:savePreferences")}
            </button>
          </div>
        </form>
      </section>

      <section className="panel full-panel">
        <div className="panel-heading">
          <div>
            <h3>
              <Store size={15} /> {t("settings:storeSectionTitle")}
            </h3>
            <p>{t("settings:storeSectionSubtitle")}</p>
          </div>
        </div>
        {!isOwner && <p className="notice">{t("settings:ownerOnlyHint")}</p>}
        <form className="settings-form" onSubmit={handleSaveStore}>
          <div className="settings-grid">
            <label>
              <b>{t("settings:storeNameLabel")}</b>
              <input
                value={storeName}
                onChange={(e) => setStoreName(e.target.value)}
                disabled={!isOwner || storeBusy}
                required
              />
            </label>
            <label>
              <b>{t("settings:ownerNameLabel")}</b>
              <input
                value={ownerName}
                onChange={(e) => setOwnerName(e.target.value)}
                disabled={!isOwner || storeBusy}
              />
            </label>
            <label>
              <b>{t("settings:phoneLabel")}</b>
              <input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                disabled={!isOwner || storeBusy}
              />
            </label>
            <label>
              <b>{t("settings:addressLabel")}</b>
              <input
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                disabled={!isOwner || storeBusy}
              />
            </label>
            <label>
              <b>{t("settings:gstinLabel")}</b>
              <input
                value={gstin}
                onChange={(e) => setGstin(e.target.value)}
                disabled={!isOwner || storeBusy}
              />
            </label>
            <label>
              <b>{t("settings:upiVpaLabel")}</b>
              <input
                value={upiVpa}
                onChange={(e) => setUpiVpa(e.target.value)}
                disabled={!isOwner || storeBusy}
              />
            </label>
          </div>
          <div className="settings-actions">
            {storeStatus && <span className="settings-success">{storeStatus}</span>}
            {storeError && <span className="field-error">{storeError}</span>}
            <button type="submit" className="save-button" disabled={!isOwner || storeBusy}>
              <Check size={15} /> {t("settings:saveStore")}
            </button>
          </div>
        </form>
      </section>

      <section className="panel full-panel">
        <div className="panel-heading">
          <div>
            <h3>
              <Plus size={15} /> {t("settings:createStoreTitle")}
            </h3>
          </div>
        </div>
        <form className="inline-create-store" onSubmit={handleCreateStore}>
          <input
            aria-label={t("settings:storeNameLabel")}
            placeholder={t("settings:storeNameLabel")}
            value={newStoreName}
            onChange={(e) => setNewStoreName(e.target.value)}
            disabled={newStoreBusy}
            required
          />
          <button type="submit" className="save-button" disabled={newStoreBusy || !newStoreName.trim()}>
            <Plus size={15} /> {t("settings:createStoreButton")}
          </button>
          {newStoreStatus && <span className="settings-success">{newStoreStatus}</span>}
        </form>
      </section>
    </div>
  );
}
