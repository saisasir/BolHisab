// Provider-neutral voice input contract. The browser provider is the default today;
// a future Wispr Flow adapter can be injected without changing app workflows.

import { LOCALE_CODES, resolveSupportedLocale } from "./i18n/locales";

export const VOICE_MESSAGES = Object.freeze({
  noSpeech: "I didn't catch that. Tap the mic to try again, or type your command below.",
  notAllowed:
    "Microphone access is blocked. Allow microphone access in your browser settings, or type your command below.",
  network: "Voice recognition needs an internet connection. Type your command below instead.",
  unavailable:
    "Voice is not available in this browser. Type your command below, or dictate with Wispr Flow into the command box.",
  other: "Voice recognition stopped. Try again, or type your command below.",
});

export function mapVoiceError(code) {
  switch (code) {
    case "no-speech":
      return { kind: "noSpeech", message: VOICE_MESSAGES.noSpeech };
    case "not-allowed":
    case "service-not-allowed":
      return { kind: "notAllowed", message: VOICE_MESSAGES.notAllowed };
    case "network":
      return { kind: "network", message: VOICE_MESSAGES.network };
    case "aborted":
      return null;
    default:
      return { kind: "other", message: VOICE_MESSAGES.other };
  }
}

export function getRecognitionConstructor(scope = globalThis) {
  return scope.SpeechRecognition || scope.webkitSpeechRecognition || null;
}

export function resolveRecognitionLocale(configuredLang = "en-IN", scope = globalThis) {
  if (configuredLang === "auto") {
    const navLang = scope?.navigator?.language;
    if (navLang && LOCALE_CODES.includes(navLang)) {
      return { lang: navLang, mode: "auto" };
    }
    return { lang: "en-IN", mode: "auto" };
  }
  return { lang: resolveSupportedLocale(configuredLang), mode: "explicit" };
}

/**
 * Create a VoiceInputTransport backed by browser SpeechRecognition.
 * Supports dynamic `setLang(locale | "auto")` across the 11 Indian locales.
 */
export function createVoiceSession(
  onEvent,
  { provider, Recognition = getRecognitionConstructor(), lang = "en-IN", scope = globalThis } = {}
) {
  // Providers implement { supported, start(), stop(), setLang(locale) } and emit
  // the same listening/interim/final/error/unavailable/ended events. Keep any
  // future Wispr Flow credentials and authenticated requests behind the backend.
  if (provider) return provider({ onEvent, lang, scope });
  let counter = 0;
  let current = null; // { recognition, token }
  let activeLang = lang;

  const session = {
    get token() {
      return counter;
    },
    get supported() {
      return Boolean(Recognition);
    },
    get lang() {
      return activeLang;
    },
    setLang(nextLang) {
      activeLang = nextLang || "en-IN";
    },
    start() {
      if (!Recognition) {
        onEvent({ type: "unavailable", token: counter, message: VOICE_MESSAGES.unavailable });
        return false;
      }
      session.stop();
      counter += 1;
      const token = counter;
      const recognition = new Recognition();
      const resolved = resolveRecognitionLocale(activeLang, scope);
      recognition.lang = resolved.lang;
      recognition.interimResults = true;
      recognition.continuous = false;
      current = { recognition, token };

      const isCurrent = () => current !== null && current.token === token;
      let produced = false;

      recognition.onresult = (event) => {
        if (!isCurrent()) return;
        let finalText = "";
        let interimText = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const transcript = event.results[i][0].transcript;
          if (event.results[i].isFinal) finalText += transcript;
          else interimText += transcript;
        }
        if (finalText.trim() !== "") {
          produced = true;
          onEvent({
            type: "final",
            token,
            text: finalText.trim(),
            lang: resolved.lang,
            mode: resolved.mode,
          });
        } else if (interimText !== "") {
          onEvent({ type: "interim", token, text: interimText });
        }
      };

      recognition.onerror = (event) => {
        if (!isCurrent()) return;
        const mapped = mapVoiceError(event.error);
        current = null;
        if (mapped) onEvent({ type: "error", token, ...mapped });
      };

      recognition.onend = () => {
        if (!isCurrent()) return;
        current = null;
        if (!produced) {
          onEvent({ type: "error", token, ...mapVoiceError("no-speech") });
        }
        onEvent({ type: "ended", token });
      };

      onEvent({ type: "listening", token, lang: resolved.lang, mode: resolved.mode });
      try {
        recognition.start();
      } catch {
        current = null;
        onEvent({ type: "error", token, ...mapVoiceError("other") });
        return false;
      }
      return true;
    },
    stop() {
      if (!current) return;
      const { recognition } = current;
      current = null;
      counter += 1;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      try {
        recognition.abort();
      } catch {
        try {
          recognition.stop();
        } catch {
          // Already stopped.
        }
      }
    },
  };
  return session;
}

/**
 * Audio capture primitive for a future server-backed speech provider.
 */
export function createAudioCaptureTransport(onEvent, scope = globalThis) {
  let recorder = null;
  let stream = null;
  const mediaDevices = scope?.navigator?.mediaDevices;
  const RecorderCtor = scope?.MediaRecorder;

  return {
    get supported() {
      return Boolean(mediaDevices && typeof mediaDevices.getUserMedia === "function" && RecorderCtor);
    },
    async start(lang = "auto") {
      if (!this.supported) {
        onEvent({ type: "unavailable", message: VOICE_MESSAGES.unavailable });
        return false;
      }
      try {
        stream = await mediaDevices.getUserMedia({ audio: true });
        const chunks = [];
        recorder = new RecorderCtor(stream);
        recorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) chunks.push(e.data);
        };
        recorder.onstop = () => {
          const mimeType = recorder?.mimeType || "audio/webm";
          const blob = new Blob(chunks, { type: mimeType });
          stream?.getTracks?.().forEach((t) => t.stop());
          onEvent({ type: "audio-ready", blob, mimeType, lang });
        };
        recorder.start();
        onEvent({ type: "recording", lang });
        return true;
      } catch {
        onEvent({ type: "error", kind: "notAllowed", message: VOICE_MESSAGES.notAllowed });
        return false;
      }
    },
    stop() {
      if (recorder && recorder.state !== "inactive") {
        recorder.stop();
      }
    },
  };
}
