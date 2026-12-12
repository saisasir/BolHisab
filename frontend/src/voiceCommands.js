const ROUTES = [
  { path: "/", names: ["home", "overview", "dashboard"] },
  { path: "/billing", names: ["billing", "checkout", "new sale", "new bill"] },
  { path: "/sales", names: ["sales", "sale history", "bills"] },
  { path: "/customers", names: ["customers", "customer list"] },
  { path: "/households", names: ["households", "family accounts"] },
  { path: "/products", names: ["products", "catalogue", "catalog"] },
  { path: "/inventory", names: ["inventory", "stock"] },
  { path: "/stock-arrivals", names: ["stock arrivals", "purchases", "new stock"] },
  { path: "/transactions", names: ["transactions", "ledger"] },
  { path: "/settings", names: ["settings", "preferences"] },
];

function norm(value) {
  return String(value || "").trim().toLocaleLowerCase().replace(/\s+/g, " ");
}

function visible(element) {
  if (!element || !element.isConnected || element.matches(":disabled")) return false;
  for (let node = element; node; node = node.parentElement) {
    const style = globalThis.getComputedStyle?.(node);
    if (style?.display === "none" || style?.visibility === "hidden") return false;
  }
  return true;
}

function accessibleName(element) {
  const labelledBy = element.getAttribute("aria-labelledby");
  const labelText = labelledBy
    ? labelledBy.split(/\s+/).map((id) => element.ownerDocument.getElementById(id)?.textContent || "").join(" ")
    : "";
  return norm(
    element.getAttribute("aria-label") ||
      labelText ||
      element.getAttribute("title") ||
      element.innerText ||
      element.textContent
  );
}

function findField(root, query) {
  const wanted = norm(query);
  const fields = [...root.querySelectorAll("input:not([type=hidden]):not([type=password]), textarea, select")].filter(visible);
  const named = fields.map((element) => {
    const label = element.labels ? [...element.labels].map((node) => node.textContent).join(" ") : "";
    const name = norm(
      element.getAttribute("aria-label") ||
        label ||
        element.getAttribute("placeholder") ||
        element.getAttribute("name")
    );
    return { element, name };
  });
  const exact = named.filter((entry) => entry.name === wanted);
  if (exact.length === 1) return { element: exact[0].element };
  const partial = named.filter((entry) => entry.name && (entry.name.includes(wanted) || wanted.includes(entry.name)));
  if (partial.length === 1) return { element: partial[0].element };
  return { ambiguous: partial.length > 1 || exact.length > 1, count: partial.length || exact.length };
}

/** "super at the rate living dot ai" -> "super@living.ai" */
export function normalizeSpokenEmail(value) {
  let text = String(value).trim().toLocaleLowerCase();
  if (!text.includes("@")) {
    text = text.replace(/\s+at the rate(?: of)?\s+/, "@");
    if (!text.includes("@") && /\sdot\s/.test(text)) text = text.replace(/\s+at\s+(?=\S+\s+dot\s)/, "@");
  }
  return text
    .replace(/\s+dot\s+/g, ".")
    .replace(/\s+underscore\s+/g, "_")
    .replace(/\s+(?:dash|hyphen)\s+/g, "-")
    .replace(/\s+/g, "");
}

function isEmailField(element) {
  return (
    element.type === "email" ||
    /email/i.test(`${element.name} ${element.id} ${element.getAttribute("aria-label") || ""} ${element.autocomplete || ""}`)
  );
}

function setValue(element, value) {
  if (element.tagName === "INPUT" && isEmailField(element)) value = normalizeSpokenEmail(value);
  if (element.tagName === "SELECT") {
    const option = [...element.options].find((item) => norm(item.label || item.textContent) === norm(value));
    if (!option) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
    if (setter) setter.call(element, option.value);
    else element.value = option.value;
  } else if (element.tagName === "INPUT" && ["checkbox", "radio"].includes(element.type)) {
    const affirmative = /^(yes|true|on|checked|enable|enabled)$/i.test(value.trim());
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "checked")?.set;
    if (setter) setter.call(element, affirmative);
    else element.checked = affirmative;
  } else {
    const prototype = element.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
    if (setter) setter.call(element, value);
    else element.value = value;
  }
  element.dispatchEvent(new Event("input", { bubbles: true }));
  element.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}

