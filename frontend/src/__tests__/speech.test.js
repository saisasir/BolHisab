import { describe, it, expect, vi } from "vitest";
import { spokenRupees, createSpeaker } from "../speech.js";

describe("spokenRupees", () => {
  it("speaks whole rupees without paise", () => {
    expect(spokenRupees(1500)).toBe("1500 rupees");
  });

  it("speaks paise only when they are not zero", () => {
    expect(spokenRupees(1500.5)).toBe("1500 rupees and 50 paise");
    expect(spokenRupees(0.05)).toBe("0 rupees and 5 paise");
  });

  it("avoids float noise such as 0.1 + 0.2", () => {
    expect(spokenRupees(0.1 + 0.2)).toBe("0 rupees and 30 paise");
  });

  it("speaks negative balances with a minus", () => {
    expect(spokenRupees(-250.25)).toBe("minus 250 rupees and 25 paise");
  });

  it("does not speak NaN", () => {
    expect(spokenRupees(Number.NaN)).toBe("an amount that is not available");
  });
});

describe("createSpeaker", () => {
  function fakeSynth() {
    return { cancel: vi.fn(), speak: vi.fn() };
  }
  class FakeUtterance {
    constructor(text) {
      this.text = text;
    }
  }

  it("speaks in en-IN and cancels any earlier speech first", () => {
    const synth = fakeSynth();
    const speaker = createSpeaker({ synth, Utterance: FakeUtterance });
    expect(speaker.speak("Hello")).toBe(true);
    expect(synth.cancel).toHaveBeenCalled();
    const utterance = synth.speak.mock.calls[0][0];
    expect(utterance.text).toBe("Hello");
    expect(utterance.lang).toBe("en-IN");
  });

  it("stays silent when muted", () => {
    const synth = fakeSynth();
    const speaker = createSpeaker({ synth, Utterance: FakeUtterance, isMuted: () => true });
    expect(speaker.speak("Hello")).toBe(false);
    expect(synth.speak).not.toHaveBeenCalled();
  });

  it("does nothing when speech synthesis is unsupported", () => {
    const speaker = createSpeaker({ synth: undefined, Utterance: undefined });
    expect(speaker.speak("Hello")).toBe(false);
  });
});
