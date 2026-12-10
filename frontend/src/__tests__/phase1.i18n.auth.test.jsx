import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import App from "../App.jsx";
import defaultI18n, { createI18nInstance, NAMESPACES } from "../i18n";
import {
  formatCurrencyINR,
  formatDateIST,
  formatTimeIST,
  LOCALE_CODES,
  SUPPORTED_LOCALES,
  VOICE_INPUT_OPTIONS,
} from "../i18n/locales";
import { createVoiceSession, createAudioCaptureTransport } from "../voice.js";
import { createSpeaker } from "../speech.js";
import { clearAuthSession, getAuthToken, setAuthSession } from "../api.js";

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const OWNER_USER = {
  id: 1,
  name: "Sai Owner",
  email: "sai@bolhisab.in",
  phone: "9876543210",
  display_language: "en-IN",
  voice_input_language: "auto",
  voice_response_language: "te-IN",
  active_store_id: 1,
  stores: [
    { store_id: 1, store_name: "Sai's General Store", role: "owner" },
    { store_id: 2, store_name: "Sai Branch 2", role: "owner" },
  ],
};

const STORES = [
  {
    id: 1,
    name: "Sai's General Store",
    owner_name: "Sai Owner",
    phone: "9876543210",
    address: "Hyderabad",
    gstin: "",
    upi_vpa: "sai@upi",
    default_display_language: "en-IN",
    default_voice_input_language: "auto",
    default_voice_response_language: "te-IN",
    role: "owner",
    is_active: true,
  },
  {
    id: 2,
    name: "Sai Branch 2",
    owner_name: "Sai Owner",
    phone: "",
    address: "",
    gstin: "",
    upi_vpa: "",
    default_display_language: "en-IN",
    default_voice_input_language: "auto",
    default_voice_response_language: "en-IN",
    role: "owner",
    is_active: true,
  },
];

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  defaultI18n.changeLanguage("en-IN");
  vi.restoreAllMocks();
});

describe("Multilingual i18n architecture", () => {
  it("supports all 11 Indian locales and auto voice input option", () => {
    expect(SUPPORTED_LOCALES).toHaveLength(11);
    expect(LOCALE_CODES).toEqual([
      "en-IN",
      "hi-IN",
      "te-IN",
      "ta-IN",
      "kn-IN",
      "mr-IN",
      "gu-IN",
      "bn-IN",
      "ml-IN",
      "pa-IN",
      "or-IN",
    ]);
    expect(VOICE_INPUT_OPTIONS).toEqual(["auto", ...LOCALE_CODES]);
  });

  it("has complete English baseline translations across all 8 namespaces", () => {
    const i18n = createI18nInstance("en-IN");
    for (const ns of NAMESPACES) {
      const bundle = i18n.getResourceBundle("en-IN", ns);
      expect(bundle).toBeTruthy();
      expect(Object.keys(bundle).length).toBeGreaterThan(0);
    }
    expect(i18n.t("navigation:settings")).toBe("Settings");
    expect(i18n.t("dashboard:totalOutstanding")).toBe("Total outstanding");
  });

  it("falls back to English when a key is missing in another locale", () => {
    const i18n = createI18nInstance("or-IN");
    expect(i18n.t("navigation:settings")).toBe("ସେଟିଂସ୍");
    expect(i18n.t("dashboard:totalOutstanding")).toBe("Total outstanding");
  });

  it("formats INR currency and IST dates cleanly across locales", () => {
    expect(formatCurrencyINR(125000, "en-IN")).toContain("1,25,000");
    expect(formatDateIST("2026-12-10T10:00:00+05:30", "en-IN")).toContain("2026");
    expect(formatTimeIST("2026-12-10T10:05:00", "en-IN")).toMatch(/10:05/);
  });
});

describe("Dynamic voice & speech provider configuration", () => {
  it("configures SpeechRecognition lang dynamically and supports auto mode", () => {
    const instances = [];
    class MockRec {
      constructor() {
        this.lang = "";
        instances.push(this);
      }
      start() {}
      abort() {}
      stop() {}
    }

    const session = createVoiceSession(() => {}, {
      Recognition: MockRec,
      lang: "te-IN",
    });
    session.start();
    expect(instances[0].lang).toBe("te-IN");

    session.setLang("auto");
    session.start();
    expect(instances[1].lang).toBe("en-IN");
  });

  it("provides a MediaRecorder audio capture transport hook", () => {
    const transport = createAudioCaptureTransport(() => {}, {});
    expect(transport.supported).toBe(false);
  });

  it("detects unavailable browser TTS locale instead of pretending playback succeeded", () => {
    const synth = {
      cancel: vi.fn(),
      speak: vi.fn(),
      getVoices: () => [{ lang: "en-IN", name: "English India" }],
    };
    class FakeUtterance {
      constructor(text) {
        this.text = text;
      }
    }

    const speaker = createSpeaker({ synth, Utterance: FakeUtterance, lang: "te-IN" });
    const result = speaker.speakWithStatus("రమేష్ ఖాతాలో ₹500 జోడించబడింది.");
    expect(result.spoken).toBe(false);
    expect(result.reason).toBe("voice-unavailable");
    expect(synth.speak).not.toHaveBeenCalled();

    speaker.setLang("en-IN");
    const ok = speaker.speakWithStatus("Added 500 rupees.");
    expect(ok.spoken).toBe(true);
    expect(synth.speak).toHaveBeenCalledTimes(1);
  });
});