/** Parse voice commands that operate the visible UI, independently of speech provider. */
export function resolveVoiceCommand(command, root = globalThis.document) {
  const text = String(command || "").trim().replace(/\s+/g, " ").replace(/[.!?]+$/, "");
  if (!text || !root) return { type: "unhandled" };
  const lower = text.toLocaleLowerCase();
  if (/^(help|what can i say|show voice commands|voice help)$/.test(lower)) {
    return { type: "help" };
  }

  if (/^(go back|back)$/.test(lower)) return { type: "back" };
  const routeMatch = text.match(/^(?:go to|open|show|take me to|navigate to)\s+(.+)$/i);
  if (routeMatch) {
    const target = norm(routeMatch[1])
      .replace(/^the\s+/, "")
      .replace(/\s+(?:page|tab|screen|section)$/, "")
      .replace(/['\u2019]s$/, "");
    const match = ROUTES.find((route) =>
      route.names.some((name) => name === target || `${name}s` === target || name === `${target}s`)
    );
    if (match) return { type: "navigate", path: match.path };
    const localized = [...root.querySelectorAll("[data-voice-route]")]
      .filter(visible)
      .filter((element) => accessibleName(element) === target);
    if (localized.length === 1) {
      return { type: "navigate", path: localized[0].getAttribute("data-voice-route") };
    }
  }

  const searchMatch = text.match(/^(?:search for|find)\s+(.+)$/i);
  if (searchMatch) {
    const candidates = [...root.querySelectorAll('input[type="search"], input[placeholder], input[aria-label]')]
      .filter(visible)
      .filter((el) => /search|filter/i.test(`${el.getAttribute("aria-label")} ${el.placeholder}`));
    if (candidates.length === 1) return { type: "fill", element: candidates[0], value: searchMatch[1] };
    return {
      type: "ambiguous",
      message: candidates.length
        ? "I found more than one search box. Say the full field label."
        : "There is no search box on this page. Say open customers, products or sales first.",
    };
  }

  const fillMatch = text.match(/^(?:type|enter|fill|write)\s+(.+?)\s+(?:in|into)\s+(.+)$/i);
  if (fillMatch) {
    const result = findField(root, fillMatch[2]);
    if (result.element) return { type: "fill", element: result.element, value: fillMatch[1] };
    if (result.ambiguous) return { type: "ambiguous", message: "I found more than one matching field. Say the full field label." };
  }

  const selectMatch = text.match(/^(?:select|choose)\s+(.+?)\s+(?:in|for)\s+(.+)$/i);
  if (selectMatch) {
    const result = findField(root, selectMatch[2]);
    if (result.element?.tagName === "SELECT") return { type: "fill", element: result.element, value: selectMatch[1] };
    if (result.ambiguous) return { type: "ambiguous", message: "I found more than one matching field. Say the full field label." };
  }

  const clickMatch = text.match(/^(?:click|press|activate)\s+(.+)$/i);
  if (clickMatch) {
    const wanted = norm(clickMatch[1].replace(/^(?:the )?(?:button|link)\s+/i, ""));
    const controls = [...root.querySelectorAll("button, [role=button], a")].filter(visible);
    const exactMatches = controls.filter((element) => accessibleName(element) === wanted);
    const matches = exactMatches.length
      ? exactMatches
      : controls.filter((element) => accessibleName(element).startsWith(`${wanted} `));
    if (matches.length === 1) return { type: "confirm-click", element: matches[0], name: wanted };
    return {
      type: "ambiguous",
      message: matches.length ? "Several controls have that name. Please be more specific." : "I couldn't find that button or link.",
    };
  }

  if (/^(scroll down|move down)$/.test(lower)) return { type: "scroll", direction: 1 };
  if (/^(scroll up|move up)$/.test(lower)) return { type: "scroll", direction: -1 };
  return { type: "unhandled" };
}

export function executeVoiceCommand(action) {
  if (action.type === "fill") return setValue(action.element, action.value);
  if (action.type === "click") {
    if (!visible(action.element)) return false;
    action.element.click();
    return true;
  }
  if (action.type === "scroll") {
    globalThis.scrollBy?.({ top: action.direction * Math.max(300, globalThis.innerHeight * 0.7), behavior: "smooth" });
    return true;
  }
  return false;
}
