import { useState } from "react";
import { Async, Badge, Button, Card, ErrorBox, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

export default function Models() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const st = useApi<any>("/api/ml/models");
  const drift = useApi<any>("/api/ml/drift");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { setBusy(true); setErr(null); try { await fn(); st.reload(); } catch (e) { setErr(String(e instanceof Error ? e.message : e)); } finally { setBusy(false); } };
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.models")} subtitle="Meta-model that filters rule-based setups. Purged walk-forward validation, probability calibration and promotion gates. Retrained models are never deployed automatically."
        actions={isAdmin && <><Button disabled={busy} onClick={() => act(() => api("/api/ml/train", { method: "POST" }))}>Train challenger</Button><Button disabled={busy} onClick={() => act(() => api("/api/ml/rollback", { method: "POST" }))}>Rollback</Button></>} />
      {err && <ErrorBox error={err} />}
      <Async state={st}>{(d) => (
        <>
          <Card><KV rows={[["Model in use", d.use_model ? "yes" : "no — rule-based baseline"], ["Champion", d.champion ?? "none"], ["Policy", d.baseline]]} /></Card>
          {d.items.map((m: any) => {
            const best = m.validation?.[m.algorithm]?.summary ?? {};
            return (
              <Card key={m.version} title={`${m.version} · ${m.algorithm}`} actions={<>
                <Badge tone={m.status === "champion" ? "gold" : m.status === "challenger" ? "blue" : "gray"}>{m.status}</Badge>
                <Badge tone={m.gates_passed ? "green" : "red"}>{m.gates_passed ? "gates passed" : "gates failed"}</Badge>
                {isAdmin && m.status !== "champion" && <Button small disabled={busy} onClick={() => act(() => api(`/api/ml/models/${m.version}/promote`, { method: "POST", body: m.gates_passed ? {} : { force: true, confirm: prompt('Model failed validation. Type FORCE to promote anyway') ?? "" } }))}>Promote</Button>}
              </>}>
                <div className="grid gap-4 lg:grid-cols-3">
                  <KV rows={[[t("created"), fmtTime(m.created_at, lang)], ["Rows", m.n_rows], ["Positive rate", m.positive_rate], ["Data", `${m.data_start?.slice(0, 10)} → ${m.data_end?.slice(0, 10)}`],
                    ["OOS AUC", best.auc ?? "–"], ["OOS Brier (base rate)", `${best.brier ?? "–"} (${best.brier_base_rate ?? "–"})`], ["Calibration error", best.ece ?? "–"],
                    ["OOS expectancy model / rules", `${best.model_expectancy_r ?? "–"} / ${m.baseline?.summary?.rule_expectancy_r ?? "–"}`]]} />
                  <div>
                    <div className="muted mb-1 text-xs">Model comparison (mean of folds)</div>
                    <table className="data"><thead><tr><th>Model</th><th>LogLoss</th><th>AUC</th><th>Exp.</th></tr></thead>
                      <tbody>{Object.entries(m.validation ?? {}).map(([k, v]: any) => <tr key={k}><td className="text-xs">{k}</td><td className="num">{v.summary.log_loss ?? "–"}</td><td className="num">{v.summary.auc ?? "–"}</td><td className="num">{v.summary.model_expectancy_r ?? "–"}</td></tr>)}</tbody></table>
                  </div>
                  <div>
                    <div className="muted mb-1 text-xs">Feature importance</div>
                    {(m.feature_importance ?? []).slice(0, 10).map((f: any) => (
                      <div key={f.feature} className="flex items-center gap-2 text-xs"><span className="w-36 truncate">{f.feature}</span><div className="surface-2 h-2 flex-1 rounded"><div className="h-2 rounded bg-[color:var(--color-gold-500)]" style={{ width: `${f.importance * 100 / ((m.feature_importance[0]?.importance) || 1)}%` }} /></div></div>
                    ))}
                  </div>
                </div>
                {m.gate_failures?.length > 0 && <ul className="mt-3 list-disc ps-5 text-xs text-red-400">{m.gate_failures.map((g: string) => <li key={g}>{g}</li>)}</ul>}
              </Card>
            );
          })}
          {!d.items.length && <Card><p className="muted text-sm">No models trained yet. Run backtests first (they produce labelled candidates), then train a challenger.</p></Card>}
        </>
      )}</Async>
      <Card title="Drift monitoring (PSI of recent live features vs training data)">
        <Async state={drift}>{(d) => <KV rows={[["Status", d.status], ["Samples", d.n], ...Object.entries(d.psi ?? {}).map(([k, v]) => [k, String(v)] as [string, string])]} />}</Async>
      </Card>
    </div>
  );
}
