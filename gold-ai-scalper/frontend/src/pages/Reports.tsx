import { useState } from "react";
import { Async, Badge, Button, Card, KV, PageHeader } from "../components/ui";
import { api, download } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtPct, fmtR, fmtTime } from "../lib/format";

export default function Reports() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const [kind, setKind] = useState("");
  const st = useApi<any>(`/api/reports${kind ? `?kind=${kind}` : ""}`);
  const gen = async (k: string, send: boolean) => { await api("/api/reports/generate", { method: "POST", body: { kind: k, send_telegram: send } }); st.reload(); };
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.reports")} subtitle="Daily, weekly and monthly reports of engine signals (Oman time periods). Export as PDF or CSV."
        actions={<>
          <select className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">{t("all")}</option><option value="daily">daily</option><option value="weekly">weekly</option><option value="monthly">monthly</option></select>
          {isAdmin && ["daily", "weekly", "monthly"].map((k) => <Button key={k} onClick={() => gen(k, false)}>Generate {k}</Button>)}
        </>} />
      <Async state={st}>{(d) => (
        <div className="grid gap-4 lg:grid-cols-2">
          {d.items.map((r: any) => (
            <Card key={r.id} title={`${r.kind} · ${r.period_label}`} actions={<>
              <Button small onClick={() => download(`/api/reports/${r.id}.pdf`, `${r.id}.pdf`)}>PDF</Button>
              <Button small onClick={() => download(`/api/reports/${r.id}.csv`, `${r.id}.csv`)}>CSV</Button>
            </>}>
              <KV rows={[
                ["Signals", `${r.counts.total} (W ${r.counts.wins} / L ${r.counts.losses} / exp ${r.counts.expired} / canc ${r.counts.cancelled})`],
                ["Win rate", fmtPct(r.metrics.win_rate)], ["Profit factor", r.metrics.profit_factor ?? "–"], ["Expectancy", fmtR(r.metrics.expectancy_r)],
                ["Max drawdown", r.metrics.max_drawdown_pct != null ? `${r.metrics.max_drawdown_pct}%` : "–"], ["Avg net R:R (TP2)", r.avg_rr_net_tp2 ?? "–"],
                ["Best / worst strategy", `${r.best_strategy ?? "–"} / ${r.worst_strategy ?? "–"}`], ["Best session", r.best_session ?? "–"],
                ["AI model", typeof r.ai_model === "string" ? r.ai_model : `predicted ${r.ai_model.mean_predicted} vs realised ${r.ai_model.realized_win_rate} (n=${r.ai_model.n})`],
                ["Data availability", r.data_availability], ["System errors", r.system_errors], [t("created"), fmtTime(r.created_at, lang)],
              ]} />
              {isAdmin && <div className="mt-3"><Button small onClick={() => gen(r.kind, true)}>Re-generate & send to Telegram</Button></div>}
              <div className="mt-2"><Badge tone="amber">{r.source}</Badge></div>
            </Card>
          ))}
          {!d.items.length && <Card><p className="muted text-sm">No reports yet. They are generated automatically at the configured hour (Oman time).</p></Card>}
        </div>
      )}</Async>
    </div>
  );
}
