/**
 * Spoken wording for money. Rounds to paise first, so floats such as 0.1 + 0.2 are
 * never read out raw.
 *   1500      -> "1500 rupees"
 *   1500.5    -> "1500 rupees and 50 paise"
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
 * Speaker with the browser speech API passed in, so tests can supply fakes.
 * `speak` does nothing and returns false when muted or when speech is unsupported.
 */
export function createSpeaker({ isMuted = () => false, synth, Utterance } = {}) {
  return {
    speak(text) {
      if (!synth || !Utterance || isMuted()) return false;
      synth.cancel();
      const utterance = new Utterance(text);
      utterance.lang = "en-IN";
      utterance.rate = 0.96;
      synth.speak(utterance);
      return true;
    },
    cancel() {
      if (synth) synth.cancel();
    },
  };
}

export function browserSpeaker(isMuted) {
  const hasWindow = typeof window !== "undefined";
  return createSpeaker({
    isMuted,
    synth: hasWindow && "speechSynthesis" in window ? window.speechSynthesis : undefined,
    Utterance: hasWindow ? window.SpeechSynthesisUtterance : undefined,
  });
}
