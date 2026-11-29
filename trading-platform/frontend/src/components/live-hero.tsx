"use client";
import { Clock, TrendingDown, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useApi } from "@/lib/api";
import { cx, fmtPct, fmtPrice } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { DataModeBadge } from "./ui";

/** Big live quote + 24h sparkline for the primary symbol (real data only). */
export function LiveSymbolCard({ symbol, className }: { symbol: string; className?: string }) {
  const { lang, t } = useI18n();
  const wl = useApi<any[]>("/market/watchlist", 5000);
  const c = useApi<any>(`/market/candles?symbol=${symbol}&timeframe=15m&limit=96`, 30000);
  const q = wl.data?.find((w) => w.symbol === symbol);
  const pts: number[] = (c.data?.candles ?? []).map((k: any) => k.close);
  const up = (q?.change_pct_24h ?? 0) >= 0;
  const path = useMemo(() => {
    if (pts.length < 2) return null;
    const min = Math.min(...pts), max = Math.max(...pts), W = 600, H = 120;
    const xy = pts.map((p, i) => [(i / (pts.length - 1)) * W, H - ((p - min) / Math.max(1e-9, max - min)) * (H - 10) - 5]);
    const line = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    return { line, area: `${line} L${W},${H} L0,${H} Z`, hi: max, lo: min };
  }, [pts]);
  const color = up ? "var(--good)" : "var(--critical)";
  return (
    <Link href={`/markets?symbol=${symbol}`} className={cx("glass glow-edge relative block overflow-hidden rounded-xl p-4", className)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold tracking-widest text-ink-3"><span className="live-dot" /> {symbol} · LIVE</div>
          {q?.price === null || q === undefined ? (
            <div className="mt-2 text-2xl font-bold text-ink-3">{t("unavailable")}</div>
          ) : (
            <div className="mt-1 flex items-end gap-3">
              <span className="num text-4xl font-black tracking-tight sm:text-5xl">{fmtPrice(q.price, lang)}</span>
              <span className={cx("num mb-1.5 flex items-center gap-1 text-sm font-semibold", up ? "text-good" : "text-[#ff6b6c]")}>
                {up ? <TrendingUp size={16} /> : <TrendingDown size={16} />}{fmtPct(q.change_pct_24h)}
              </span>
            </div>
          )}
          {path && <div className="num mt-1 text-[11px] text-ink-3">24h H {fmtPrice(path.hi, lang)} · L {fmtPrice(path.lo, lang)}</div>}
        </div>
        <DataModeBadge mode={q?.data_mode} />
      </div>
      {path && (
        <svg viewBox="0 0 600 120" preserveAspectRatio="none" className="mt-3 h-24 w-full" aria-label={`${symbol} last 24 hours`}>
          <defs><linearGradient id="spark" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={color} stopOpacity="0.35" /><stop offset="1" stopColor={color} stopOpacity="0" /></linearGradient></defs>
          <path d={path.area} fill="url(#spark)" />
          <path d={path.line} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
        </svg>
      )}
    </Link>
  );
}

// Approximate session hours in UTC (no DST adjustment) and the usual gold weekly schedule.
const SESSIONS = [
  { key: "Sydney", ar: "سيدني", start: 21, end: 6 },
  { key: "Tokyo", ar: "طوكيو", start: 0, end: 9 },
  { key: "London", ar: "لندن", start: 7, end: 16 },
  { key: "New York", ar: "نيويورك", start: 12, end: 21 },
];
const inSession = (h: number, s: { start: number; end: number }) => (s.start < s.end ? h >= s.start && h < s.end : h >= s.start || h < s.end);

function goldOpen(d: Date) {
  const day = d.getUTCDay(), h = d.getUTCHours() + d.getUTCMinutes() / 60;
  if (day === 6) return false;
  if (day === 0) return h >= 22;
  if (day === 5) return h < 21;
  return !(h >= 21 && h < 22); // daily maintenance break
}
function nextChange(d: Date) {
  const open = goldOpen(d);
  const t = new Date(d);
  for (let i = 0; i < 60 * 24 * 3; i++) {
    t.setUTCMinutes(t.getUTCMinutes() + 1);
    if (goldOpen(t) !== open) return t;
  }
  return null;
}

/** Trading-session clock with gold open/closed status (schedule-based estimate + live tick check). */
export function SessionClock({ className }: { className?: string }) {
  const { lang, tz } = useI18n();
  const ar = lang === "ar";
  const mt5 = useApi<any>("/mt5/status", 15000);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const i = setInterval(() => setNow(new Date()), 30000); return () => clearInterval(i); }, []);
  const h = now.getUTCHours() + now.getUTCMinutes() / 60;
  const scheduleOpen = goldOpen(now);
  const tickAge = mt5.data?.online ? Math.min(...Object.values<any>(mt5.data.symbols ?? {}).map((s) => s.tick_age_s ?? 1e9)) : null;
  const liveTicks = tickAge !== null && tickAge < 120;
  const nc = nextChange(now);
  const mins = nc ? Math.round((nc.getTime() - now.getTime()) / 60000) : null;
  const dur = mins === null ? "" : mins >= 60 ? `${Math.floor(mins / 60)}${ar ? "س" : "h"} ${mins % 60}${ar ? "د" : "m"}` : `${mins}${ar ? "د" : "m"}`;
  const open = liveTicks || (tickAge === null && scheduleOpen);
  return (
    <div className={cx("glass glow-edge rounded-xl p-4", className)}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-xs font-semibold tracking-widest text-ink-3 uppercase"><Clock size={13} /> {ar ? "جلسات السوق" : "Market sessions"}</div>
        <span className="num text-xs text-ink-2">{new Intl.DateTimeFormat(ar ? "ar-u-nu-latn" : "en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit" }).format(now)}</span>
      </div>
      <div className={cx("mt-3 rounded-lg border px-3 py-2", open ? "border-[color:var(--good)]/40 bg-[var(--good-soft)]" : "border-[color:var(--critical)]/40 bg-[var(--critical-soft)]")}>
        <div className={cx("text-lg font-bold", open ? "text-good" : "text-[#ff8e8f]")}>
          {open ? (ar ? "● الذهب مفتوح" : "● Gold market open") : (ar ? "● الذهب مغلق" : "● Gold market closed")}
        </div>
        <div className="text-xs text-ink-2">
          {mins !== null && open === scheduleOpen && (scheduleOpen ? (ar ? `يغلق تقريبًا بعد ${dur}` : `closes in ~${dur}`) : (ar ? `يفتح تقريبًا بعد ${dur}` : `opens in ~${dur}`))}
          {open && !scheduleOpen && (ar ? "أسعار حية من وسيطك" : "live prices from your broker")}
          {!open && scheduleOpen && tickAge !== null && (ar ? "لا أسعار حديثة من الوسيط (عطلة أو صيانة؟)" : "no recent broker prices (holiday or maintenance?)")}
          {tickAge !== null && <span className="ms-2 text-ink-3">· {ar ? "آخر سعر من MT5 قبل" : "last MT5 tick"} {tickAge < 120 ? `${Math.round(tickAge)}s` : `${Math.round(tickAge / 60)}m`}</span>}
        </div>
      </div>
      <div className="mt-3 space-y-1.5" dir="ltr">
        {SESSIONS.map((s) => {
          const active = inSession(h, s);
          const segs = s.start < s.end ? [[s.start, s.end]] : [[s.start, 24], [0, s.end]];
          return (
            <div key={s.key} className="flex items-center gap-2 text-[11px]">
              <span className={cx("w-16 shrink-0", active ? "font-semibold text-accent" : "text-ink-3")}>{ar ? s.ar : s.key}</span>
              <div className="relative h-2 flex-1 rounded bg-surface-0">
                {segs.map(([a, b], i) => <div key={i} className={cx("absolute inset-y-0 rounded", active ? "bg-accent shadow-[0_0_8px_var(--accent-glow)]" : "bg-surface-3")} style={{ left: `${(a / 24) * 100}%`, width: `${((b - a) / 24) * 100}%` }} />)}
                <div className="absolute -inset-y-1 w-0.5 bg-ink" style={{ left: `${(h / 24) * 100}%` }} />
              </div>
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-[10px] text-ink-3">{ar ? "الأوقات تقريبية بتوقيت UTC وتختلف حسب الوسيط والتوقيت الصيفي." : "Approximate UTC hours; exact times vary by broker and daylight saving."}</p>
    </div>
  );
}
