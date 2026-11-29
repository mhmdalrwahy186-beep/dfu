"use client";
import { Activity, Bot, Cpu, Database, Gauge, Plug, Wallet } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { EquityChart, VoteBar } from "@/components/charts";
import { LiveSymbolCard, SessionClock } from "@/components/live-hero";
import { ProposalDetail } from "@/components/proposal-detail";
import type { SystemStatus } from "@/components/shell";
import { Badge, Card, DataModeBadge, Empty, ErrorNote, Modal, Pnl, Stat, StatusPill, Table, Td } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useEventRefresh } from "@/lib/events";
import { ago, fmtMoney, fmtNum, fmtPct, fmtPrice, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export default function Dashboard() {
  const { t, lang, tz } = useI18n();
  const pf = useApi<any>("/portfolio", 15000);
  const st = useApi<SystemStatus>("/system/status", 15000);
  const wl = useApi<any[]>("/market/watchlist", 10000);
  const props = useApi<any[]>("/proposals?limit=8", 30000);
  const agents = useApi<any[]>("/agents", 20000);
  const pos = useApi<any[]>("/positions?status=open", 15000);
  const notes = useApi<any[]>("/notifications?limit=8", 30000);
  const [sel, setSel] = useState<string | null>(null);
  const mt5 = useApi<any>(st.data?.market?.provider === "mt5" ? "/mt5/status" : null, 15000);
  const mt5Open = !!mt5.data?.online && Object.values<any>(mt5.data.symbols ?? {}).some((x) => (x.tick_age_s ?? 1e9) < 120);
  useEventRefresh(["consensus", "position", "order"], () => { props.reload(); pf.reload(); pos.reload(); });
  useEventRefresh(["agent.status", "notification"], () => { agents.reload(); notes.reload(); });

  const p = pf.data, s = st.data;
  const ccy = p?.currency ?? "USDT";
  const integ = s?.integrations ?? {};
  const online = (agents.data ?? []).filter((a) => !["offline", "error"].includes(a.status)).length;
  const errors = (agents.data ?? []).filter((a) => a.status === "error").length;
  const healthy = Object.entries(integ).filter(([, v]: any) => v?.configured && v?.healthy).length;
  const configured = Object.entries(integ).filter(([, v]: any) => v?.configured === true).length;

  return (
    <div className="space-y-4">
      <ErrorNote error={pf.error || st.error} />
      {s?.watchlist?.[0] && (
        <div className="grid gap-4 xl:grid-cols-3">
          <LiveSymbolCard symbol={s.watchlist[0]} className="xl:col-span-2" />
          <SessionClock />
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
        <Stat label={t("totalBalance")} value={fmtMoney(p?.cash_balance, ccy, lang)} sub={p?.funds_label ?? t("simulatedFunds")} icon={<Wallet size={13} />} />
        <Stat label={t("available")} value={fmtNum(p?.available_balance, 2, lang)} />
        <Stat label={t("equity")} value={fmtNum(p?.equity, 2, lang)} sub={`start ${fmtNum(p?.starting_balance, 0, lang)}`} />
        <Stat label={t("dailyPnl")} value={<Pnl v={p?.daily_pnl} />} sub={fmtPct(p?.daily_pnl_pct)} tone={p?.daily_pnl < 0 ? "bad" : undefined} />
        <Stat label={t("weeklyPnl")} value={<Pnl v={p?.weekly_realized_pnl} />} />
        <Stat label={t("monthlyPnl")} value={<Pnl v={p?.monthly_realized_pnl} />} />
        <Stat label={t("totalReturn")} value={fmtPct(p?.total_return_pct)} tone={p?.total_return_pct > 0 ? "good" : p?.total_return_pct < 0 ? "bad" : undefined} />
        <Stat label={t("openPositions")} value={p?.open_positions ?? "—"} sub={`${t("closedPositions")}: ${p?.closed_positions ?? "—"}`} />
        <Stat label={t("maxDrawdown")} value={fmtPct(p?.max_drawdown_pct, 2, false)} sub={`current ${fmtPct(p?.current_drawdown_pct, 2, false)}`} />
        <Stat label={t("exposure")} value={fmtPct(p?.exposure_pct, 1, false)} sub={fmtNum(p?.exposure, 2, lang)} />
        <Stat label={t("agentStatus")} value={`${online}/20`} sub={errors ? `${errors} in error` : "no errors"} tone={errors ? "warn" : undefined} icon={<Bot size={13} />} />
        <Stat label={t("connectivity")} value={`${healthy}/${configured}`} sub="healthy / configured" icon={<Plug size={13} />} />
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title={t("equity")} subtitle={t("simulatedFunds")} className="xl:col-span-2">
          {p?.equity_history?.length > 1 ? <EquityChart data={p.equity_history} baseline={p.starting_balance} /> : <Empty>Equity snapshots appear every 5 minutes while the worker runs.</Empty>}
        </Card>
        <Card title={t("systemHealth")}>
          <ul className="space-y-2 text-sm">
            <Row icon={<Gauge size={14} />} label={t("tradingMode")} value={<Badge tone="info">{s?.trading_mode?.toUpperCase() ?? "—"}</Badge>} />
            <Row icon={<Database size={14} />} label={t("dataMode")} value={<DataModeBadge mode={s?.data_mode} />} />
            <Row icon={<Activity size={14} />} label={t("marketStatus")} value={s?.market?.last_error ? <Badge tone="bad">{t("unavailable")}</Badge>
              : s?.market?.provider === "mt5" ? (mt5Open ? <Badge tone="good">{lang === "ar" ? "مفتوح · أسعار حية" : "open · live ticks"}</Badge> : <Badge tone="warn">{lang === "ar" ? "مغلق / لا أسعار" : "closed / no ticks"}</Badge>)
              : <Badge tone="good">24/7 crypto</Badge>} />
            <Row icon={<Cpu size={14} />} label={t("lastUpdate")} value={<span className="num text-xs">{s?.market?.last_success_at ? `${ago(s.market.last_success_at)} ago` : "never"}</span>} />
            <Row icon={<Activity size={14} />} label="Last scan" value={<span className="num text-xs">{s?.last_scan?.at ? `${ago(s.last_scan.at)} ago` : "—"}</span>} />
          </ul>
          {s?.market?.last_error && <p className="mt-3 rounded-md bg-surface-0 p-2 text-[11px] break-words text-[#ff9c9d]">{s.market.last_error}</p>}
          <div className="mt-3 grid grid-cols-2 gap-1.5 text-[11px]">
            {Object.entries(integ).filter(([, v]: any) => typeof v?.configured === "boolean").map(([k, v]: any) => (
              <div key={k} className="flex items-center justify-between rounded-md bg-surface-0 px-2 py-1">
                <span className="text-ink-2">{k}</span>
                <Badge tone={!v.configured ? "muted" : v.healthy ? "good" : "bad"}>{!v.configured ? "off" : v.healthy ? "ok" : "down"}</Badge>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title={t("watchlist")} actions={<Link href="/markets" className="text-xs text-accent">charts →</Link>}>
          {wl.error && <ErrorNote error={wl.error} />}
          <div className="space-y-1">
            {(wl.data ?? []).map((w) => (
              <Link key={w.symbol} href={`/markets?symbol=${w.symbol}`} className="flex items-center justify-between rounded-lg px-2 py-1.5 hover:bg-surface-2">
                <span className="text-sm font-medium">{w.symbol}</span>
                {w.price === null ? <Badge tone="bad">{t("unavailable")}</Badge> : (
                  <span className="flex items-center gap-3"><span className="num text-sm">{fmtPrice(w.price, lang)}</span>
                    <span className={`num w-16 text-end text-xs ${w.change_pct_24h >= 0 ? "text-good" : "text-[#ff7a7b]"}`}>{fmtPct(w.change_pct_24h)}</span></span>
                )}
              </Link>
            ))}
          </div>
        </Card>
        <Card title={t("recentDecisions")} className="xl:col-span-2" actions={<Link href="/consensus" className="text-xs text-accent">all →</Link>}>
          {!props.data?.length ? <Empty>{t("bestDecision")}</Empty> : (
            <div className="space-y-2">
              {props.data.map((x) => (
                <button key={x.id} onClick={() => setSel(x.id)} className="flex w-full flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-0 px-3 py-2 text-start hover:border-line-strong">
                  <StatusPill status={x.consensus?.final_decision ?? x.status} />
                  <span className="text-sm font-medium">{x.symbol}</span><Badge tone="info">{x.direction}</Badge><span className="text-xs text-ink-3">{x.strategy}</span>
                  <div className="w-32"><VoteBar approved={x.consensus?.approved_count ?? 0} rejected={x.consensus?.rejected_count ?? 0} other={x.consensus?.other_count ?? 0} required={x.required_agents.length} /></div>
                  <span className="num text-xs text-ink-2">{x.consensus?.approved_count ?? 0}/{x.required_agents.length}</span>
                  <span className="ms-auto text-xs text-ink-3">{fmtTime(x.created_at, tz, lang)}</span>
                </button>
              ))}
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title={t("openPositions")} className="xl:col-span-2">
          {!pos.data?.length ? <Empty /> : (
            <Table head={[t("symbol"), t("direction"), t("size"), t("entry"), "Last", t("stop"), t("target"), "Unrealized", t("dataMode")]}>
              {pos.data.map((x) => {
                const last = x.last_price ?? x.entry_price;
                const u = (last - x.entry_price) * x.quantity * (x.side === "long" ? 1 : -1);
                return (<tr key={x.id}><Td>{x.symbol}</Td><Td>{x.side}</Td><Td mono>{fmtNum(x.quantity, 6, lang)}</Td><Td mono>{fmtPrice(x.entry_price, lang)}</Td>
                  <Td mono>{fmtPrice(last, lang)}</Td><Td mono>{fmtPrice(x.stop_loss, lang)}</Td><Td mono>{fmtPrice(x.take_profit, lang)}</Td><Td><Pnl v={u} /></Td><Td><DataModeBadge mode={x.data_mode} /></Td></tr>);
              })}
            </Table>
          )}
        </Card>
        <Card title="Notifications">
          {!notes.data?.length ? <Empty /> : (
            <ul className="space-y-2">{notes.data.map((n) => (
              <li key={n.id} className="rounded-lg bg-surface-0 px-3 py-2 text-xs">
                <div className="flex items-center gap-2"><Badge tone={n.severity === "critical" ? "bad" : n.severity === "warning" ? "warn" : "muted"}>{n.category}</Badge><span className="ms-auto text-ink-3">{ago(n.created_at)}</span></div>
                <div className="mt-1 font-medium text-ink">{n.title}</div><div className="mt-0.5 line-clamp-2 text-ink-3">{n.body}</div>
              </li>))}</ul>
          )}
        </Card>
      </div>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Trade decision report" wide>{sel && <ProposalDetail id={sel} />}</Modal>
    </div>
  );
}

function Row({ icon, label, value }: { icon: React.ReactNode; label: string; value: React.ReactNode }) {
  return <li className="flex items-center justify-between gap-2"><span className="flex items-center gap-2 text-ink-2">{icon}{label}</span>{value}</li>;
}
