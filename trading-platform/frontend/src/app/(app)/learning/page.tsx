"use client";
import { Badge, Button, Card, Empty, ErrorNote, PageHeader, Pnl, Stat, Table, Td } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtNum, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const GATES = ["backtest", "out_of_sample", "walk_forward", "paper_trading", "human_approval"];

export default function Learning() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const rep = useApi<any>("/learning/report", 60000);
  const recs = useApi<any[]>("/learning/recommendations", 60000);
  const act = async (path: string, body?: unknown) => { try { await api(path, { method: "POST", body }); } finally { recs.reload(); } };
  const p = rep.data?.paper;
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_learning")} subtitle="Evidence-based recommendations only. Nothing in production changes automatically: every change passes backtest → out-of-sample → walk-forward → paper → human approval."
        actions={can("trader") && <Button onClick={() => act("/learning/generate")}>Generate recommendations</Button>} />
      <ErrorNote error={rep.error} />
      {rep.data?.sample_size_warning && <div className="rounded-lg border border-[color:var(--warning)]/30 bg-[var(--warning-soft)] px-3 py-2 text-xs text-warn">Fewer than 30 closed trades: statistics are not yet reliable.</div>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
        <Stat label="Closed paper trades" value={p?.closed_trades ?? "—"} />
        <Stat label="Win rate" value={p?.win_rate === null || p?.win_rate === undefined ? "—" : `${p.win_rate}%`} />
        <Stat label="Total P&L (virtual)" value={<Pnl v={p?.total_pnl} />} />
        <Stat label="Profit factor" value={p?.profit_factor === null ? "—" : fmtNum(p?.profit_factor, 2)} />
        <Stat label="Expected value / trade" value={<Pnl v={p?.expected_value} />} />
        <Stat label="Max drawdown (abs)" value={fmtNum(p?.max_drawdown_abs, 4, lang)} />
        <Stat label="Fees paid" value={fmtNum(p?.fees, 4, lang)} />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Agent decision distribution">
          {!rep.data || !Object.keys(rep.data.agent_decisions).length ? <Empty /> : (
            <Table head={["Agent", "Approve", "Reject", "Abstain", "Error"]}>
              {Object.entries(rep.data.agent_decisions).sort(([a], [b]) => a.localeCompare(b)).map(([a, s]: any) => <tr key={a}><Td mono>{a}</Td><Td mono>{s.APPROVE}</Td><Td mono>{s.REJECT}</Td><Td mono>{s.ABSTAIN}</Td><Td mono>{s.ERROR}</Td></tr>)}
            </Table>)}
        </Card>
        <Card title="Confidence calibration" subtitle="Win rate of executed trades by approving-agent confidence bucket.">
          {!rep.data || !Object.keys(rep.data.confidence_calibration).length ? <Empty>Requires closed trades.</Empty> : (
            <Table head={["Confidence", "N", "Win rate"]}>
              {Object.entries(rep.data.confidence_calibration).map(([b, v]: any) => <tr key={b}><Td mono>{b}</Td><Td mono>{v.n}</Td><Td mono>{v.win_rate === null ? "—" : `${(v.win_rate * 100).toFixed(0)}%`}</Td></tr>)}
            </Table>)}
        </Card>
      </div>
      <Card title="Recommendations">
        {!recs.data?.length ? <Empty>No recommendations. They require sufficient resolved trades and shadow outcomes.</Empty> : (
          <div className="space-y-2">{recs.data.map((r) => (
            <div key={r.id} className="rounded-lg border border-line bg-surface-0 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2"><span className="font-semibold">{r.title}</span><Badge>{r.target}</Badge><Badge tone={r.status === "approved" ? "good" : "warn"}>{r.status}</Badge>
                <span className="ms-auto text-xs text-ink-3">{fmtTime(r.created_at, tz, lang)}</span></div>
              <p className="mt-1 text-xs text-ink-2">{r.description}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">{GATES.map((g) => (
                <span key={g} className="inline-flex items-center gap-1">
                  <Badge tone={r.validation[g] === "passed" ? "good" : r.validation[g] === "failed" ? "bad" : "muted"}>{g}: {r.validation[g] ?? "pending"}</Badge>
                  {can("trader") && g !== "human_approval" && r.validation[g] !== "passed" && r.status !== "approved" && <button className="text-[10px] text-accent" onClick={() => act(`/learning/recommendations/${r.id}/gate`, { gate: g, result: "passed", evidence: {} })}>mark passed</button>}
                </span>))}</div>
              {can("admin") && r.status === "awaiting_approval" && <div className="mt-2"><Button size="sm" variant="primary" onClick={() => act(`/learning/recommendations/${r.id}/approve`)}>Approve (human)</Button></div>}
            </div>))}</div>
        )}
      </Card>
    </div>
  );
}