describe("Auth screens, protected routes, store switching & 3-language settings", () => {
  it("shows login screen when unauthenticated and signs in with JWT + store context", async () => {
    const requests = [];
    globalThis.fetch = vi.fn(async (url, init = {}) => {
      const path = String(url).split("?")[0];
      const method = (init.method || "GET").toUpperCase();
      requests.push({ path, method, headers: init.headers || {}, body: init.body });

      if (method === "POST" && path === "/api/v1/auth/login") {
        return json({ access_token: "jwt-123", token_type: "bearer", user: OWNER_USER });
      }
      if (path === "/api/v1/stores") return json(STORES);
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 2300, collected_today: 550, credit_today: 2850, expenses_today: 650 });
      }
      if (path === "/api/v1/customers") return json([{ id: 1, name: "Ramesh", phone: "", balance: 750 }]);
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/health") return json({ status: "ok", app: "BolHisab", storage_mode: "persistent" });
      return json({ detail: "not found" }, 404);
    });

    render(<App />);
    await waitFor(() => expect(screen.getByText("Sign in to BolHisab")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sai@bolhisab.in" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret123" } });
    fireEvent.submit(screen.getByRole("button", { name: /Sign in/ }).closest("form"));

    await waitFor(() => expect(screen.getByText("Ledger synced")).toBeTruthy(), { timeout: 4000 });
    expect(getAuthToken()).toBe("jwt-123");

    const dashCall = requests.find((r) => r.path === "/api/v1/dashboard");
    expect(dashCall.headers.Authorization).toBe("Bearer jwt-123");
    expect(dashCall.headers["X-Store-Id"]).toBe("1");
    expect(dashCall.headers["Accept-Language"]).toBe("en-IN");
  });

  it("saves independent display, voice input, and voice response preferences and switches stores", async () => {
    setAuthSession({ token: "jwt-abc", storeId: 1, locale: "en-IN" });
    let currentUser = { ...OWNER_USER };
    const patches = [];

    globalThis.fetch = vi.fn(async (url, init = {}) => {
      const path = String(url).split("?")[0];
      const method = (init.method || "GET").toUpperCase();
      const body = init.body ? JSON.parse(init.body) : null;

      if (path === "/api/v1/auth/me") return json(currentUser);
      if (path === "/api/v1/stores") return json(STORES);
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      }
      if (path === "/api/v1/customers") return json([]);
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/health") return json({ status: "ok", app: "BolHisab", storage_mode: "persistent" });
      if (method === "PATCH" && path === "/api/v1/users/me/preferences") {
        patches.push(body);
        currentUser = { ...currentUser, ...body };
        return json(currentUser);
      }
      if (method === "PATCH" && path === "/api/v1/stores/2") {
        return json({ ...STORES[1] });
      }
      return json({ detail: "not found" }, 404);
    });

    render(<App />);
    await waitFor(() => expect(screen.getByText("Ledger synced")).toBeTruthy(), { timeout: 4000 });

    // Switch active store from sidebar selector.
    fireEvent.change(screen.getByLabelText("Switch store"), { target: { value: "2" } });
    await waitFor(() => expect(localStorage.getItem("bolhisab.active_store_id")).toBe("2"));

    // Open Settings and configure 3 independent languages: Display=hi-IN, Input=auto, Response=te-IN.
    fireEvent.click(screen.getByRole("button", { name: /Settings/ }));
    await waitFor(() => expect(screen.getByText("Language & Voice Preferences")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Application Display Language"), {
      target: { value: "hi-IN" },
    });
    fireEvent.change(screen.getByLabelText("Voice Input Language"), {
      target: { value: "auto" },
    });
    fireEvent.change(screen.getByLabelText("Voice Response Language"), {
      target: { value: "te-IN" },
    });
    fireEvent.submit(
      screen.getByRole("button", { name: /Save language preferences/ }).closest("form")
    );

    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toEqual({
      display_language: "hi-IN",
      voice_input_language: "auto",
      voice_response_language: "te-IN",
    });

    clearAuthSession();
  });
});
