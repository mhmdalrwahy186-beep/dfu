// All times are displayed in Oman time (Asia/Muscat, UTC+4). Data is UTC internally.
export const TZ = "Asia/Muscat";

export function fmtTime(iso: string | null | undefined, lang = "en", withDate = true): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  return new Intl.DateTimeFormat(lang === "ar" ? "ar-OM-u-nu-latn" : "en-GB", {
    timeZone: TZ, hour: "2-digit", minute: "2-digit", ...(withDate ? { day: "2-digit", month: "short" } : {}), hour12: false,
  }).format(d);
}

export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined) return "–";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtR(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}R`;
}

export function countdown(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "–";
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return "released";
  const m = Math.floor(ms / 60000);
  const h = Math.floor(m / 60);
  const d = Math.floor(h / 24);
  if (d > 0) return `${d}d ${h % 24}h`;
  if (h > 0) return `${h}h ${m % 60}m`;
  return `${m}m ${Math.floor((ms % 60000) / 1000)}s`;
}

export function statusTone(status: string): "gold" | "green" | "red" | "gray" | "blue" {
  if (status.startsWith("tp")) return "green";
  if (status === "stop_loss_reached" || status === "invalidated") return "red";
  if (status === "active") return "blue";
  if (status === "ready") return "gold";
  return "gray";
}
