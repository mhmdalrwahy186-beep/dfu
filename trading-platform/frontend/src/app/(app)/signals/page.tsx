"use client";
import { Check, Clock, X } from "lucide-react";
import { useEffect, useState } from "react";
import { ExecutionControl } from "@/components/execution-control";
import { ProposalDetail } from "@/components/proposal-detail";
import { Badge, Button, Card, DataModeBadge, Empty, ErrorNote, Modal, PageHeader, Table, Td } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEventRefresh } from "@/lib/events";
import { ago, fmtNum, fmtPrice, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

function Countdown({ until }: { until: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i); }, []);
  const s = Math.max(0, Math.floor((new Date(until).getTime() - now) / 1000));
  return <span className={`num ${s < 60 ? "text-[#ff7a7b]" : "text-ink"}`}>{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</span>;
}

export default function Signals() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const pend = useApi<any>("/signals/pending", 10000);
  const hist = useApi<any[]>("/signals/history?limit=100", 30000);
  const mt5 = useApi<any>("/mt5/status", 15000);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  useEventRefresh(["signal.", "consensus", "position", "order", "execution"], () => { pend.reload(); hist.reload(); mt5.reload(); });

  const act = async (id: string, action: "execute" | "dismiss") => {
    setBusy(id); setMsg(null);
    try {
      const r = await api<any>(`/signals/${id}/${action}`, { method: "POST" });
      if (action === "dismiss") setMsg({ ok: true, text: t("dismiss") + " ✓" });
      else if (r.queued) setMsg({ ok: true, text: `${t("sentToMt5")}: ${r.side?.toUpperCase()} ${r.lots} ${t("lots").toLowerCase()} ${r.symbol}` });
      else if (r.executed) setMsg({ ok: true, text: "Executed in the internal paper account" });
      else setMsg({ ok: false, text: (r.reasons ?? []).join("; ") || "Not executed" });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(null); pend.reload(); hist.reload(); }
  };
  const st = mt5.data;

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_signals")} subtitle={t("signalsSubtitle")} />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title={t("executionMode")} className="xl:col-span-2"><ExecutionControl /></Card>
        <Card title={t("bridge")} actions={st && <Badge tone={st.online ? "good" : "bad"}>{st.online ? t("online") : "OFFLINE"}</Badge>}>
          {!st ? null : !st.account ? <p className="text-xs text-ink-3">{st.provider_is_mt5 ? t("waitingBridge") : "MT5 not enabled (MARKET_DATA_PROVIDER is not mt5)."}</p> : (
            <dl className="grid grid-cols-2 gap-y-1 text-xs">
              <dt className="text-ink-3">{t("account")}</dt><dd className="text-end"><Badge tone={st.account.mode === "DEMO" ? "good" : "bad"}>{st.account.mode}</Badge> <span className="num">{st.account.login}</span></dd>
              <dt className="text-ink-3">{t("server")}</dt><dd className="text-end">{st.account.server}</dd>
              <dt className="text-ink-3">{t("equity")}</dt><dd className="num text-end">{fmtNum(st.account.equity, 2, lang)} {st.account.currency}</dd>
              <dt className="text-ink-3">AutoTrading</dt><dd className="text-end">{st.terminal?.trade_allowed ? <Badge tone="good">on</Badge> : <Badge tone="bad">off</Badge>}</dd>
              <dt className="text-ink-3">{t("lastUpdated")}</dt><dd className="num text-end">{st.last_seen ? `${ago(st.last_seen)} ago` : "—"}</dd>
            </dl>
          )}
          {st?.account && st.account.mode !== "DEMO" && <p className="mt-2 text-xs text-[#ff9c9d]">{t("demoOnlyRefused")}</p>}
        </Card>
      </div>

      <Card title={t("pendingSignals")} subtitle={pend.data?.mode === "auto" ? t("autoDesc") : t("manualDesc")}>
        <ErrorNote error={pend.error} />
        {msg && <div className={`mb-3 rounded-lg px-3 py-2 text-xs ${msg.ok ? "bg-[var(--good-soft)] text-good" : "bg-[var(--critical-soft)] text-[#ff9c9d]"}`}>{msg.text}</div>}
        {!pend.data?.signals?.length ? <Empty>{t("noPending")}</Empty> : (
          <div className="grid gap-3 lg:grid-cols-2">
            {pend.data.signals.map((s: any) => (
              <div key={s.proposal_id} className="rounded-xl border border-[color:var(--accent)]/40 bg-surface-0 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-lg font-bold">{s.symbol}</span>
                  <Badge tone={s.direction === "long" ? "good" : "bad"}>{s.direction === "long" ? "BUY" : "SELL"}</Badge>
                  <Badge>{s.strategy}</Badge><DataModeBadge mode={s.data_mode} />
                  <span className="ms-auto flex items-center gap-1 text-xs text-ink-3"><Clock size={12} /> {t("expiresIn")} <Countdown until={s.expires_at} /></span>
                </div>
                <dl className="mt-3 grid grid-cols-3 gap-2 text-xs">
                  <div><dt className="text-ink-3">{t("entry")}</dt><dd className="num text-sm">{fmtPrice(s.entry, lang)}</dd></div>
                  <div><dt className="text-ink-3">{t("stop")}</dt><dd className="num text-sm text-[#ff7a7b]">{fmtPrice(s.stop_loss, lang)}</dd></div>
                  <div><dt className="text-ink-3">{t("target")}</dt><dd className="num text-sm text-good">{fmtPrice(s.take_profit, lang)}</dd></div>
                  <div><dt className="text-ink-3">{s.lots !== null ? t("lots") : t("size")}</dt><dd className="num">{s.lots !== null ? s.lots : fmtNum(s.quantity, 6)}</dd></div>
                  <div><dt className="text-ink-3">{t("maxRisk")}</dt><dd className="num">{fmtNum(s.max_risk, 2)}</dd></div>
                  <div><dt className="text-ink-3">R:R</dt><dd className="num">{fmtNum(s.reward_risk, 2)}</dd></div>
                </dl>
                <div className="mt-4 flex flex-wrap gap-2">
                  {can("trader") && <>
                    <Button variant="primary" disabled={busy === s.proposal_id || s.seconds_left <= 0} onClick={() => act(s.proposal_id, "execute")}><Check size={14} /> {t("execute")}</Button>
                    <Button disabled={busy === s.proposal_id} onClick={() => act(s.proposal_id, "dismiss")}><X size={14} /> {t("dismiss")}</Button>
                  </>}
                  <Button variant="ghost" onClick={() => setSel(s.proposal_id)}>{t("evidence")}</Button>
                </div>
                <p className="mt-2 text-[11px] text-ink-3">{t("recheckNote")}</p>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title={t("signalHistory")} subtitle={t("historySubtitle")}>
        {!hist.data?.length ? <Empty /> : (
          <Table head={[t("time"), t("symbol"), t("direction"), t("strategy"), "Score", t("entry"), t("stop"), t("target"), t("outcome")]}>
            {hist.data.map((h) => (
              <tr key={h.id} className={h.proposal_id ? "cursor-pointer hover:bg-surface-2" : ""} onClick={() => h.proposal_id && setSel(h.proposal_id)}>
                <Td className="text-xs">{fmtTime(h.created_at, tz, lang)}</Td><Td>{h.symbol}</Td>
                <Td><Badge tone={h.direction === "long" ? "good" : "bad"}>{h.direction === "long" ? "BUY" : "SELL"}</Badge></Td><Td>{h.strategy}</Td>
                <Td mono>{fmtNum(h.score, 0)}</Td><Td mono>{fmtPrice(h.entry, lang)}</Td><Td mono>{fmtPrice(h.stop_loss, lang)}</Td><Td mono>{fmtPrice(h.take_profit, lang)}</Td>
                <Td><Badge tone={["executed", "executing"].includes(h.outcome) ? "good" : h.outcome === "awaiting_manual" ? "info" : "muted"}>{h.outcome}</Badge></Td>
              </tr>))}
          </Table>
        )}
      </Card>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Trade decision report" wide>{sel && <ProposalDetail id={sel} />}</Modal>
    </div>
  );
}
