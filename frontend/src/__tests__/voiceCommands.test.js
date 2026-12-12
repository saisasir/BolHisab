import { describe, it, expect, beforeEach } from "vitest";
import { resolveVoiceCommand, executeVoiceCommand, normalizeSpokenEmail } from "../voiceCommands.js";

beforeEach(() => {
  document.body.innerHTML = `
    <label>Name <input id="name" /></label>
    <label>Password <input id="pw" type="password" /></label>
    <input id="q" type="search" placeholder="Search customers" />
    <button>Save</button><button>Save draft</button><button>Delete</button>`;
});

describe("resolveVoiceCommand", () => {
  it("keeps the casing of spoken values", () => {
    const action = resolveVoiceCommand("Type Ramesh Kumar into name");
    expect(action).toMatchObject({ type: "fill", value: "Ramesh Kumar" });
    expect(action.element.id).toBe("name");
    expect(resolveVoiceCommand("Search for Ramesh").value).toBe("Ramesh");
  });

  it("never fills password fields", () => {
    expect(resolveVoiceCommand("type Hunter2 into password").type).not.toBe("fill");
  });

  it("asks before clicking and prefers an exact name", () => {
    const action = resolveVoiceCommand("click save");
    expect(action.type).toBe("confirm-click");
    expect(action.element.textContent).toBe("Save");
  });

  it("reports unknown buttons as ambiguous", () => {
    expect(resolveVoiceCommand("click nothing").type).toBe("ambiguous");
  });

  it("says so when the page has no search box instead of guessing", () => {
    document.body.innerHTML = "<button>Save</button>";
    const action = resolveVoiceCommand("Search for Ramesh.");
    expect(action.type).toBe("ambiguous");
    expect(action.message).toMatch(/no search box/);
  });

  it("routes known section names", () => {
    expect(resolveVoiceCommand("Open customers")).toEqual({ type: "navigate", path: "/customers" });
    for (const phrase of ["Open customer's.", "open customer", "go to the customers page", "show sale", "open stock arrival"]) {
      expect(resolveVoiceCommand(phrase).type).toBe("navigate");
    }
    expect(resolveVoiceCommand("open customers").path).toBe("/customers");
    expect(resolveVoiceCommand("open sale").path).toBe("/sales");
  });
});

describe("executeVoiceCommand", () => {
  it("fills and clicks", () => {
    const fill = resolveVoiceCommand("type Asha into name");
    expect(executeVoiceCommand(fill)).toBe(true);
    expect(document.getElementById("name").value).toBe("Asha");
    const click = resolveVoiceCommand("click delete");
    let clicked = false;
    click.element.addEventListener("click", () => (clicked = true));
    expect(executeVoiceCommand({ ...click, type: "click" })).toBe(true);
    expect(clicked).toBe(true);
  });
});

describe("spoken email", () => {
  it("turns spoken punctuation into an address", () => {
    expect(normalizeSpokenEmail("super at the rate living dot AI")).toBe("super@living.ai");
    expect(normalizeSpokenEmail("ramesh underscore shop at gmail dot com")).toBe("ramesh_shop@gmail.com");
    expect(normalizeSpokenEmail("Asha@Shop.in")).toBe("asha@shop.in");
  });

  it("is applied when filling an email field but not a name field", () => {
    document.body.innerHTML = '<label>Email <input type="email" id="e" /></label><label>Name <input id="n" /></label>';
    executeVoiceCommand(resolveVoiceCommand("type super at the rate living dot ai into email"));
    expect(document.getElementById("e").value).toBe("super@living.ai");
    executeVoiceCommand(resolveVoiceCommand("type Asha at home into name"));
    expect(document.getElementById("n").value).toBe("Asha at home");
  });
});
