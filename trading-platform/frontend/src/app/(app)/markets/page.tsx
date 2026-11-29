"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { CandleChart, type Level, type Marker } from "@/components/candle-chart";
import { Badge, Card, DataModeBadge, ErrorNote, PageHeader, Select, Skeleton, Tabs } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtNum, fmtPct, fmtPrice } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const TFS = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"];

function Markets() {
  const { t, lang } = useI18n();
  const params = useSearchParams();
  const wl = useApi<any[]>("/market/watchlist", 10000);
  const [symbol, setSymbol] = useState(params.get("symbol") ?? "");
  useEffect(() => { if (!symbol && wl.data?.[0]) setSymbol(wl.data[0].symbol); }, [symbol, wl.data]);
  const [tf, setTf] = useState("1h");
  const [ov, setOv] = useState<Record<string, boolean>>({ ema20: true, ema50: true, ema200: true, bb: false, sr: true, trades: true });
  const c = useApi<any>(symbol ? `/market/candles?symbol=${symbol}&timeframe=${tf}&limit=500` : null, 15000);
  const book = useApi<any>(symbol ? `/market/orderbook?symbol=${symbol}` : null, 5000);
  const positions = useApi<any[]>("/positions?status=all", 30000);

  const overlays = useMemo(() => {
    if (!c.data) return {};
    const o: Record<string, any> = {};
    (["ema20", "ema50", "ema200"] as const).forEach((k) => { if (ov[k]) o[k] = c.data.overlays[k]; });
    if (ov.bb) ["bb_upper", "bb_mid", "bb_lower"].forEach((k) => (o[k] = c.data.overlays[k]));
    return o;
  }, [c.data, ov]);
  const levels = useMemo<Level[]>(() => {
    const out: Level[] = [];
    const ind = c.data?.indicators;
    if (ov.sr && ind) {
      ind.support?.slice(0, 2).forEach((s: any) => out.push({ price: s.price, label: `S ×${s.touches}`, kind: "support" }));
      ind.resistance?.slice(0, 2).forEach((s: any) => out.push({ price: s.price, label: `R ×${s.touches}`, kind: "resistance" }));
    }
    if (ov.trades) (positions.data ?? []).filter((p) => p.symbol === symbol && p.status === "open").forEach((p) => {
      out.push({ price: p.entry_price, label: "ENTRY", kind: "entry" }, { price: p.stop_loss, label: "SL", kind: "stop" }, { price: p.take_profit, label: "TP", kind: "target" });
    });
    return out;
  }, [c.data, ov, positions.data, symbol]);
  const markers = useMemo<Marker[]>(() => {
    if (!ov.trades || !c.data?.candles?.length) return [];
    const first = c.data.candles[0].time;
    const snap = (iso: string) => { const ts = Math.floor(new Date(iso).getTime() / 1000); let best = c.data.candles[0].time;
      for (const k of c.data.candles) { if (k.time <= ts) best = k.time; else break; } return best; };
    const out: Marker[] = [];
    (positions.data ?? []).filter((p) => p.symbol === symbol).forEach((p) => {
      if (new Date(p.opened_at).getTime() / 1000 >= first) out.push({ time: snap(p.opened_at), label: "Entry", kind: "entry" });
      if (p.closed_at && new Date(p.closed_at).getTime() / 1000 >= first) out.push({ time: snap(p.closed_at), label: p.exit_reason ?? "Exit", kind: "exit" });
    });
    return out;
  }, [c.data, ov.trades, positions.data, symbol]);
  const ind = c.data?.indicators;
  const symbols = (wl.data ?? []).map((w) => ({ value: w.symbol, label: w.symbol }));

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_markets")} subtitle="Candlesticks, volume, indicator overlays, support/resistance and paper trade markers"
        actions={<>
          <Select value={symbol} onChange={(e) => setSymbol(e.target.value)} options={symbols.length ? symbols : [{ value: symbol, label: symbol }]} />
          <Tabs tabs={TFS.map((x) => ({ value: x, label: x }))} value={tf} onChange={setTf} />
        </>} />
      <div className="grid gap-4 xl:grid-cols-4">
        <Card className="xl:col-span-3" title={`${symbol} · ${tf}`} actions={<DataModeBadge mode={c.data?.data_mode} />}>
          <div className="mb-2 flex flex-wrap gap-1.5">
            {[["ema20", "EMA 20"], ["ema50", "EMA 50"], ["ema200", "EMA 200"], ["bb", "Bollinger"], ["sr", "S/R"], ["trades", "Trades"]].map(([k, l]) => (
              <button key={k} onClick={() => setOv((o) => ({ ...o, [k]: !o[k] }))} aria-pressed={ov[k]}
                className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] ${ov[k] ? "border-line-strong bg-surface-3 text-ink" : "border-line text-ink-3"}`}>
                {k.startsWith("ema") && <span className="h-0.5 w-3 rounded" style={{ background: `var(--series-${k === "ema20" ? 1 : k === "ema50" ? 2 : 3})` }} />}{l}
              </button>
            ))}
          </div>
          {c.error ? <ErrorNote error={c.error} /> : !c.data ? <Skeleton className="h-[460px]" /> :
            <CandleChart candles={c.data.candles} overlays={overlays} levels={levels} markers={markers} />}
        </Card>
        <div className="space-y-4">
          <Card title="Indicators (last closed bar)">
            {!ind ? <Skeleton className="h-40" /> : (
              <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
                {[["RSI 14", fmtNum(ind.rsi, 1)], ["MACD hist", fmtNum(ind.macd_hist, 5)], ["ADX", fmtNum(ind.adx, 1)], ["ATR %", fmtNum(ind.atr_pct, 3)],
                  ["Stoch RSI K", fmtNum(ind.stoch_k, 1)], ["VWAP (24)", fmtPrice(ind.vwap, lang)], ["EMA 9", fmtPrice(ind.ema?.["9"], lang)], ["EMA 100", fmtPrice(ind.ema?.["100"], lang)],
                  ["ROC 10", fmtPct(ind.roc_10)], ["Vol ratio", fmtNum(ind.volume_ratio, 2)], ["Structure", ind.structure], ["Divergence", ind.divergence ?? "none"]].map(([k, v]) => (
                  <div key={k}><dt className="text-ink-3">{k}</dt><dd className="num text-ink">{v}</dd></div>))}
              </dl>
            )}
            {ind?.candles?.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{ind.candles.map((p: string) => <Badge key={p} tone="info">{p}</Badge>)}</div>}
            {ind?.patterns?.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{ind.patterns.map((p: string) => <Badge key={p}>{p}</Badge>)}</div>}
            {ind?.fib && <div className="mt-3 text-[11px] text-ink-3">Fibonacci: {Object.entries(ind.fib).map(([k, v]) => `${k}=${fmtPrice(v as number, lang)}`).join(" · ")}</div>}
          </Card>
          <Card title="Order book" actions={book.data && <span className="num text-[11px] text-ink-3">spread {fmtNum(book.data.spread_pct, 4)}%</span>}>
            {book.error ? <ErrorNote error={book.error} /> : !book.data ? <Skeleton className="h-40" /> : (
              <div className="num grid grid-cols-2 gap-2 text-[11px]">
                <div>{book.data.bids.slice(0, 10).map(([p, q]: number[], i: number) => <div key={i} className="flex justify-between text-good"><span>{fmtPrice(p, lang)}</span><span className="text-ink-3">{fmtNum(q, 4)}</span></div>)}</div>
                <div>{book.data.asks.slice(0, 10).map(([p, q]: number[], i: number) => <div key={i} className="flex justify-between text-[#ff7a7b]"><span>{fmtPrice(p, lang)}</span><span className="text-ink-3">{fmtNum(q, 4)}</span></div>)}</div>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<Skeleton className="h-96" />}><Markets /></Suspense>;
}
