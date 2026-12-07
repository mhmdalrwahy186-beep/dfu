import { fmtNum, fmtPct, fmtR } from "../lib/format";
import { Stat } from "./ui";

export function MetricsGrid({ m }: { m: any }) {
  if (!m || !m.trades) return <p className="muted text-sm">{m?.note ?? "No filled trades in this period."}</p>;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
      <Stat label="Trades" value={m.trades} sub={`${m.not_triggered ?? 0} not triggered`} />
      <Stat label="Win rate" value={fmtPct(m.win_rate)} sub={`${m.wins}W / ${m.losses}L / ${m.breakeven}BE`} />
      <Stat label="Profit factor" value={m.profit_factor ?? "–"} tone={m.profit_factor > 1 ? "up" : "down"} />
      <Stat label="Expectancy" value={fmtR(m.expectancy_r)} tone={m.expectancy_r > 0 ? "up" : "down"} sub={`${fmtNum(m.expectancy_currency)} / trade`} />
      <Stat label="Net profit" value={fmtNum(m.net_profit)} sub={`${fmtNum(m.net_return_pct)}% on ${fmtNum(m.initial_balance, 0)}`} tone={m.net_profit > 0 ? "up" : "down"} />
      <Stat label="Max drawdown" value={`${fmtNum(m.max_drawdown_pct)}%`} sub={fmtNum(m.max_drawdown_abs)} tone="down" />
      <Stat label="Sharpe / Sortino" value={`${m.sharpe ?? "–"} / ${m.sortino ?? "–"}`} sub="daily, annualised" />
      <Stat label="Avg win / loss" value={`${fmtR(m.avg_win_r)} / ${fmtR(m.avg_loss_r)}`} />
      <Stat label="Max consec. W / L" value={`${m.max_consecutive_wins} / ${m.max_consecutive_losses}`} />
      <Stat label="Avg duration" value={m.avg_duration_min != null ? `${m.avg_duration_min} min` : "–"} />
      <Stat label="Total R (after costs)" value={fmtR(m.total_r)} sub={`before costs ${fmtR(m.total_r_before_costs)}`} />
      <Stat label="Avg cost" value={fmtR(m.avg_cost_r)} sub="spread+slippage+commission" />
    </div>
  );
}

export function Breakdown({ rows, keyName, label }: { rows?: any[]; keyName: string; label: string }) {
  if (!rows?.length) return null;
  return (
    <div className="scroll-x"><table className="data">
      <thead><tr><th>{label}</th><th>Trades</th><th>Win rate</th><th>Expectancy R</th><th>Total R</th><th>PF</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r[keyName]}><td>{r[keyName]}</td><td className="num">{r.trades}</td><td className="num">{fmtPct(r.win_rate, 0)}</td><td className="num">{r.expectancy_r}</td><td className="num">{r.total_r}</td><td className="num">{r.profit_factor ?? "–"}</td></tr>)}</tbody>
    </table></div>
  );
}

export function EquityCurve({ points }: { points?: { time: string; balance: number }[] }) {
  if (!points || points.length < 2) return null;
  const vals = points.map((p) => p.balance);
  const min = Math.min(...vals), max = Math.max(...vals);
  const w = 800, h = 160;
  const d = points.map((p, i) => `${i ? "L" : "M"}${((i / (points.length - 1)) * w).toFixed(1)},${(h - ((p.balance - min) / (max - min || 1)) * h).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-40 w-full" preserveAspectRatio="none" style={{ direction: "ltr" }} role="img" aria-label="Equity curve">
      <path d={d} fill="none" stroke="#d4af37" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
