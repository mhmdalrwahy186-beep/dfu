"use client";
import { CheckCircle2, Rocket, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtNum, fmtPct } from "@/lib/format";
import { Badge, Button, Card, DataModeBadge, ErrorNote, Table, Td } from "./ui";

type Body = Record<string, string | number | boolean>;

/** One click: validate every strategy on the same data and compare them side by side. */
export function ValidateAll({ body }: { body: Body }) {
  const { can } = useAuth();
  const latest = useApi<any>("/strategies/validate-all");
  const [job, setJob] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { if (latest.data && !job) setJob(latest.data); }, [latest.data, job]);
  useEffect(() => {
    if (!job || job.status !== "running") return;
    const t = setInterval(async () => {
      try { setJob(await api(`/strategies/validate-all/${job.id}`)); } catch (e) { setErr((e as Error).message); }
    }, 2000);
    return () => clearInterval(t);
  }, [job]);

  const start = async () => {
    setErr(null);
    try {
      const r = await api<any>("/strategies/validate-all", { method: "POST", body: {
        symbol: body.symbol, timeframe: body.timeframe, days: Number(body.days), starting_capital: Number(body.starting_capital),
        fee_pct: Number(body.fee_pct), spread_pct: Number(body.spread_pct), slippage_pct: Number(body.slippage_pct),
        risk_per_trade_pct: Number(body.risk_per_trade_pct), min_reward_risk: Number(body.min_reward_risk), agent_filters: body.agent_filters === "1" } });
      setJob({ id: r.job_id, status: "running", total: r.total, done: 0, results: [], data_source: r.data_source, bars: r.bars });
    } catch (e) { setErr((e as Error).message); }
  };
  const activate = async (key: string, version: number) => {
    try { await api(`/strategies/${key}/activate`, { method: "POST", body: { version, confirm: true } }); setJob({ ...job, results: job.results.map((r: any) => r.strategy === key ? { ...r, status: "active" } : r) }); }
    catch (e) { setErr((e as Error).message); }
  };
  const pct = job ? Math.round((job.done / Math.max(1, job.total)) * 100) : 0;
  const results = [...(job?.results ?? [])].sort((a: any, b: any) =>
    Object.values(b.checks ?? {}).filter(Boolean).length - Object.values(a.checks ?? {}).filter(Boolean).length);

  return (
    <Card title="Validate all strategies" subtitle={`Runs the full validation pipeline for every strategy on ${body.symbol} ${body.timeframe}, ${body.days} days, with the costs above. Only strategies that pass every check can be activated.`}
      actions={can("trader") && <Button variant="primary" onClick={start} disabled={job?.status === "running"}><Rocket size={14} /> {job?.status === "running" ? "Running…" : "Validate all"}</Button>}>
      <ErrorNote error={err || job?.error} />
      {job && (
        <div className="mb-3">
          <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-ink-2">
            <DataModeBadge mode={job.data_source} /><span className="num">{job.bars} bars</span>
            <span>{job.done}/{job.total} done{job.current ? ` · testing ${job.current}…` : ""}</span>
          </div>
          <div className="h-2 overflow-hidden rounded bg-surface-0"><div className="h-full bg-gradient-to-r from-[#a87400] to-accent transition-all" style={{ width: `${pct}%` }} /></div>
        </div>
      )}
      {results.length > 0 && (
        <Table head={["Strategy", "Result", "Checks", "Trades", "Return", "Profit factor", "OOS PF", "Win rate", "Max DD", ""]}>
          {results.map((r: any) => {
            const checks = Object.entries(r.checks ?? {});
            const passed = checks.filter(([, v]) => v).length;
            return (
              <tr key={r.strategy}>
                <Td><div className="font-medium">{r.name ?? r.strategy}</div><div className="text-[10px] text-ink-3">{r.strategy}</div></Td>
                <Td>{r.status === "awaiting_approval" ? <Badge tone="good"><CheckCircle2 size={12} /> passed</Badge>
                  : r.status === "active" ? <Badge tone="good">active</Badge>
                  : <Badge tone="bad"><XCircle size={12} /> {r.status === "error" ? "error" : "failed"}</Badge>}</Td>
                <Td><span className="num" title={checks.map(([k, v]) => `${v ? "✓" : "✕"} ${k}`).join("\n")}>{passed}/{checks.length || 6}</span></Td>
                <Td mono>{r.trades ?? "—"}</Td><Td mono>{fmtPct(r.total_return_pct)}</Td>
                <Td mono>{r.profit_factor === null || r.profit_factor === undefined ? (r.trades > 0 ? "∞" : "—") : fmtNum(r.profit_factor, 2)}</Td>
                <Td mono>{r.oos_profit_factor === null || r.oos_profit_factor === undefined ? "—" : fmtNum(r.oos_profit_factor, 2)}</Td>
                <Td mono>{fmtPct(r.win_rate, 1, false)}</Td><Td mono>{fmtPct(r.max_drawdown_pct, 2, false)}</Td>
                <Td>{r.status === "awaiting_approval" && can("admin") && <Button size="sm" variant="primary" onClick={() => activate(r.strategy, r.version)}>Approve & activate</Button>}
                  {r.trades === 0 && <span className="text-[11px] text-warn">0 trades: no signals, or costs too high</span>}</Td>
              </tr>
            );
          })}
        </Table>
      )}
      {job?.status === "done" && !results.some((r: any) => r.status === "awaiting_approval" || r.status === "active") && (
        <p className="mt-3 text-xs text-ink-2">No strategy passed. That means none showed a robust edge on this data after costs — the platform will not trade, which is the safe outcome. Do not loosen the criteria to force trades.</p>
      )}
    </Card>
  );
}
