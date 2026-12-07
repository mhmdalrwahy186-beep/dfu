import { useMemo, useState } from "react";
import { Link } from "react-router";
import GoldChart, { type Bar } from "../components/GoldChart";
import { analysisOverlays, newsMarkers, signalLines } from "../components/overlays";
import SignalTable, { type Signal } from "../components/SignalTable";
import { Badge, Card, DataClassBadge, ErrorBox, PageHeader, Stat } from "../components/ui";
import { useApi, useLive, useLiveTick } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { countdown, fmtNum, fmtTime } from "../lib/format";
import { useThemeMode } from "../components/Layout";

export default function Dashboard() {
  const { t, lang } = useI18n();
  const { light } = useThemeMode();
  const tick = useLiveTick();
  const status = useApi<any>("/api/market/status", 10000);
  const analysis = useApi<any>("/api/analysis/latest", 30000);
  const active = useApi<{ items: Signal[] }>("/api/signals/active", 15000);
  const latest = useApi<{ items: Signal[] }>("/api/signals?limit=6", 30000);
  const candles = useApi<{ bars: Bar[]; data_class: string; provider: string }>("/api/market/candles?tf=M5&limit=250", 30000);
  const cal = useApi<any>("/api/calendar?days_back=0&days_ahead=3", 120000);
  const health = useApi<any>("/api/system/health", 30000);
  const [, setNow] = useState(0);
  useLive(["signal", "signal_update"], () => { active.reload(); latest.reload(); });
  useLive(["decision"], () => { analysis.reload(); setNow(Date.now()); });

  const q = tick?.quality ?? status.data?.quality;
  const last = tick ?? status.data?.last_tick;
  const a = analysis.data?.analysis;
  const dec = analysis.data?.decision;
  const market = status.data?.market;
  const upcoming = (cal.data?.events ?? []).filter((e: any) => e.impact === "high" && new Date(e.scheduled_at) > new Date()).slice(0, 5);
  const overlays = useMemo(() => analysisOverlays(a, "M5", { ob: true, fvg: true, liquidity: true, sr: false, sd: false, signals: true, news: true }), [a]);
  const firstActive = active.data?.items?.[0];
  const failed = (dec?.gates ?? []).filter((g: any) => !g.passed);
  const comps = health.data?.components ?? {};

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.dashboard")} subtitle={t("tagline")} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
        <Stat label={`XAUUSD ${t("bid")}`} value={fmtNum(last?.bid)} tone="gold" sub={<DataClassBadge dc={q?.data_class} />} />
        <Stat label={t("ask")} value={fmtNum(last?.ask)} sub={`${t("spread")} ${fmtNum(last ? last.ask - last.bid : null)}`} />
        <Stat label={t("dataFreshness")} value={q?.tick_age_seconds != null ? `${q.tick_age_seconds}s` : "–"} sub={q?.provider ?? "—"} />
        <Stat label={t("session")} value={market ? t(`sess.${market.session}`) : "–"} sub={market?.kill_zone ?? (market?.open ? t("marketOpen") : t("marketClosed"))} />
        <Stat label={t("marketDirection")} value={a?.bias ?? "–"} tone={a?.bias === "bullish" ? "up" : a?.bias === "bearish" ? "down" : undefined}
          sub={a ? `H4 ${a.bias_detail?.H4?.combined ?? "–"} · H1 ${a.bias_detail?.H1?.combined ?? "–"}` : undefined} />
        <Stat label={t("aiStatus")} value={comps.ai_model?.use_model ? "ML + rules" : "Rule-based"} sub={comps.ai_model?.champion ?? "no champion model"} />
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title={`${t("nav.chart")} · M5`} actions={<Link className="text-xs gold-text underline" to="/chart">{t("details")}</Link>}>
          {candles.error && <ErrorBox error={candles.error} />}
          {candles.data && candles.data.bars.length > 0 ? (
            <>
              <div className="mb-2 flex gap-2 text-xs"><DataClassBadge dc={candles.data.data_class} /><span className="muted">{candles.data.provider}</span></div>
              <GoldChart bars={candles.data.bars} zones={overlays.zones} lines={[...overlays.lines, ...signalLines(firstActive)]} markers={newsMarkers(cal.data?.events)} height={360} light={light} />
            </>
          ) : <div className="muted p-10 text-center text-sm">No candle data yet. Connect a market data provider (Data Providers page).</div>}
        </Card>
        <Card title={t("decision")}>
          {dec ? (
            <div className="space-y-3 text-sm">
              <div className="flex items-center gap-2">
                <Badge tone={dec.decision === "BUY" ? "green" : dec.decision === "SELL" ? "red" : dec.decision === "WAIT" ? "amber" : "gray"}>{dec.decision}</Badge>
                <span className="muted text-xs">{fmtTime(dec.time, lang)}</span>
              </div>
              {dec.watch && <div className="surface-2 rounded-lg p-2 text-xs">Watching: {dec.watch.setup.strategy} {dec.watch.setup.direction} · score {dec.watch.score?.total?.toFixed(0)}</div>}
              {failed.length > 0 && (
                <div>
                  <div className="muted mb-1 text-xs">{t("blockers")}</div>
                  <ul className="space-y-1 text-xs">{failed.map((g: any) => <li key={g.name}>⛔ <b>{g.name}</b> <span className="muted">{g.detail}</span></li>)}</ul>
                </div>
              )}
              {(dec.reasons ?? []).filter((r: string) => !failed.some((g: any) => r.startsWith(g.name))).map((r: string) => <div key={r} className="muted text-xs">• {r}</div>)}
              <p className="muted text-xs">{t("noSignalExplain")}</p>
            </div>
          ) : <div className="muted text-sm">No analysis has run yet.</div>}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title={t("nav.active")}><SignalTable items={active.data?.items ?? []} compact /></Card>
        <Card title={t("upcomingEvents")} actions={<Link className="text-xs gold-text underline" to="/calendar">{t("nav.calendar")}</Link>}>
          {cal.data && !cal.data.calendar_ok && <div className="mb-2 rounded-lg bg-red-500/10 p-2 text-xs text-red-400">Calendar data unavailable — signal generation is blocked.</div>}
          {cal.data?.blackout?.active && <div className="mb-2 rounded-lg bg-amber-500/10 p-2 text-xs text-amber-500">News blackout: {cal.data.blackout.reason}</div>}
          {upcoming.length ? (
            <ul className="space-y-2 text-sm">{upcoming.map((e: any) => (
              <li key={e.id} className="flex justify-between gap-2"><span>{e.country} · {e.name}</span><span className="num muted text-xs">{countdown(e.scheduled_at)}</span></li>
            ))}</ul>
          ) : <div className="muted text-sm">No high-impact events in the next 3 days.</div>}
        </Card>
      </div>
      <Card title={t("latestSignals")} actions={<Link className="text-xs gold-text underline" to="/signals">{t("nav.history")}</Link>}><SignalTable items={latest.data?.items ?? []} /></Card>
    </div>
  );
}
