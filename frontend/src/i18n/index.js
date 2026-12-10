import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { LOCALE_CODES, resolveSupportedLocale } from "./locales";

export const NAMESPACES = [
  "common",
  "navigation",
  "dashboard",
  "customers",
  "transactions",
  "inventory",
  "sales",
  "voice",
  "settings",
  "validation",
];

const modules = import.meta.glob("./locales/*/*.json", { eager: true });

export function buildResources() {
  const resources = {};
  for (const code of LOCALE_CODES) {
    resources[code] = {};
  }
  for (const [path, mod] of Object.entries(modules)) {
    const match = path.match(/\.\/locales\/([^/]+)\/([^/]+)\.json$/);
    if (!match) continue;
    const [, locale, ns] = match;
    if (!resources[locale]) resources[locale] = {};
    resources[locale][ns] = mod.default || mod;
  }
  return resources;
}

const resources = buildResources();

export function createI18nInstance(initialLng = "en-IN", { attachReact = false } = {}) {
  const instance = i18n.createInstance();
  if (attachReact) {
    instance.use(initReactI18next);
  }
  instance.init({
    resources,
    lng: resolveSupportedLocale(initialLng),
    fallbackLng: "en-IN",
    ns: NAMESPACES,
    defaultNS: "common",
    interpolation: { escapeValue: false },
    react: { useSuspense: false },
  });
  return instance;
}

const defaultI18n = createI18nInstance("en-IN", { attachReact: true });

export default defaultI18n;
