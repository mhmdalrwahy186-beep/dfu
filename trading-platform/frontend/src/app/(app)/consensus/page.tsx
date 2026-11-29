"use client";
import { ArrowRight, Play } from "lucide-react";
import { motion } from "motion/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { VoteBar } from "@/components/charts";
import { ProposalDetail } from "@/components/proposal-detail";
import { Badge, Button, Card, Empty, ErrorNote, Modal, PageHeader, Select, StatusPill } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEvents } from "@/lib/events";
import { fmtTime } from "@/lib/format";
import { type Key, useI18n } from "@/lib/i18n";

const STAGES: { key: Key; agents: string[] }[] = [
  { key: "pipeline_scanner", agents: ["01"] },
  { key: "pipeline_analysis", agents: ["02", "03", "04", "05", "07", "08", "09", "10", "11", "12", "14"] },
  { key: "pipeline_fact", agents: ["06"] },
  { key: "pipeline_risk", agents: ["13", "15"] },
  { key: "pipeline_critical", agents: ["16"] },
  { key: "pipeline_consensus", agents: ["17"] },
  { key: "pipeline_exec", agents: ["18"] },
];
const NAMES: Record<string, string> = { "01": "Scanner", "02": "Technical", "03": "Fundamental", "04": "X/Twitter", "05": "News", "06": "Fact-check", "07": "Sentiment",
  "08": "On-chain", "09": "Liquidity", "10": "Regime", "11": "Calendar", "12": "Impact", "13": "Manipulation", "14": "Quant", "15": "Risk", "16": "Critic", "17": "Master", "18": "Execution" };

type Vote = { decision: string; direction?: string | null; confidence?: number };
type Live = { id: string; symbol: string; direction: string; strategy: string; required: string[]; excluded: Record<string, string>; votes: Record<string, Vote>; final?: any; executed?: any };

