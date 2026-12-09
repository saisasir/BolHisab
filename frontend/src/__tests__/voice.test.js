import { describe, it, expect, vi } from "vitest";
import { createVoiceSession, VOICE_MESSAGES } from "../voice.js";

// A mock SpeechRecognition. Tests drive it by calling the handlers the session sets.
function makeRecognitionClass() {
  const instances = [];
  class MockRecognition {
    constructor() {
      this.lang = "";
      this.interimResults = false;
      this.continuous = true;
      this.onresult = null;
      this.onerror = null;
      this.onend = null;
      this.started = false;
      this.aborted = false;
      instances.push(this);
    }
    start() {
      this.started = true;
    }
    abort() {
      this.aborted = true;
    }
    stop() {}
  }
  return { MockRecognition, instances };
}

function finalResult(text) {
  return { resultIndex: 0, results: [{ 0: { transcript: text }, isFinal: true }] };
}

describe("voice session setup", () => {
  it("sets en-IN, interim results on, and continuous off", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const session = createVoiceSession(() => {}, { Recognition: MockRecognition });
    session.start();
    expect(instances[0].lang).toBe("en-IN");
    expect(instances[0].interimResults).toBe(true);
    expect(instances[0].continuous).toBe(false);
  });

  it("reports unsupported when there is no SpeechRecognition interface", () => {
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: null });
    expect(session.supported).toBe(false);
    expect(session.start()).toBe(false);
    expect(events[0].type).toBe("unavailable");
    expect(events[0].message).toContain("Wispr Flow");
  });
});

describe("voice error mapping", () => {
  function startWith(code) {
    const { MockRecognition, instances } = makeRecognitionClass();
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: MockRecognition });
    session.start();
    instances[0].onerror({ error: code });
    return events.filter((e) => e.type === "error");
  }

  it("no-speech shows 'I didn't catch that'", () => {
    const [error] = startWith("no-speech");
    expect(error.kind).toBe("noSpeech");
    expect(error.message).toContain("I didn't catch that");
  });

  it("not-allowed shows microphone instructions", () => {
    const [error] = startWith("not-allowed");
    expect(error.kind).toBe("notAllowed");
    expect(error.message).toBe(VOICE_MESSAGES.notAllowed);
  });

  it("service-not-allowed shows the same microphone instructions", () => {
    const [error] = startWith("service-not-allowed");
    expect(error.kind).toBe("notAllowed");
  });

  it("network shows the internet message", () => {
    const [error] = startWith("network");
    expect(error.kind).toBe("network");
    expect(error.message).toContain("internet connection");
  });

  it("aborted is not shown to the user", () => {
    expect(startWith("aborted")).toHaveLength(0);
  });
});

describe("empty transcripts", () => {
  it("a session that ends without a final transcript reports no-speech", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: MockRecognition });
    session.start();
    instances[0].onresult({ resultIndex: 0, results: [{ 0: { transcript: "" }, isFinal: true }] });
    instances[0].onend();
    const errors = events.filter((e) => e.type === "error");
    expect(errors).toHaveLength(1);
    expect(errors[0].message).toContain("I didn't catch that");
  });

  it("a final transcript is delivered and no error follows", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: MockRecognition });
    session.start();
    instances[0].onresult(finalResult("  Ramesh credit 500 "));
    instances[0].onend();
    expect(events.find((e) => e.type === "final").text).toBe("Ramesh credit 500");
    expect(events.some((e) => e.type === "error")).toBe(false);
  });
});

describe("stopping a session", () => {
  it("stop() aborts recognition and drops results that arrive later", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: MockRecognition });
    session.start();
    const lateHandler = instances[0].onresult;
    session.stop();
    expect(instances[0].aborted).toBe(true);
    expect(instances[0].onresult).toBeNull();

    // A late callback from the stopped session must not reach the command box.
    lateHandler(finalResult("late words"));
    expect(events.some((e) => e.type === "final")).toBe(false);
  });

  it("a restarted session ignores callbacks from the previous session", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const events = [];
    const session = createVoiceSession((e) => events.push(e), { Recognition: MockRecognition });
    session.start();
    const firstHandler = instances[0].onresult;
    session.start();
    firstHandler(finalResult("old session"));
    expect(events.some((e) => e.type === "final")).toBe(false);
    instances[1].onresult(finalResult("new session"));
    expect(events.find((e) => e.type === "final").text).toBe("new session");
  });

  it("the token increases every time a session starts or stops", () => {
    const { MockRecognition } = makeRecognitionClass();
    const session = createVoiceSession(() => {}, { Recognition: MockRecognition });
    const before = session.token;
    session.start();
    const afterStart = session.token;
    session.stop();
    expect(afterStart).toBeGreaterThan(before);
    expect(session.token).toBeGreaterThan(afterStart);
  });

  it("stop() on an idle session does nothing", () => {
    const { MockRecognition, instances } = makeRecognitionClass();
    const session = createVoiceSession(vi.fn(), { Recognition: MockRecognition });
    expect(() => session.stop()).not.toThrow();
    expect(instances).toHaveLength(0);
  });
});
