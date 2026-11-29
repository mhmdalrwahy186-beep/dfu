"use client";
import { Badge, Card, Empty, ErrorNote, PageHeader, Pnl, Stat, Table, Td } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtPrice, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export default function Shadow() {
  const { t, tz, lang } = useI18n();
  const agents = useApi<any[]>("/agents");
  const { data, error } = useApi<any>("/shadow", 30000);
  const names = Object.fromEntries((agents.data ?? []).map((a) => [a.agent_id, a.name]));
  const s = data?.summary;
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_shadow")} subtitle="Rejected opportunities simulated forward with realistic costs using only post-decision data. Completely separate from paper results." />
      <div className="rounded-lg border border-[color:var(--warning)]/30 bg-[var(--warning-soft)] px-4 py-2 text-xs font-semibold tracking-wide text-warn">⚠ {data?.label ?? `${t("hypothetical")} — these trades were never executed`}</div>
      <ErrorNote error={error} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Rejected tracked" value={s?.total ?? "—"} sub={`${s?.open ?? 0} unresolved`} />
        <Stat label="Would have won" value={s?.would_have_won ?? "—"} sub="missed opportunities" />
        <Stat label="Losses avoided" value={s?.losses_avoided ?? "—"} />
        <Stat label="Missed P&L (hyp.)" value={<Pnl v={s?.missed_opportunity_pnl} />} />
        <Stat label="Avoided losses (hyp.)" value={<Pnl v={s?.losses_avoided_pnl} />} />
        <Stat label="Approved (paper) P&L" value={<Pnl v={data?.approved_comparison?.paper_pnl} />} sub={`${data?.approved_comparison?.closed_paper_trades ?? 0} closed trades`} />
      </div>
      <Card title="Agent effectiveness (hypothetical)" subtitle="Rejection precision = share of an agent's resolved rejections that would have lost money. Small samples are unreliable.">
        {!data || !Object.keys(data.agent_effectiveness).length ? <Empty>No resolved shadow trades yet.</Empty> : (
          <Table head={["Agent", "Resolved rejections", "Losses avoided", "Wins missed", "Precision", "P&L avoided", "P&L missed"]}>
            {Object.entries(data.agent_effectiveness).sort(([a], [b]) => a.localeCompare(b)).map(([id, e]: any) => (
              <tr key={id}><Td><span className="num text-ink-3">{id}</span> {names[id]}</Td><Td mono>{e.rejections_resolved}</Td><Td mono>{e.losses_avoided}</Td><Td mono>{e.wins_missed}</Td>
                <Td mono>{e.rejection_precision === null ? "—" : `${(e.rejection_precision * 100).toFixed(0)}%`}</Td><Td><Pnl v={e.pnl_avoided} /></Td><Td><Pnl v={e.pnl_missed} /></Td></tr>))}
          </Table>
        )}
      </Card>
      <Card title="Rejected opportunities">
        {!data?.trades?.length ? <Empty /> : (
          <Table head={[t("time"), t("symbol"), t("direction"), t("strategy"), t("entry"), t("stop"), t("target"), t("status"), "Hyp. P&L", "Rejected by", t("reasons")]}>
            {data.trades.map((x: any) => (
              <tr key={x.id}><Td className="text-xs">{fmtTime(x.decision_time, tz, lang)}</Td><Td>{x.symbol}</Td><Td>{x.direction}</Td><Td>{x.strategy}</Td>
                <Td mono>{fmtPrice(x.entry_price, lang)}</Td><Td mono>{fmtPrice(x.stop_loss, lang)}</Td><Td mono>{fmtPrice(x.take_profit, lang)}</Td>
                <Td><Badge tone={x.status === "win" ? "warn" : x.status === "loss" ? "good" : "muted"}>{x.status === "win" ? "missed win" : x.status === "loss" ? "loss avoided" : x.status}</Badge></Td>
                <Td><Pnl v={x.hypothetical_pnl} /></Td><Td className="num text-xs">{x.rejecting_agents.join(", ")}</Td>
                <Td className="max-w-md truncate text-xs text-ink-3" >{x.rejection_reasons[0]}</Td></tr>))}
          </Table>
        )}
      </Card>
    </div>
  );
}