export default function Consensus() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const { subscribe } = useEvents();
  const props = useApi<any[]>("/proposals?limit=40", 30000);
  const [live, setLive] = useState<Live | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanErr, setScanErr] = useState<string | null>(null);
  const [scanRes, setScanRes] = useState<any>(null);

  const loadReplay = useCallback(async (id: string) => {
    const p = await api<any>(`/proposals/${id}`);
    const votes: Record<string, Vote> = {};
    p.decisions.forEach((d: any) => (votes[d.agent_id] = { decision: d.decision, direction: d.direction, confidence: d.confidence }));
    setLive({ id: p.id, symbol: p.symbol, direction: p.direction, strategy: p.strategy, required: p.required_agents, excluded: p.excluded_agents, votes,
      final: p.consensus ? { decision: p.consensus.final_decision, approved: p.consensus.approved_count, rejected: p.consensus.rejected_count, other: p.consensus.other_count, required: p.consensus.required_count } : undefined,
      executed: p.status === "executed" });
  }, []);

  useEffect(() => { if (!live && props.data?.[0]) loadReplay(props.data[0].id); }, [props.data, live, loadReplay]);

  useEffect(() => subscribe((e) => {
    if (e.topic === "proposal.created") setLive({ id: e.data.id, symbol: e.data.symbol, direction: e.data.direction, strategy: e.data.strategy, required: e.data.required, excluded: e.data.excluded, votes: {} });
    if (e.topic === "agent.status" && e.data.status === "analyzing") setLive((l) => l && !l.votes[e.data.agent_id] ? { ...l, votes: { ...l.votes, [e.data.agent_id]: { decision: "ANALYZING" } } } : l);
    if (e.topic === "agent.decision") setLive((l) => (l && l.id === e.data.proposal_id ? { ...l, votes: { ...l.votes, [e.data.agent_id]: e.data } } : l));
    if (e.topic === "consensus.result") { setLive((l) => (l && l.id === e.data.proposal_id ? { ...l, final: e.data } : l)); props.reload(); }
    if (e.topic === "position.opened") setLive((l) => (l ? { ...l, executed: true } : l));
  }), [subscribe, props]);

  const scan = async () => {
    setScanning(true); setScanErr(null);
    try { setScanRes(await api("/proposals/scan", { method: "POST", body: {} })); } catch (e) { setScanErr((e as Error).message); } finally { setScanning(false); props.reload(); }
  };

  const tally = useMemo(() => {
    if (!live) return null;
    const vs = live.required.map((a) => live.votes[a]?.decision);
    return { required: live.required.length, approved: vs.filter((d) => d === "APPROVE").length, rejected: vs.filter((d) => d === "REJECT").length,
      other: vs.filter((d) => d && !["APPROVE", "REJECT", "ANALYZING"].includes(d)).length };
  }, [live]);

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_consensus")} subtitle="Strict unanimity: every required agent must approve the exact same proposal version. No majority voting, no overrides."
        actions={can("trader") && <Button variant="primary" onClick={scan} disabled={scanning}><Play size={14} /> {scanning ? t("analyzing") : t("scanNow")}</Button>} />
      <ErrorNote error={scanErr || props.error} />
      {scanRes && <ScanSummary res={scanRes} />}
      <Card title={live ? `${live.symbol} · ${live.direction.toUpperCase()} · ${live.strategy}` : "Live pipeline"} subtitle={live ? `proposal ${live.id.slice(0, 10)}` : "Waiting for the next candidate"}
        actions={props.data && <Select value={live?.id ?? ""} onChange={(e) => loadReplay(e.target.value)} options={props.data.map((p) => ({ value: p.id, label: `${p.symbol} ${p.direction} · ${fmtTime(p.created_at, tz, lang)}` }))} className="max-w-64" />}>
        {!live ? <Empty>{t("bestDecision")}</Empty> : (
          <>
            <div className="flex gap-2 overflow-x-auto pb-2">
              {STAGES.map((s, i) => (
                <div key={s.key} className="flex shrink-0 items-stretch gap-2">
                  <div className="min-w-[132px] rounded-xl border border-line bg-surface-0 p-2.5">
                    <div className="mb-2 text-[10px] font-semibold tracking-wider text-ink-3 uppercase">{t(s.key)}</div>
                    <div className="flex flex-col gap-1.5">
                      {s.agents.map((a) => <Node key={a} id={a} live={live} />)}
                    </div>
                  </div>
                  {i < STAGES.length - 1 && <ArrowRight size={16} className="mt-10 shrink-0 text-ink-3 rtl:rotate-180" />}
                </div>
              ))}
            </div>
            {tally && (
              <div className="mt-4 grid gap-4 sm:grid-cols-[1fr_auto] sm:items-center">
                <div>
                  <div className="mb-1.5 flex flex-wrap gap-4 text-xs">
                    <span>{t("required")}: <b className="num">{tally.required}</b></span>
                    <span className="text-good">✓ {t("approvedCount")}: <b className="num">{tally.approved}</b></span>
                    <span className="text-[#ff7a7b]">✕ {t("rejectedCount")}: <b className="num">{tally.rejected}</b></span>
                    <span className="text-warn">! {t("other")}: <b className="num">{tally.other}</b></span>
                  </div>
                  <VoteBar {...tally} />
                </div>
                <motion.div key={live.final?.decision ?? "pending"} initial={{ scale: 0.9, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}
                  className={`rounded-xl border px-5 py-3 text-center ${live.final?.decision === "TRADE" ? "border-[color:var(--good)] bg-[var(--good-soft)]" : live.final ? "border-[color:var(--critical)] bg-[var(--critical-soft)]" : "border-line"}`}>
                  <div className="text-[10px] tracking-wider text-ink-3 uppercase">{t("finalDecision")}</div>
                  <div className="text-lg font-bold">{live.final ? (live.final.decision === "TRADE" ? t("trade") : t("noTrade")) : "…"}</div>
                  {live.final?.decision === "TRADE" && <div className="text-[11px] text-ink-2">{live.executed ? "paper order executed" : "awaiting execution checks"}</div>}
                </motion.div>
              </div>
            )}
            {Object.keys(live.excluded ?? {}).length > 0 && <p className="mt-3 text-[11px] text-ink-3">Excluded before analysis by policy: {Object.entries(live.excluded).sort(([a], [b]) => a.localeCompare(b)).map(([a, r]) => `${a} (${r})`).join("; ")}</p>}
            <div className="mt-3"><Button size="sm" onClick={() => setSel(live.id)}>Inspect evidence & reasons</Button></div>
          </>
        )}
      </Card>
      <Card title={t("recentDecisions")}>
        {!props.data?.length ? <Empty>{t("bestDecision")}</Empty> : (
          <div className="space-y-1.5">{props.data.map((p) => (
            <button key={p.id} onClick={() => setSel(p.id)} className="flex w-full flex-wrap items-center gap-3 rounded-lg px-3 py-2 text-start hover:bg-surface-2">
              <StatusPill status={p.consensus?.final_decision ?? p.status} /><span className="font-medium">{p.symbol}</span><Badge tone="info">{p.direction}</Badge>
              <span className="text-xs text-ink-3">{p.strategy}</span><Badge>{p.status}</Badge>
              <span className="num text-xs">{p.consensus?.approved_count ?? 0}/{p.required_agents.length}</span>
              <span className="min-w-0 flex-1 truncate text-xs text-ink-3">{p.consensus?.reasons?.[0]}</span>
              <span className="text-xs text-ink-3">{fmtTime(p.created_at, tz, lang)}</span>
            </button>))}</div>
        )}
      </Card>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Trade decision report" wide>{sel && <ProposalDetail id={sel} />}</Modal>
    </div>
  );
}

