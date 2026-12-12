import { describe, it, expect, beforeEach } from "vitest";
import { resolveVoiceCommand, executeVoiceCommand } from "../voiceCommands.js";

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

  it("routes known section names", () => {
    expect(resolveVoiceCommand("Open customers")).toEqual({ type: "navigate", path: "/customers" });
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
