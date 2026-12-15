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
  const num = Number(value);
  let decimals = 2;
  if (options.unitCost && Math.abs(num) > 0 && Math.abs(num) < 0.1) {
    decimals = 4;
  } else if (options.unitCost && Math.abs(num) > 0 && Math.abs(num) < 1) {
    decimals = 3;
  }

  const formatted = num.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", {
    minimumFractionDigits: Math.min(2, decimals),
    maximumFractionDigits: decimals,
  });
  const sym = settings?.currency_symbol || "$";
  if (settings?.currency_position === "suffix") {
    return `${formatted} ${sym}`;
  }
  return `${sym}${formatted}`;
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
