import { useState } from "react";
import { Link } from "react-router";
import { Async, Badge, Button, Card, KV, PageHeader, Stat } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtNum, fmtPct, fmtTime } from "../lib/format";

export default function Paper() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const perf = useApi<any>("/api/paper/performance", 30000);
  const trades = useApi<any>("/api/paper/trades", 30000);
  const [note, setNote] = useState<Record<string, string>>({});
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.paper")} subtitle="Default mode. Positions follow engine signals using real bid/ask quotes, spread, slippage and commission. Simulated — not live trading results."
        actions={isAdmin && <Button onClick={async () => { const c = prompt('Type RESET to reset the paper account to 10,000'); if (c) { await api("/api/paper/reset", { method: "POST", body: { confirm: c, initial_balance: 10000 } }); perf.reload(); trades.reload(); } }}>Reset account</Button>} />
      <Async state={perf}>{(p) => (
        <>
          <Badge tone="amber">{p.label}</Badge>
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
            <Stat label="Balance" value={fmtNum(p.account.balance)} sub={`start ${fmtNum(p.account.initial_balance)}`} tone="gold" />
            <Stat label="Net P&L" value={fmtNum(p.net_pnl)} tone={p.net_pnl >= 0 ? "up" : "down"} />
            <Stat label="Closed trades" value={p.closed_trades} sub={`${p.account.open_positions} open`} />
            <Stat label="Win rate" value={fmtPct(p.win_rate)} />
            <Stat label="Profit factor" value={p.profit_factor ?? "–"} />
            <Stat label="Avg win / loss" value={`${fmtNum(p.avg_win)} / ${fmtNum(p.avg_loss)}`} />
          </div>
          {p.by_strategy.length > 0 && <Card className="mt-4" title="By strategy"><KV rows={p.by_strategy.map((s: any) => [s.strategy, `${s.trades} trades · ${fmtNum(s.net_pnl)} USD`])} /></Card>}
        </>
      )}</Async>
      <Card title="Trade journal">
        <Async state={trades}>{(d) => d.items.length ? (
          <div className="space-y-3">{d.items.map((tr: any) => (
            <div key={tr.id} className="surface-2 rounded-lg p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={tr.direction === "BUY" ? "green" : "red"}>{tr.direction}</Badge><Badge tone={tr.status === "open" ? "blue" : "gray"}>{tr.status}</Badge>
                <span className="num">{tr.lots} lots @ {fmtNum(tr.entry)}</span><span className={`num ${tr.pnl >= 0 ? "up" : "down"}`}>{fmtNum(tr.pnl)} USD</span>
                <span className="muted text-xs">{fmtTime(tr.opened_at, lang)} → {fmtTime(tr.closed_at, lang)}</span>
                {tr.signal_id && <Link className="gold-text text-xs underline" to={`/signals/${tr.signal_id}`}>{tr.signal_id}</Link>}
              </div>
              <ul className="muted mt-2 space-y-0.5 text-xs">{tr.journal.map((j: any, i: number) => <li key={i}>{fmtTime(j.time, lang)} · {j.author}: {j.note}</li>)}</ul>
              {isAdmin && <div className="mt-2 flex gap-2"><input className="input" placeholder="Add a journal note" value={note[tr.id] ?? ""} onChange={(e) => setNote({ ...note, [tr.id]: e.target.value })} />
                <Button small onClick={async () => { await api(`/api/paper/trades/${tr.id}/notes`, { method: "POST", body: { note: note[tr.id] } }); setNote({ ...note, [tr.id]: "" }); trades.reload(); }} disabled={!note[tr.id]}>{t("save")}</Button></div>}
            </div>
          ))}</div>) : <p className="muted text-sm">No paper trades yet. They open automatically when a signal's entry zone is reached.</p>}
        </Async>
      </Card>
    </div>
  );
}
