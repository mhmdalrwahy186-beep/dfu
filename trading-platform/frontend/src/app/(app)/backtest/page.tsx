"use client";
import { Download, FlaskConical, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { DrawdownChart, EquityChart } from "@/components/charts";
import { ValidateAll } from "@/components/validate-all";
import { Badge, Button, Card, DataModeBadge, Empty, ErrorNote, Field, Input, PageHeader, Pnl, Select, Stat, Table, Td } from "@/components/ui";
import { api, downloadUrl, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtNum, fmtPct, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const STRATS = ["trend_following", "trend_pullback", "session_breakout", "momentum", "breakout", "volatility", "mean_reversion"];

export default function Backtest() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const list = useApi<any[]>("/backtests");
  const strategies = useApi<any[]>("/strategies");
  const [f, setF] = useState({ strategy: "trend_following", symbol: "BTCUSDT", timeframe: "1h", days: "180", starting_capital: "1000", fee_pct: "0.1",
    spread_pct: "0.02", slippage_pct: "0.05", latency_bars: "0", risk_per_trade_pct: "0.5", min_reward_risk: "2", agent_filters: "1" });
  const settings = useApi<any>("/settings");
  useEffect(() => {
    // MT5/CFD brokers (e.g. Exness) charge spread, not a percentage commission
    if (settings.data?.market_data_provider === "mt5")
      setF((x) => ({ ...x, symbol: settings.data.watchlist?.[0] ?? x.symbol, fee_pct: "0", spread_pct: "0.02", slippage_pct: "0.02", starting_capital: "10000", days: "1200" }));
  }, [settings.data]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [vmsg, setVmsg] = useState<any>(null);
  const body = () => ({ ...f, days: +f.days, starting_capital: +f.starting_capital, fee_pct: +f.fee_pct, spread_pct: +f.spread_pct, slippage_pct: +f.slippage_pct,
    latency_bars: +f.latency_bars, risk_per_trade_pct: +f.risk_per_trade_pct, min_reward_risk: +f.min_reward_risk, agent_filters: f.agent_filters === "1" });
  const run = async () => {
    setBusy(true); setErr(null);
    try { const r = await api<any>("/backtests", { method: "POST", body: body() }); list.reload(); open(r.id); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const validate = async () => {
    setBusy(true); setErr(null); setVmsg(null);
    try { setVmsg(await api<any>(`/strategies/${f.strategy}/validate`, { method: "POST", body: body() })); strategies.reload(); list.reload(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const open = async (id: string) => setDetail(await api<any>(`/backtests/${id}`));
  const activate = async (key: string, version: number) => {
    try { await api(`/strategies/${key}/activate`, { method: "POST", body: { version, confirm: true } }); strategies.reload(); } catch (e) { setErr((e as Error).message); }
  };
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const m = detail?.metrics;

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_backtest")} subtitle="Next-bar execution, fees, spread, slippage, walk-forward, out-of-sample and Monte Carlo. Past performance does not predict future results." />
      <Card title="Configure">
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Field label={t("strategy")}><Select className="w-full" value={f.strategy} onChange={set("strategy")} options={STRATS.map((s) => ({ value: s, label: s }))} /></Field>
          <Field label={t("symbol")}><Input value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })} /></Field>
          <Field label="Timeframe"><Select className="w-full" value={f.timeframe} onChange={set("timeframe")} options={["15m", "1h", "4h", "1d"].map((s) => ({ value: s, label: s }))} /></Field>
          <Field label="History (days)"><Input type="number" value={f.days} onChange={set("days")} /></Field>
          <Field label="Starting capital"><Input type="number" value={f.starting_capital} onChange={set("starting_capital")} /></Field>
          <Field label="Agent filters"><Select className="w-full" value={f.agent_filters} onChange={set("agent_filters")} options={[{ value: "1", label: "On (deterministic agents)" }, { value: "0", label: "Off (raw strategy)" }]} /></Field>
          <Field label="Fee %"><Input type="number" step="0.01" value={f.fee_pct} onChange={set("fee_pct")} /></Field>
          <Field label="Spread %"><Input type="number" step="0.01" value={f.spread_pct} onChange={set("spread_pct")} /></Field>
          <Field label="Slippage %"><Input type="number" step="0.01" value={f.slippage_pct} onChange={set("slippage_pct")} /></Field>
          <Field label="Latency (bars)"><Input type="number" value={f.latency_bars} onChange={set("latency_bars")} /></Field>
          <Field label="Risk / trade %"><Input type="number" step="0.05" value={f.risk_per_trade_pct} onChange={set("risk_per_trade_pct")} /></Field>
          <Field label="Min R:R"><Input type="number" step="0.1" value={f.min_reward_risk} onChange={set("min_reward_risk")} /></Field>
        </div>
        <ErrorNote error={err} />
        {can("trader") && <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button onClick={validate} disabled={busy}><ShieldCheck size={14} /> Run validation pipeline</Button>
          <Button variant="primary" onClick={run} disabled={busy}><FlaskConical size={14} /> {busy ? t("analyzing") : `${t("run")} backtest`}</Button>
        </div>}
        {vmsg && <div className="mt-3 rounded-lg bg-surface-0 p-3 text-xs">
          <div className="mb-1 font-semibold">Validation v{vmsg.version}: <Badge tone={vmsg.status === "failed" ? "bad" : "warn"}>{vmsg.status}</Badge> <DataModeBadge mode={vmsg.data_source} /></div>
          {Object.entries(vmsg.checks).map(([k, v]) => <div key={k} className={v ? "text-good" : "text-[#ff7a7b]"}>{v ? "✓" : "✕"} {k}</div>)}
          <div className="mt-1 text-ink-3">{vmsg.next_step}</div>
        </div>}
      </Card>

      <ValidateAll body={f} />

      {detail && (
        <Card title={`${detail.strategy} · ${detail.symbols.join(",")}`} actions={<><DataModeBadge mode={detail.data_source} />
          <a href={downloadUrl(`/backtests/${detail.id}/export.csv`)} className="inline-flex h-8 items-center gap-1 rounded-lg border border-line px-2.5 text-xs hover:bg-surface-2"><Download size={13} /> CSV</a></>}>
          {m.skipped_signals && (m.skipped_signals.filters > 0 || m.skipped_signals.risk > 0) && (
            <div className="mb-3 rounded-lg border border-[color:var(--warning)]/30 bg-[var(--warning-soft)] px-3 py-2 text-xs text-warn">
              Signals not traded: {m.skipped_signals.filters} by agent filters (regime/technical/manipulation),{" "}
              {m.skipped_signals.risk} by risk rules (usually reward:risk after fees, spread and slippage below the minimum).
              {m.trades === 0 && " Zero trades: check that Fee/Spread/Slippage match your broker (e.g. Exness gold: no commission, fee 0)."}
            </div>
          )}
          <div className="mb-3 space-y-1">{detail.limitations.map((l: string) => <p key={l} className={`text-[11px] ${l.startsWith("DATA IS SIMULATED") ? "font-semibold text-warn" : "text-ink-3"}`}>• {l}</p>)}</div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
            <Stat label="Total return" value={fmtPct(m.total_return_pct)} tone={m.total_return_pct > 0 ? "good" : m.total_return_pct < 0 ? "bad" : undefined} />
            <Stat label="Annualized" value={m.annualized_return_pct === null ? "n/a" : fmtPct(m.annualized_return_pct)} />
            <Stat label="Win rate" value={fmtPct(m.win_rate, 1, false)} sub={`${m.trades} trades`} />
            <Stat label="Max drawdown" value={fmtPct(m.max_drawdown_pct, 2, false)} />
            <Stat label="Profit factor" value={m.profit_factor === null ? "—" : fmtNum(m.profit_factor, 2)} />
            <Stat label="Sharpe / Sortino" value={`${fmtNum(m.sharpe, 2)} / ${fmtNum(m.sortino, 2)}`} />
            <Stat label="Expectancy" value={`${fmtNum(m.expectancy_r, 3)} R`} sub={<>avg win <Pnl v={m.avg_win} /> · loss <Pnl v={m.avg_loss} /></>} />
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <div><div className="mb-1 text-xs text-ink-3">Equity curve</div><EquityChart data={detail.equity_curve} baseline={detail.params.starting_capital} /></div>
            <div><div className="mb-1 text-xs text-ink-3">Drawdown</div><DrawdownChart data={drawdown(detail.equity_curve)} height={220} /></div>
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <div className="rounded-lg bg-surface-0 p-3 text-xs"><div className="mb-1 font-semibold">Out-of-sample (last 30%)</div>
              return {fmtPct(m.out_of_sample.total_return_pct)} · PF {fmtNum(m.out_of_sample.profit_factor, 2)} · {m.out_of_sample.trades} trades · {fmtNum(m.out_of_sample.expectancy_r, 3)}R</div>
            <div className="rounded-lg bg-surface-0 p-3 text-xs"><div className="mb-1 font-semibold">Walk-forward ({m.walk_forward.folds} folds)</div>
              OOS trades {m.walk_forward.oos_trades ?? 0} · expectancy {fmtNum(m.walk_forward.oos_expectancy_r, 3)}R · win {fmtPct(m.walk_forward.oos_win_rate, 1, false)}</div>
            <div className="rounded-lg bg-surface-0 p-3 text-xs"><div className="mb-1 font-semibold">Monte Carlo ({m.monte_carlo.runs} runs)</div>
              {m.monte_carlo.runs ? <>return p5/p50/p95 {fmtPct(m.monte_carlo.return_pct_p5)} / {fmtPct(m.monte_carlo.return_pct_p50)} / {fmtPct(m.monte_carlo.return_pct_p95)} · P(loss) {(m.monte_carlo.prob_loss * 100).toFixed(0)}%</> : m.monte_carlo.note}</div>
          </div>
          <div className="mt-4"><div className="mb-1 text-xs font-semibold text-ink-2">Baselines — does the extra machinery add value?</div>
            <Table head={["Baseline", "Return", "Max DD", "Trades", "Win rate", "PF"]}>
              <tr className="bg-[var(--accent-soft)]"><Td>{detail.strategy} (this run)</Td><Td mono>{fmtPct(m.total_return_pct)}</Td><Td mono>{fmtPct(m.max_drawdown_pct, 2, false)}</Td><Td mono>{m.trades}</Td><Td mono>{fmtPct(m.win_rate, 1, false)}</Td><Td mono>{fmtNum(m.profit_factor, 2)}</Td></tr>
              {m.baselines.map((b: any) => <tr key={b.name}><Td>{b.name}</Td><Td mono>{fmtPct(b.total_return_pct)}</Td><Td mono>{fmtPct(b.max_drawdown_pct, 2, false)}</Td><Td mono>{b.trades ?? "—"}</Td><Td mono>{b.win_rate !== undefined ? fmtPct(b.win_rate, 1, false) : "—"}</Td><Td mono>{b.profit_factor !== undefined ? fmtNum(b.profit_factor, 2) : "—"}</Td></tr>)}
            </Table>
            <p className="mt-1 text-[11px] text-ink-3">Cost sensitivity: {Object.entries(m.sensitivity).map(([k, v]: any) => `${k}: ${fmtPct(v.total_return_pct)}`).join(" · ")}</p>
          </div>
          <div className="mt-4"><div className="mb-1 text-xs font-semibold text-ink-2">Trades ({detail.trades.length})</div>
            <Table className="max-h-80 overflow-y-auto" head={["Entry", "Exit", "Dir", "Entry px", "Exit px", "P&L", "R", "Reason"]}>
              {detail.trades.slice(-200).reverse().map((x: any, i: number) => <tr key={i}><Td className="text-xs">{fmtTime(x.entry_time, tz, lang)}</Td><Td className="text-xs">{fmtTime(x.exit_time, tz, lang)}</Td><Td>{x.direction}</Td>
                <Td mono>{fmtNum(x.entry, 4)}</Td><Td mono>{fmtNum(x.exit, 4)}</Td><Td><Pnl v={x.pnl} /></Td><Td mono>{fmtNum(x.r_multiple, 2)}</Td><Td>{x.reason}</Td></tr>)}
            </Table>
          </div>
        </Card>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Strategies & versions" subtitle="Only an active, validated version may trade. Activation is an explicit human approval.">
          {(strategies.data ?? []).map((s) => (
            <div key={s.key} className="mb-2 rounded-lg bg-surface-0 p-3 text-xs">
              <div className="flex items-center gap-2"><span className="font-semibold">{s.name}</span><Badge tone={s.status === "validated" ? "good" : s.status === "disabled" ? "bad" : "muted"}>{s.status}</Badge>
                {s.current_version > 0 && <span className="text-ink-3">active v{s.current_version}</span>}</div>
              <p className="mt-1 text-ink-3">{s.description}</p>
              {s.versions.slice(0, 3).map((v: any) => (
                <div key={v.version} className="mt-1 flex flex-wrap items-center gap-2"><span className="num">v{v.version}</span><Badge tone={v.status === "active" ? "good" : v.status === "failed" ? "bad" : "warn"}>{v.status}</Badge>
                  <DataModeBadge mode={v.validation?.data_source} /><span className="text-ink-3">{fmtTime(v.created_at, tz, lang)}</span>
                  {v.status === "awaiting_approval" && can("admin") && <Button size="sm" variant="primary" onClick={() => activate(s.key, v.version)}>Approve & activate</Button>}
                </div>))}
            </div>))}
        </Card>
        <Card title="Previous runs">
          {!list.data?.length ? <Empty /> : (
            <ul className="space-y-1">{list.data.map((b) => (
              <li key={b.id}><button onClick={() => open(b.id)} className="flex w-full flex-wrap items-center gap-3 rounded-lg px-3 py-2 text-start text-xs hover:bg-surface-2">
                <span className="font-medium">{b.strategy}</span><span>{b.symbols.join(",")}</span><DataModeBadge mode={b.data_source} />
                <span className="num">{fmtPct(b.metrics.total_return_pct)}</span><span className="num text-ink-3">{b.metrics.trades} trades</span>
                {b.validation_passed !== undefined && <Badge tone={b.validation_passed ? "good" : "bad"}>{b.validation_passed ? "criteria met" : "criteria not met"}</Badge>}
                <span className="ms-auto text-ink-3">{fmtTime(b.created_at, tz, lang)}</span></button></li>))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}

function drawdown(curve: { t: string; equity: number }[]) {
  let peak = -Infinity;
  return curve.map((p) => { peak = Math.max(peak, p.equity); return { t: p.t, drawdown_pct: peak > 0 ? (p.equity / peak - 1) * 100 : 0 }; });
}
