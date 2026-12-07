import { useState } from "react";
import { Breakdown, EquityCurve, MetricsGrid } from "../components/Metrics";
import { Async, Badge, Button, Card, ErrorBox, Field, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

export default function Backtests() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const list = useApi<any>("/api/backtests", 5000);
  const ds = useApi<any>("/api/datasets");
  const [sel, setSel] = useState<string | null>(null);
  const detail = useApi<any>(sel ? `/api/backtests/${sel}` : null);
  const [form, setForm] = useState({ provider: "", start: "", end: "", spread: 0.3, latency_seconds: 2, eval_timeframe: "M5", news_mode: "neutral", initial_balance: 10000 });
  const [err, setErr] = useState<string | null>(null);
  const [wf, setWf] = useState<any>(null);
  const m1sets = (ds.data?.datasets ?? []).filter((d: any) => d.timeframe === "M1");
  const body = () => ({ ...form, start: `${form.start}T00:00:00Z`, end: `${form.end}T00:00:00Z` });

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.backtests")} subtitle="Same engine as live. Pessimistic same-bar handling, spread, slippage, commission and delivery latency included. Results are historical simulations — not live performance." />
      {isAdmin && (
        <Card title="New backtest">
          <div className="grid gap-3 md:grid-cols-4">
            <Field label="Dataset (M1)"><select className="input" value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
              <option value="">—</option>{m1sets.map((d: any) => <option key={d.provider} value={d.provider}>{d.provider} ({d.start.slice(0, 10)} → {d.end.slice(0, 10)}, {d.count} bars)</option>)}</select></Field>
            <Field label="Start"><input className="input" type="date" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></Field>
            <Field label="End"><input className="input" type="date" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} /></Field>
            <Field label="Evaluate every"><select className="input" value={form.eval_timeframe} onChange={(e) => setForm({ ...form, eval_timeframe: e.target.value })}><option>M1</option><option>M5</option><option>M15</option></select></Field>
            <Field label="Spread if not in data"><input className="input num" type="number" step="0.01" value={form.spread} onChange={(e) => setForm({ ...form, spread: +e.target.value })} /></Field>
            <Field label="Latency (s)"><input className="input num" type="number" value={form.latency_seconds} onChange={(e) => setForm({ ...form, latency_seconds: +e.target.value })} /></Field>
            <Field label="News component"><select className="input" value={form.news_mode} onChange={(e) => setForm({ ...form, news_mode: e.target.value })}><option value="neutral">neutral assumption</option><option value="unavailable">unavailable</option></select></Field>
            <div className="flex items-end gap-2">
              <Button variant="gold" disabled={!form.provider || !form.start || !form.end} onClick={async () => {
                setErr(null);
                try { const r = await api("/api/backtests", { method: "POST", body: body() }); setSel(r.id); list.reload(); } catch (e) { setErr(String(e instanceof Error ? e.message : e)); }
              }}>{t("run")}</Button>
              <Button disabled={!form.provider || !form.start || !form.end} onClick={async () => {
                setErr(null); setWf("running");
                try { setWf(await api("/api/backtests/walk-forward", { method: "POST", body: { ...body(), folds: 4 } })); } catch (e) { setWf(null); setErr(String(e instanceof Error ? e.message : e)); }
              }}>Walk-forward</Button>
            </div>
          </div>
          {!m1sets.length && <p className="muted mt-2 text-xs">No M1 history stored. Import a CSV on the Data Providers page or let the live provider accumulate data.</p>}
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
        </Card>
      )}
      {wf && <Card title="Walk-forward (threshold chosen in-sample, evaluated out-of-sample)">
        {wf === "running" ? <p className="muted text-sm">Running…</p> : wf.folds ? (
          <>
            <table className="data"><thead><tr><th>Fold</th><th>Threshold</th><th>IS expectancy</th><th>OOS trades</th><th>OOS expectancy</th><th>OOS win rate</th></tr></thead>
              <tbody>{wf.folds.map((f: any) => <tr key={f.fold}><td>{f.fold}</td><td>{f.chosen_threshold ?? "–"}</td><td className="num">{f.in_sample_expectancy_r ?? "–"}</td><td className="num">{f.oos_trades ?? "–"}</td><td className="num">{f.oos_expectancy_r ?? "–"}</td><td className="num">{f.oos_win_rate ?? "–"}</td></tr>)}</tbody></table>
            <p className="mt-2 text-sm">Mean OOS expectancy: <b className="num">{wf.mean_oos_expectancy_r ?? "–"}R</b></p><p className="muted text-xs">{wf.note}</p>
          </>) : <p className="muted text-sm">{wf.note}</p>}
      </Card>}
      <Card title="Runs">
        <Async state={list}>{(d) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>ID</th><th>{t("created")}</th><th>Data</th><th>{t("status")}</th><th>Trades</th><th>Win rate</th><th>PF</th><th>Expectancy</th><th>Max DD</th></tr></thead>
            <tbody>{d.items.map((b: any) => (
              <tr key={b.id} className="cursor-pointer" onClick={() => setSel(b.id)}>
                <td className="gold-text text-xs">{b.id}</td><td>{fmtTime(b.created_at, lang)}</td><td className="text-xs">{b.config.provider}</td>
                <td><Badge tone={b.status === "done" ? "green" : b.status === "failed" ? "red" : "amber"}>{b.status}{b.status === "running" && b.progress != null ? ` ${(b.progress * 100).toFixed(0)}%` : ""}</Badge></td>
                <td className="num">{b.metrics?.trades ?? "–"}</td><td className="num">{b.metrics?.win_rate != null ? `${(b.metrics.win_rate * 100).toFixed(1)}%` : "–"}</td>
                <td className="num">{b.metrics?.profit_factor ?? "–"}</td><td className="num">{b.metrics?.expectancy_r ?? "–"}</td><td className="num">{b.metrics?.max_drawdown_pct ?? "–"}</td>
              </tr>))}</tbody></table>
            {!d.items.length && <p className="muted p-4 text-sm">No backtests yet.</p>}
          </div>)}
        </Async>
      </Card>
      {sel && <Async state={detail}>{(b) => b.metrics ? (
        <div className="space-y-4">
          <Card title={`Result ${b.id}`}><MetricsGrid m={b.metrics} /><EquityCurve points={b.metrics.equity_curve} /></Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Assumptions"><ul className="list-disc space-y-1 ps-5 text-xs">{b.assumptions.map((a: string) => <li key={a}>{a}</li>)}</ul>
              <KV rows={[["Data", b.data.label], ["Bars", b.data.bars_m1], ["Period", `${b.data.first_bar?.slice(0, 10)} → ${b.data.last_bar?.slice(0, 10)}`], ["Candidates collected", b.n_candidates]]} /></Card>
            <Card title="Monte Carlo (bootstrap of trade sequence)">{b.monte_carlo?.return_pct ? (
              <KV rows={[["Return % (5/50/95 pct)", `${b.monte_carlo.return_pct[5]} / ${b.monte_carlo.return_pct[50]} / ${b.monte_carlo.return_pct[95]}`],
                ["Max DD % (50/95 pct)", `${b.monte_carlo.max_drawdown_pct[50]} / ${b.monte_carlo.max_drawdown_pct[95]}`],
                ["P(loss)", b.monte_carlo.prob_loss], [`P(DD > ${b.monte_carlo.prob_drawdown_over.threshold_pct}%)`, b.monte_carlo.prob_drawdown_over.probability]]} />) : <p className="muted text-sm">{b.monte_carlo?.note}</p>}</Card>
            <Card title="By strategy"><Breakdown rows={b.metrics.by_strategy} keyName="strategy" label="Strategy" /></Card>
            <Card title="By session"><Breakdown rows={b.metrics.by_session} keyName="session" label="Session" /></Card>
            <Card title="By market regime"><Breakdown rows={b.metrics.by_regime} keyName="regime" label="Regime" /></Card>
            <Card title="By direction"><Breakdown rows={b.metrics.by_direction} keyName="direction" label="Direction" /></Card>
          </div>
        </div>) : <Card>{b.error ? <ErrorBox error={b.error} /> : <p className="muted text-sm">Running… {b.progress != null ? `${(b.progress * 100).toFixed(0)}%` : ""}</p>}</Card>}
      </Async>}
    </div>
  );
}
