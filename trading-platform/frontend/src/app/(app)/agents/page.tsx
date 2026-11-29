"use client";
import { motion } from "motion/react";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, Modal, PageHeader, Select, Skeleton, StatusPill, Tabs } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEventRefresh } from "@/lib/events";
import { ago, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export default function Agents() {
  const { t } = useI18n();
  const { data, error, reload } = useApi<any[]>("/agents", 15000);
  const [filter, setFilter] = useState("all");
  const [sel, setSel] = useState<any | null>(null);
  useEventRefresh(["agent."], reload);
  const list = (data ?? []).filter((a) => filter === "all" || (filter === "voting" ? a.voting : !a.voting));

  return (
    <div>
      <PageHeader title={t("nav_agents")} subtitle="20 specialized agents. Voting agents evaluate the same frozen snapshot independently; agents 13, 15 and 16 hold veto power."
        actions={<Tabs value={filter} onChange={setFilter} tabs={[{ value: "all", label: "All 20" }, { value: "voting", label: "Voting" }, { value: "ops", label: "Operational" }]} />} />
      <ErrorNote error={error} />
      {!data ? <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-48" />)}</div> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {list.map((a, i) => (
            <motion.button key={a.agent_id} onClick={() => setSel(a)} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.015 }}
              className={`glass rounded-xl p-4 text-start transition-colors hover:border-line-strong ${a.status === "analyzing" ? "border-[color:var(--accent)]" : ""}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="num text-[11px] text-ink-3">AGENT {a.agent_id}{["13", "15", "16"].includes(a.agent_id) && <span className="ms-1 text-bad">· VETO</span>}</div>
                  <div className="truncate font-semibold">{a.name}</div>
                </div>
                <StatusPill status={a.status} />
              </div>
              <p className="mt-1.5 line-clamp-2 text-xs text-ink-3">{a.specialization}</p>
              <div className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
                <span className="text-ink-3">{t("latestDecision")}</span><span className="text-end">{a.latest_decision ?? "—"}</span>
                <span className="text-ink-3">{t("confidence")}</span><span className="num text-end">{a.latest_confidence !== null && a.latest_confidence !== undefined ? `${(a.latest_confidence * 100).toFixed(0)}%` : "—"}</span>
                <span className="text-ink-3">{t("latency")}</span><span className="num text-end">{a.avg_latency_ms !== null ? `${a.avg_latency_ms}ms` : "—"}</span>
                <span className="text-ink-3">Policy</span><span className="text-end">{a.policy}</span>
              </div>
              {a.voting && <Tally stats={a.stats} />}
              {a.current_task && <div className="mt-2 truncate text-[11px] text-ink-3">↳ {a.current_task}</div>}
              {a.integration && !a.integration_configured && <div className="mt-2"><Badge tone="warn">{a.integration}: {t("notConfigured")}</Badge></div>}
              {a.recent_errors?.length > 0 && <div className="mt-2 line-clamp-2 text-[11px] text-[#ff9c9d]">{a.recent_errors[0]}</div>}
            </motion.button>
          ))}
        </div>
      )}
      <Modal open={!!sel} onClose={() => setSel(null)} title={sel ? `${sel.agent_id} · ${sel.name}` : ""} wide>{sel && <AgentDetail a={sel} onSaved={reload} />}</Modal>
    </div>
  );
}

function Tally({ stats }: { stats: Record<string, number> }) {
  const a = stats.APPROVE ?? 0, r = stats.REJECT ?? 0, o = (stats.ABSTAIN ?? 0) + (stats.ERROR ?? 0);
  const n = a + r + o;
  return (
    <div className="mt-3">
      <div className="mb-1 flex justify-between text-[10px] text-ink-3"><span>✓ {a}</span><span>✕ {r}</span><span>! {o}</span></div>
      <div className="flex h-1.5 gap-[2px] overflow-hidden rounded bg-surface-0">
        {n > 0 && <><div style={{ width: `${(a / n) * 100}%` }} className="bg-good" /><div style={{ width: `${(r / n) * 100}%` }} className="bg-bad" /><div style={{ width: `${(o / n) * 100}%` }} className="bg-warn" /></>}
      </div>
    </div>
  );
}

function AgentDetail({ a, onSaved }: { a: any; onSaved: () => void }) {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const dec = useApi<any[]>(`/agents/${a.agent_id}/decisions?limit=25`);
  const [params, setParams] = useState(JSON.stringify(a.params ?? {}, null, 2));
  const [enabled, setEnabled] = useState<string>(a.enabled ? "1" : "0");
  const [llm, setLlm] = useState<string>(a.llm_provider ?? "none");
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    setErr(null);
    try {
      await api(`/agents/${a.agent_id}`, { method: "PATCH", body: { enabled: enabled === "1", params: JSON.parse(params), llm_provider: llm } });
      onSaved();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="space-y-4 text-sm">
      <p className="text-ink-2">{a.specialization}</p>
      <div className="flex flex-wrap gap-2 text-xs">
        <Badge>{a.voting ? "voting" : "operational"}</Badge><Badge>stage {a.stage}</Badge><Badge>direction: {a.directional}</Badge>
        {a.data_sources.map((d: string) => <Badge key={d} tone="info">{d}</Badge>)}
      </div>
      {a.effectiveness && (
        <div className="rounded-lg bg-surface-0 p-3 text-xs text-ink-2">Shadow effectiveness (hypothetical): {a.effectiveness.rejections_resolved} resolved rejections, {a.effectiveness.losses_avoided} losses avoided, {a.effectiveness.wins_missed} wins missed.</div>
      )}
      {can("admin") && a.voting && (
        <Card title="Configuration">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Enabled" hint="A disabled required agent blocks every trade — it is never silently skipped.">
              <Select value={enabled} onChange={(e) => setEnabled(e.target.value)} className="w-full" options={[{ value: "1", label: "Enabled" }, { value: "0", label: "Disabled" }]} />
            </Field>
            <Field label="LLM enrichment (optional)" hint="LLMs may only add objections; they never approve or override.">
              <Select value={llm} onChange={(e) => setLlm(e.target.value)} className="w-full" options={["none", "anthropic", "openai", "gemini", "local"].map((x) => ({ value: x, label: x }))} />
            </Field>
          </div>
          <Field label="Parameters (JSON)"><textarea value={params} onChange={(e) => setParams(e.target.value)} rows={6} className="num mt-1 w-full rounded-lg border border-line bg-surface-0 p-2 text-xs" /></Field>
          <ErrorNote error={err} />
          <div className="mt-2 flex justify-end"><Button variant="primary" onClick={save}>{t("save")}</Button></div>
        </Card>
      )}
      <Card title="Recent decisions">
        {!dec.data?.length ? <Empty /> : (
          <ul className="space-y-1.5">{dec.data.map((d) => (
            <li key={d.id} className="rounded-lg bg-surface-0 px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-2"><StatusPill status={d.decision} /><span>{d.symbol}</span>{d.direction && <Badge tone="info">{d.direction}</Badge>}
                <span className="num text-ink-3">{(d.confidence * 100).toFixed(0)}%</span><span className="ms-auto text-ink-3">{fmtTime(d.created_at, tz, lang)} ({ago(d.created_at)})</span></div>
              {(d.rejection_reasons.length ? d.rejection_reasons : d.evidence).slice(0, 2).map((e: string, i: number) => <div key={i} className="mt-1 break-words text-ink-3">• {e}</div>)}
            </li>))}</ul>
        )}
      </Card>
    </div>
  );
}
