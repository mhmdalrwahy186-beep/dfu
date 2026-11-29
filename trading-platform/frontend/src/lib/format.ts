export function fmtNum(v: number | null | undefined, digits = 2, lang = "en"): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return new Intl.NumberFormat(lang === "ar" ? "ar-u-nu-latn" : "en-US", { maximumFractionDigits: digits, minimumFractionDigits: Math.min(digits, 2) }).format(v);
}

export function fmtPrice(v: number | null | undefined, lang = "en"): string {
  if (v === null || v === undefined) return "—";
  const d = Math.abs(v) >= 1000 ? 2 : Math.abs(v) >= 1 ? 4 : 6;
  return fmtNum(v, d, lang);
}

export function fmtPct(v: number | null | undefined, digits = 2, signed = true): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${signed && v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

export function fmtMoney(v: number | null | undefined, ccy = "USDT", lang = "en"): string {
  if (v === null || v === undefined) return "—";
  return `${fmtNum(v, 2, lang)} ${ccy}`;
}

export function fmtTime(iso: string | null | undefined, tz = "UTC", lang = "en", withDate = true): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return new Intl.DateTimeFormat(lang === "ar" ? "ar-u-nu-latn" : "en-GB", {
    timeZone: tz, hour: "2-digit", minute: "2-digit", ...(withDate ? { year: "numeric", month: "short", day: "2-digit" } : {}),
  }).format(d);
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "—";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  return `${Math.round(s / 86400)}d`;
}

export function cx(...a: (string | false | null | undefined)[]) {
  return a.filter(Boolean).join(" ");
}
