"use client";
import { useApi } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

/** Scrolling tape of REAL watchlist quotes. Unavailable symbols say so; nothing is invented. */
export function TickerTape() {
  const { lang, t } = useI18n();
  const { data } = useApi<any[]>("/market/watchlist", 10000);
  if (!data?.length) return null;
  const items = data.map((w) => (
    <span key={w.symbol} className="flex items-center gap-2 px-5 text-xs whitespace-nowrap">
      <span className="font-semibold tracking-wide text-ink">{w.symbol}</span>
      {w.price === null ? <span className="text-ink-3">{t("unavailable")}</span> : (
        <>
          <span className="num text-ink">{fmtPrice(w.price, lang)}</span>
          <span className={`num ${w.change_pct_24h >= 0 ? "text-good" : "text-[#ff6b6c]"}`}>
            {w.change_pct_24h >= 0 ? "▲" : "▼"} {fmtPct(w.change_pct_24h)}
          </span>
        </>
      )}
      <span className="ms-3 text-line-strong">|</span>
    </span>
  ));
  // repeat until the track is wide enough, then duplicate once for a seamless loop
  const reps = Math.max(1, Math.ceil(8 / data.length));
  const run = Array.from({ length: reps }, (_, i) => <span key={i} className="flex">{items}</span>);
  return (
    <div className="relative overflow-hidden border-b border-line bg-black/40" aria-label="Live quotes">
      <div className="ticker-track py-1.5">{run}{run}</div>
      <div className="pointer-events-none absolute inset-y-0 start-0 w-10 bg-gradient-to-r from-bg to-transparent rtl:bg-gradient-to-l" />
      <div className="pointer-events-none absolute inset-y-0 end-0 w-10 bg-gradient-to-l from-bg to-transparent rtl:bg-gradient-to-r" />
    </div>
  );
}
