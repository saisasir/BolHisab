export const IST_TIMEZONE = "Asia/Kolkata";

export const SUPPORTED_LOCALES = [
  { code: "en-IN", label: "English (India)", nativeLabel: "English (India)" },
  { code: "hi-IN", label: "Hindi", nativeLabel: "हिन्दी" },
  { code: "te-IN", label: "Telugu", nativeLabel: "తెలుగు" },
  { code: "ta-IN", label: "Tamil", nativeLabel: "தமிழ்" },
  { code: "kn-IN", label: "Kannada", nativeLabel: "ಕನ್ನಡ" },
  { code: "mr-IN", label: "Marathi", nativeLabel: "मराठी" },
  { code: "gu-IN", label: "Gujarati", nativeLabel: "ગુજરાતી" },
  { code: "bn-IN", label: "Bengali", nativeLabel: "বাংলা" },
  { code: "ml-IN", label: "Malayalam", nativeLabel: "മലയാളം" },
  { code: "pa-IN", label: "Punjabi", nativeLabel: "ਪੰਜਾਬੀ" },
  { code: "or-IN", label: "Odia", nativeLabel: "ଓଡ଼ିଆ" },
];

export const LOCALE_CODES = SUPPORTED_LOCALES.map((l) => l.code);

export const VOICE_INPUT_OPTIONS = ["auto", ...LOCALE_CODES];

export function resolveSupportedLocale(locale) {
  if (!locale) return "en-IN";
  if (LOCALE_CODES.includes(locale)) return locale;
  const prefix = String(locale).split("-")[0].toLowerCase();
  const match = LOCALE_CODES.find((c) => c.split("-")[0].toLowerCase() === prefix);
  return match || "en-IN";
}

export function formatCurrencyINR(amount, locale = "en-IN") {
  const safeLocale = resolveSupportedLocale(locale);
  const value = Number(amount || 0);
  return new Intl.NumberFormat(safeLocale, {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number.isFinite(value) ? value : 0);
}

export function formatDateIST(input = new Date(), locale = "en-IN") {
  const safeLocale = resolveSupportedLocale(locale);
  const date = input instanceof Date ? input : new Date(input);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(safeLocale, {
    timeZone: IST_TIMEZONE,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

export function formatTimeIST(createdAt, locale = "en-IN") {
  const safeLocale = resolveSupportedLocale(locale);
  let value = String(createdAt ?? "");
  if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(value)) value += "+05:30";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(safeLocale, {
    timeZone: IST_TIMEZONE,
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}
