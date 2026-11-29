"use client";
import { useApi } from "@/lib/api";
import { fmtNum, fmtPrice, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { VoteBar } from "./charts";
import { Badge, DataModeBadge, ErrorNote, Skeleton, StatusPill } from "./ui";

/** Full trade decision report for one proposal: levels, costs, every agent vote with evidence. */
export function ProposalDetail({ id }: { id: string }) {
  const { t, tz, lang } = useI18n();
  const { data: p, error } = useApi<any>(`/proposals/${id}`);
  if (error) return <ErrorNote error={error} />;
  if (!p) return <Skeleton className="h-64" />;
  const c = p.consensus;
  const rows: [string, React.ReactNode][] = [
    [t("symbol"), p.symbol], [t("direction"), p.direction.toUpperCase()], [t("strategy"), p.strategy],
    ["Current price", fmtPrice(p.current_price, lang)], [t("entry"), fmtPrice(p.entry_price, lang)], [t("stop"), fmtPrice(p.stop_loss, lang)],
    [t("target"), fmtPrice(p.take_profit, lang)], [t("size"), fmtNum(p.quantity, 8, lang)], ["Notional", fmtNum(p.notional, 2, lang)],
    [t("equity"), fmtNum(p.account_equity, 2, lang)], ["Max est. risk", fmtNum(p.max_risk, 4, lang)], ["Est. fees", fmtNum(p.est_fees, 4, lang)],
    ["Est. slippage", fmtNum(p.est_slippage, 4, lang)], ["Reward:risk (after costs)", fmtNum(p.reward_risk, 2, lang)],
    ["Expires", fmtTime(p.expires_at, tz, lang)], ["Version hash", <span key="h" className="num text-[10px]">{p.version_hash?.slice(0, 16)}…</span>],
  ];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={c?.final_decision ?? p.status} /> <Badge>{p.status}</Badge> <DataModeBadge mode={p.data_mode} />
        {c && <span className="num text-xs text-ink-2">{c.approved_count}/{c.required_count} {t("approvedCount").toLowerCase()}</span>}
      </div>
      {c && <VoteBar approved={c.approved_count} rejected={c.rejected_count} other={c.other_count} required={c.required_count} />}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-4">
        {rows.map(([k, v]) => (<div key={k}><dt className="text-ink-3">{k}</dt><dd className="num text-ink">{v}</dd></div>))}
      </dl>
      {Object.keys(p.excluded_agents ?? {}).length > 0 && (
        <div className="rounded-lg border border-line bg-surface-0 p-3 text-xs">
          <div className="mb-1 font-semibold text-ink-2">Excluded before analysis (policy)</div>
          {Object.entries(p.excluded_agents).sort(([a], [b]) => a.localeCompare(b)).map(([a, r]) => <div key={a} className="text-ink-3"><span className="num">{a}</span> — {String(r)}</div>)}
        </div>
      )}
      {c?.reasons?.length > 0 && (
        <div className="rounded-lg border border-[color:var(--critical)]/30 bg-[var(--critical-soft)] p-3 text-xs text-[#ffb0b1]">
          <div className="mb-1 font-semibold">{t("reasons")}</div>
          <ul className="list-disc space-y-0.5 ps-4">{c.reasons.slice(0, 12).map((r: string, i: number) => <li key={i} className="break-words">{r}</li>)}</ul>
        </div>
      )}
      <div className="space-y-2">
        {p.decisions.map((d: any) => (
          <details key={d.agent_id} className="rounded-lg border border-line bg-surface-0 px-3 py-2 text-xs open:bg-surface-1">
            <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2">
              <span className="num w-6 text-ink-3">{d.agent_id}</span><span className="font-medium text-ink">{d.agent_name}</span>
              <StatusPill status={d.decision} />
              {d.direction && <Badge tone="info">{d.direction}</Badge>}
              <span className="num ms-auto text-ink-3">{t("confidence")} {(d.confidence * 100).toFixed(0)}% · {d.latency_ms?.toFixed(0)}ms</span>
            </summary>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <div><div className="mb-1 text-ink-3">{t("evidence")}</div><ul className="list-disc space-y-0.5 ps-4 text-ink-2">{d.evidence.map((e: string, i: number) => <li key={i} className="break-words">{e}</li>)}</ul></div>
              <div className="space-y-2">
                {d.rejection_reasons.length > 0 && <div><div className="mb-1 text-ink-3">{t("reasons")}</div><ul className="list-disc ps-4 text-[#ff9c9d]">{d.rejection_reasons.map((e: string, i: number) => <li key={i} className="break-words">{e}</li>)}</ul></div>}
                {d.risks.length > 0 && <div><div className="mb-1 text-ink-3">{t("risks")}</div><ul className="list-disc ps-4 text-warn">{d.risks.map((e: string, i: number) => <li key={i} className="break-words">{e}</li>)}</ul></div>}
                <div className="text-ink-3">{t("dataSources")}: {d.data_sources.join(", ")}</div>
                {Object.keys(d.data_freshness ?? {}).length > 0 && <div className="num text-[10px] text-ink-3">{JSON.stringify(d.data_freshness)}</div>}
              </div>
            </div>
          </details>
        ))}
      </div>
      {c?.report?.disclaimer && <p className="text-[11px] text-ink-3">{c.report.disclaimer}</p>}
    </div>
  );
}
