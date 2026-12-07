import { useEffect, useMemo, useState } from "react";
import GoldChart, { type Bar } from "../components/GoldChart";
import { analysisOverlays, newsMarkers, signalLines, signalMarkers, type OverlayToggles } from "../components/overlays";
import { Card, DataClassBadge, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useThemeMode } from "../components/Layout";
import { useApi, useLiveTick } from "../lib/hooks";
import { useI18n } from "../lib/i18n";

const TFS = ["M1", "M3", "M5", "M15", "M30", "H1", "H4"];

export default function ChartPage() {
  const { t } = useI18n();
  const { light } = useThemeMode();
  const [tf, setTf] = useState("M5");
  const [on, setOn] = useState<OverlayToggles>({ ob: true, fvg: true, liquidity: true, sr: true, sd: false, signals: true, news: true });
  const candles = useApi<{ bars: Bar[]; data_class: string; provider: string; volume_kind: string }>(`/api/market/candles?tf=${tf}&limit=500`, 20000);
  const analysis = useApi<any>("/api/analysis/latest", 30000);
  const active = useApi<any>("/api/signals/active", 15000);
  const recent = useApi<any>("/api/signals?limit=50", 60000);
  const cal = useApi<any>("/api/calendar?days_back=5&days_ahead=2", 120000);
  const tick = useLiveTick();
  const [bars, setBars] = useState<Bar[]>([]);
  useEffect(() => { if (candles.data) setBars(candles.data.bars); }, [candles.data]);
  // update the forming bar with live quotes (visual only; analysis uses closed bars)
  useEffect(() => {
    if (!tick || !bars.length || candles.data?.data_class !== "live") return;
    const step = { M1: 60, M3: 180, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400 }[tf] ?? 300;
    const ts = Math.floor(new Date(tick.time).getTime() / 1000 / step) * step;
    setBars((prev) => {
      const last = prev[prev.length - 1];
      if (!last) return prev;
      if (ts === last.time) return [...prev.slice(0, -1), { ...last, close: tick.bid, high: Math.max(last.high, tick.bid), low: Math.min(last.low, tick.bid) }];
      if (ts > last.time) return [...prev, { time: ts, open: tick.bid, high: tick.bid, low: tick.bid, close: tick.bid, volume: 0 }];
      return prev;
    });
  }, [tick]); // eslint-disable-line

  const ov = useMemo(() => analysisOverlays(analysis.data?.analysis, tf, on), [analysis.data, tf, on]);
  const lines = useMemo(() => [...ov.lines, ...(on.signals ? (active.data?.items ?? []).flatMap(signalLines) : [])], [ov, on.signals, active.data]);
  const markers = useMemo(() => [...(on.news ? newsMarkers(cal.data?.events) : []), ...(on.signals ? signalMarkers(recent.data?.items) : [])], [on, cal.data, recent.data]);

  return (
    <div>
      <PageHeader title={t("nav.chart")} subtitle="Times in Oman time (GST). Candles from the active provider only — never mixed across brokers." />
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {TFS.map((x) => (
            <button key={x} onClick={() => setTf(x)} className={`rounded-md px-2 py-1 text-xs ${x === tf ? "bg-[color:var(--color-gold-500)] text-black" : "surface-2"}`}>{x}</button>
          ))}
          <span className="mx-2 h-4 w-px bg-[color:var(--border)]" />
          {(Object.keys(on) as (keyof OverlayToggles)[]).map((k) => (
            <label key={k} className="flex items-center gap-1 text-xs"><input type="checkbox" checked={on[k]} onChange={(e) => setOn({ ...on, [k]: e.target.checked })} />{{ ob: "Order blocks", fvg: "FVG", liquidity: "Liquidity", sr: "S/R", sd: "Supply/Demand", signals: "Signals", news: "News" }[k]}</label>
          ))}
          <span className="ms-auto flex items-center gap-2 text-xs"><DataClassBadge dc={candles.data?.data_class} /><span className="muted">{candles.data?.provider}</span></span>
        </div>
        {candles.error && <ErrorBox error={candles.error} onRetry={candles.reload} />}
        {candles.loading && !candles.data ? <Loading /> : bars.length ? (
          <GoldChart bars={bars} zones={ov.zones} lines={lines} markers={markers} height={560} light={light} />
        ) : <div className="muted p-10 text-center text-sm">No candles available for {tf}.</div>}
        <p className="muted mt-2 text-xs">Volume shown is broker tick volume (number of price changes), not exchange-traded volume. Zones are drawn from the latest closed-bar analysis.</p>
      </Card>
    </div>
  );
}
