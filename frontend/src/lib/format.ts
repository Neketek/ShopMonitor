import type { AppSettings, LanguageCode } from "../types/api";

export function formatNumber(
  value: number | null | undefined,
  lang: LanguageCode,
  maxDecimals = 2,
): string {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return "0";
  return num.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: maxDecimals,
  });
}

export function formatMoney(
  value: number | null | undefined,
  settings: Pick<AppSettings, "currency_symbol" | "currency_position"> | undefined,
  lang: LanguageCode,
  options: { unitCost?: boolean } = {},
): string {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const raw = Number(value);
  const num = Math.abs(raw) < 1e-9 ? 0 : raw;
  const isNeg = num < 0;
  const absNum = Math.abs(num);
  let decimals = 2;
  if (options.unitCost && absNum > 0 && absNum < 0.1) {
    decimals = 4;
  } else if (options.unitCost && absNum > 0 && absNum < 1) {
    decimals = 3;
  }

  const formatted = absNum.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", {
    minimumFractionDigits: Math.min(2, decimals),
    maximumFractionDigits: decimals,
  });
  const sym = settings?.currency_symbol || "$";
  const sign = isNeg ? "-" : "";
  if (settings?.currency_position === "suffix") {
    return `${sign}${formatted} ${sym}`;
  }
  return `${sign}${sym}${formatted}`;
}

export function formatDateTime(iso: string | null | undefined, lang: LanguageCode): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function currentLocalDateTimeInput(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function todayLocalDateStr(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * Convert a `<input type="datetime-local">` value into an ISO 8601 string with explicit local timezone offset.
 * Returns null if blank, or throws an Error("Must be a valid ISO date/time") if invalid.
 */
export function localDateTimeInputToIso(value: string | null | undefined): string | null {
  const trimmed = (value ?? "").trim();
  if (!trimmed) return null;
  const d = new Date(trimmed);
  if (Number.isNaN(d.getTime())) {
    throw new Error("Must be a valid ISO date/time");
  }
  const pad = (n: number) => String(n).padStart(2, "0");
  const offsetMin = -d.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const absOffset = Math.abs(offsetMin);
  const offH = pad(Math.floor(absOffset / 60));
  const offM = pad(absOffset % 60);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}${sign}${offH}:${offM}`;
}

/**
 * Normalize locale-formatted decimal input (supports both Ukrainian comma `1,5` and dot `1.5`,
 * plus space/thousands separators). Returns null if the candidate is not a valid in-progress number.
 */
export function normalizeDecimalInput(
  raw: string,
  allowNegative = false,
): string | null {
  let cleaned = raw.replace(/[\s\u00a0\u202f']/g, "");
  if (cleaned.includes(",") && cleaned.includes(".")) {
    cleaned =
      cleaned.lastIndexOf(",") > cleaned.lastIndexOf(".")
        ? cleaned.replace(/\./g, "").replace(/,/g, ".")
        : cleaned.replace(/,/g, "");
  } else if (/^-?[1-9]\d{0,2}(,\d{3}){2,}$/.test(cleaned)) {
    cleaned = cleaned.replace(/,/g, "");
  } else if (/^-?[1-9]\d{0,2}(\.\d{3}){2,}$/.test(cleaned)) {
    cleaned = cleaned.replace(/\./g, "");
  } else {
    cleaned = cleaned.replace(/,/g, ".");
  }
  const pattern = allowNegative ? /^-?\d*\.?\d*$/ : /^\d*\.?\d*$/;
  return pattern.test(cleaned) ? cleaned : null;
}

export function safeFiniteNumber(
  value: string | number | null | undefined,
  fallback = 0,
): number {
  if (value === "" || value == null) return fallback;
  const num = Number(value);
  return Number.isFinite(num) ? num : fallback;
}
