// Voice input on top of the browser SpeechRecognition API. Each session has a token.
// Callbacks from an older or stopped session are dropped, so late results cannot
// reach the command box.

export const VOICE_MESSAGES = Object.freeze({
  noSpeech: "I didn't catch that. Tap the mic to try again, or type your command below.",
  notAllowed:
    "Microphone access is blocked. Allow microphone access in your browser settings, or type your command below.",
  network: "Voice recognition needs an internet connection. Type your command below instead.",
  unavailable:
    "Voice is not available in this browser. Type your command below, or dictate with Wispr Flow into the command box.",
  other: "Voice recognition stopped. Try again, or type your command below.",
});

/** Map a SpeechRecognition error code to a kind and a user message. Returns null for aborts. */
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

/**
 * Create a voice session.
 * onEvent receives: {type: 'listening'|'interim'|'final'|'error'|'ended'|'unavailable', token, ...}
 * `token` (on the returned object) is the number of the current session.
 */
export function createVoiceSession(onEvent, { Recognition = getRecognitionConstructor() } = {}) {
  let counter = 0;
  let current = null; // {recognition, token}

  const session = {
    get token() {
      return counter;
    },
    get supported() {
      return Boolean(Recognition);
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
      recognition.lang = "en-IN";
      recognition.interimResults = true;
      recognition.continuous = false;
      current = { recognition, token };

      const isCurrent = () => current !== null && current.token === token;
      let produced = false; // true once a non-empty final transcript was emitted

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
          onEvent({ type: "final", token, text: finalText.trim() });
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
          // The session ended without a usable final transcript.
          onEvent({ type: "error", token, ...mapVoiceError("no-speech") });
        }
        onEvent({ type: "ended", token });
      };

      onEvent({ type: "listening", token });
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
      // Drop the token first, so any event that arrives during abort() is ignored.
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
