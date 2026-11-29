"use client";
import { Download } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge, Card, DataModeBadge, Empty, ErrorNote, Input, Modal, PageHeader, Pnl, Select, Table, Td } from "@/components/ui";
import { ProposalDetail } from "@/components/proposal-detail";
import { downloadUrl, useApi } from "@/lib/api";
import { fmtNum, fmtPrice, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export default function Trades() {
  const { t, tz, lang } = useI18n();
  const [symbol, setSymbol] = useState("");
  const [strategy, setStrategy] = useState("");
  const [days, setDays] = useState("");
  const qs = new URLSearchParams({ ...(symbol && { symbol }), ...(strategy && { strategy }), ...(days && { days }) }).toString();
  const { data, error } = useApi<any[]>(`/trades${qs ? `?${qs}` : ""}`, 30000);
  const open = useApi<any[]>("/positions?status=open", 15000);
  const orders = useApi<any[]>("/orders?limit=50", 30000);
  const [sel, setSel] = useState<string | null>(null);
  const totals = useMemo(() => ({ pnl: (data ?? []).reduce((a, x) => a + (x.realized_pnl ?? 0), 0), fees: (data ?? []).reduce((a, x) => a + (x.fees ?? 0), 0) }), [data]);

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_trades")} subtitle="Paper trades executed with virtual funds. Simulated profits are not real earnings."
        actions={<a href={downloadUrl(`/trades/export.csv${qs ? `?${qs}` : ""}`)} className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-3.5 text-sm hover:bg-surface-3"><Download size={14} /> {t("exportCsv")}</a>} />
      <div className="flex flex-wrap gap-2">
        <Input placeholder={t("symbol")} value={symbol} onChange={(e) => setSymbol(e.target.value.toUpperCase())} className="w-36" />
        <Select value={strategy} onChange={(e) => setStrategy(e.target.value)} options={[{ value: "", label: "All strategies" }, ...["trend_following", "trend_pullback", "session_breakout", "momentum", "breakout", "volatility", "mean_reversion"].map((s) => ({ value: s, label: s }))]} />
        <Select value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "", label: "All time" }, { value: "1", label: "24h" }, { value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "365", label: "1 year" }]} />
        <span className="ms-auto self-center text-xs text-ink-3">{data?.length ?? 0} trades · P&L <Pnl v={totals.pnl} /> · fees <span className="num">{fmtNum(totals.fees, 4)}</span></span>
      </div>
      <ErrorNote error={error} />
      <Card title={t("closedPositions")}>
        {!data?.length ? <Empty /> : (
          <Table head={["ID", t("symbol"), t("direction"), t("strategy"), t("entry"), "Exit", t("size"), t("stop"), t("target"), "Opened", "Closed", t("pnl"), t("fees"), "Exit reason", "Agents", t("dataMode")]}>
            {data.map((x) => (
              <tr key={x.id} className="cursor-pointer hover:bg-surface-2" onClick={() => x.proposal_id && setSel(x.proposal_id)}>
                <Td mono className="text-ink-3">{x.id.slice(0, 8)}</Td><Td>{x.symbol}</Td><Td>{x.side}</Td><Td>{x.strategy}</Td>
                <Td mono>{fmtPrice(x.entry_price, lang)}</Td><Td mono>{fmtPrice(x.exit_price, lang)}</Td><Td mono>{fmtNum(x.quantity, 6)}</Td>
                <Td mono>{fmtPrice(x.stop_loss, lang)}</Td><Td mono>{fmtPrice(x.take_profit, lang)}</Td>
                <Td className="text-xs">{fmtTime(x.opened_at, tz, lang)}</Td><Td className="text-xs">{fmtTime(x.closed_at, tz, lang)}</Td>
                <Td><Pnl v={x.realized_pnl} /></Td><Td mono>{fmtNum(x.fees, 4)}</Td><Td><Badge>{x.exit_reason}</Badge></Td>
                <Td className="text-xs">{Object.values(x.agent_decisions).filter((d) => d === "APPROVE").length}/{Object.keys(x.agent_decisions).length} ✓</Td>
                <Td><DataModeBadge mode={x.data_mode} /></Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <Card title={t("openPositions")}>{!open.data?.length ? <Empty /> : (
        <Table head={[t("symbol"), t("direction"), t("size"), t("entry"), t("stop"), t("target"), "Opened", "Entry reason"]}>
          {open.data.map((x) => <tr key={x.id}><Td>{x.symbol}</Td><Td>{x.side}</Td><Td mono>{fmtNum(x.quantity, 6)}</Td><Td mono>{fmtPrice(x.entry_price, lang)}</Td>
            <Td mono>{fmtPrice(x.stop_loss, lang)}</Td><Td mono>{fmtPrice(x.take_profit, lang)}</Td><Td className="text-xs">{fmtTime(x.opened_at, tz, lang)}</Td><Td className="text-xs text-ink-3">{x.entry_reason}</Td></tr>)}
        </Table>)}</Card>
      <Card title="Orders">{!orders.data?.length ? <Empty /> : (
        <Table head={["Client ID", t("symbol"), "Side", "Type", "Purpose", "Qty", "Filled", "Avg price", t("status"), "Reject reason", t("time")]}>
          {orders.data.map((o) => <tr key={o.id}><Td mono className="text-[10px] text-ink-3">{o.client_order_id.slice(0, 24)}</Td><Td>{o.symbol}</Td><Td>{o.side}</Td><Td>{o.order_type}</Td><Td>{o.purpose}</Td>
            <Td mono>{fmtNum(o.quantity, 6)}</Td><Td mono>{fmtNum(o.filled_qty, 6)}</Td><Td mono>{fmtPrice(o.avg_fill_price, lang)}</Td><Td><Badge>{o.status}</Badge></Td>
            <Td className="text-xs text-[#ff9c9d]">{o.reject_reason}</Td><Td className="text-xs">{fmtTime(o.created_at, tz, lang)}</Td></tr>)}
        </Table>)}</Card>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Agent decisions & reasons for entry" wide>{sel && <ProposalDetail id={sel} />}</Modal>
    </div>
  );
}