function Node({ id, live }: { id: string; live: Live }) {
  const v = live.votes[id];
  const excluded = id in (live.excluded ?? {});
  let status = excluded ? "not_applicable" : v?.decision?.toLowerCase() ?? "waiting";
  if (id === "17" && live.final) status = live.final.decision === "TRADE" ? "approved" : "rejected";
  if (id === "18") status = live.executed ? "approved" : live.final?.decision === "TRADE" ? "analyzing" : "waiting";
  const color = { approve: "var(--good)", approved: "var(--good)", reject: "var(--critical)", rejected: "var(--critical)", error: "var(--critical)", abstain: "var(--warning)",
    analyzing: "var(--accent)", not_applicable: "var(--surface-3)" }[status] ?? "var(--border-strong)";
  const glyph = { approve: "✓", approved: "✓", reject: "✕", rejected: "✕", error: "!", abstain: "–", analyzing: "…", not_applicable: "n/a" }[status] ?? "·";
  return (
    <motion.div layout className="flex items-center gap-2 rounded-md bg-surface-1 px-2 py-1" title={`${id} ${NAMES[id]}: ${status}`}>
      <span className={`flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-bold text-white ${status === "analyzing" ? "pulse" : ""}`} style={{ background: color }}>{glyph}</span>
      <span className="num text-[10px] text-ink-3">{id}</span>
      <span className={`text-[11px] ${excluded ? "text-ink-3 line-through" : "text-ink-2"}`}>{NAMES[id]}</span>
    </motion.div>
  );
}

function ScanSummary({ res }: { res: any }) {
  if (res.skipped) return <Card><p className="text-sm text-ink-2">Scan skipped: {res.skipped}</p></Card>;
  return (
    <Card title="Scan result">
      <div className="grid gap-2 text-xs sm:grid-cols-2 xl:grid-cols-3">
        {Object.entries(res.results ?? {}).map(([sym, r]: any) => (
          <div key={sym} className="rounded-lg bg-surface-0 px-3 py-2">
            <div className="flex items-center gap-2 font-medium">{sym}{r.decision && <StatusPill status={r.decision === "TRADE" ? "trade" : "no_trade"} />}</div>
            <div className="mt-1 break-words text-ink-3">
              {r.error ? `error: ${r.error}` : r.blocked ? `blocked: ${r.blocked.join("; ")}` : r.pre_vote_risk_block ? `risk pre-check: ${r.pre_vote_risk_block.join("; ")}` :
                r.skipped ? r.skipped : r.candidates === 0 ? "no candidate signal (no AI agents activated)" : `${r.candidate} → ${r.decision}`}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
