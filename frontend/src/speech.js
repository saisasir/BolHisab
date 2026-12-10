import { resolveSupportedLocale } from "./i18n/locales";

/**
 * Spoken wording for money. Rounds to paise first, so floats such as 0.1 + 0.2 are
 * never read out raw.
 */
export function spokenRupees(amount) {
  const paise = Math.round(Number(amount) * 100);
  if (!Number.isFinite(paise)) return "an amount that is not available";
  const sign = paise < 0 ? "minus " : "";
  const absolute = Math.abs(paise);
  const rupees = Math.floor(absolute / 100);
  const remainder = absolute % 100;
  if (remainder === 0) return `${sign}${rupees} rupees`;
  return `${sign}${rupees} rupees and ${remainder} paise`;
}

/**
 * Detect whether browser speechSynthesis reports a voice for `locale`.
 * Returns true if `getVoices` is unavailable or still loading (`[]`) so browsers
 * that load voices asynchronously are not prematurely blocked.
 */
export function isBrowserVoiceAvailable(synth, locale) {
  if (!synth) return false;
  if (typeof synth.getVoices !== "function") return true;
  const voices = synth.getVoices();
  if (!Array.isArray(voices) || voices.length === 0) return true;
  const prefix = resolveSupportedLocale(locale).split("-")[0].toLowerCase();
  return voices.some((v) => String(v.lang || "").toLowerCase().startsWith(prefix));
}

/**
 * Modular TTSProvider abstraction over browser speechSynthesis with configurable
 * locale, voice-availability reporting, and a future serverFallback hook.
 */
export function createSpeaker({
  isMuted = () => false,
  synth,
  Utterance,
  lang = "en-IN",
  serverFallback = null,
} = {}) {
  let activeLang = resolveSupportedLocale(lang);

  return {
    get lang() {
      return activeLang;
    },
    setLang(nextLang) {
      activeLang = resolveSupportedLocale(nextLang);
    },
    canSpeak(targetLang = activeLang) {
      return Boolean(synth && Utterance) && isBrowserVoiceAvailable(synth, targetLang);
    },
    speakWithStatus(text, overrideLang) {
      const targetLang = resolveSupportedLocale(overrideLang || activeLang);
      if (isMuted()) {
        return { spoken: false, reason: "muted", locale: targetLang };
      }
      if (!synth || !Utterance) {
        if (typeof serverFallback === "function") {
          serverFallback(text, targetLang);
          return { spoken: true, reason: "server-fallback", locale: targetLang };
        }
        return { spoken: false, reason: "unsupported", locale: targetLang };
      }
      if (!isBrowserVoiceAvailable(synth, targetLang)) {
        if (typeof serverFallback === "function") {
          serverFallback(text, targetLang);
          return { spoken: true, reason: "server-fallback", locale: targetLang };
        }
        return { spoken: false, reason: "voice-unavailable", locale: targetLang };
      }
      synth.cancel();
      const utterance = new Utterance(text);
      utterance.lang = targetLang;
      utterance.rate = 0.96;
      synth.speak(utterance);
      return { spoken: true, locale: targetLang };
    },
    speak(text, overrideLang) {
      return this.speakWithStatus(text, overrideLang).spoken;
    },
    cancel() {
      if (synth) synth.cancel();
    },
  };
}

export function browserSpeaker(isMuted, lang = "en-IN") {
  const hasWindow = typeof window !== "undefined";
  return createSpeaker({
    isMuted,
    lang,
    synth: hasWindow && "speechSynthesis" in window ? window.speechSynthesis : undefined,
    Utterance: hasWindow ? window.SpeechSynthesisUtterance : undefined,
  });
}
