import { Async, Badge, Button, Card, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtNum, fmtTime } from "../lib/format";

const trendTone = (t?: string) => (t === "bullish" ? "green" : t === "bearish" ? "red" : "gray") as any;

export default function Analysis() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const st = useApi<any>("/api/analysis/latest", 30000);
  const cands = useApi<any[]>("/api/analysis/candidates?limit=30", 60000);
  const cross = useApi<any>("/api/crossmarket", 120000);
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.analysis")} subtitle="Multi-timeframe structure, SMC/ICT context and the engine's latest decision. Closed candles only."
        actions={isAdmin && <Button onClick={async () => { await api("/api/analysis/run", { method: "POST" }); st.reload(); }}>{t("run")}</Button>} />
      <Async state={st}>
        {(d) => {
          const a = d.analysis;
          if (!a) return <Card><p className="muted text-sm">No analysis yet — the engine needs validated market data. Reasons: {(d.quality?.reasons ?? []).join("; ")}</p></Card>;
          const ict = a.ict ?? {};
          return (
            <>
              <div className="grid gap-4 lg:grid-cols-3">
                <Card title="Bias">
                  <div className="mb-2 flex items-center gap-2"><Badge tone={trendTone(a.bias)}>{a.bias}</Badge><span className="muted text-xs">{fmtTime(a.as_of, lang)}</span></div>
                  <KV rows={Object.entries(a.bias_detail).filter(([k]) => k !== "vote").map(([k, v]: any) => [k, <span>{v.combined} <span className="muted text-xs">(structure {v.structure}, EMA {v.ema})</span></span>])} />
                </Card>
                <Card title="ICT context">
                  <KV rows={[
                    ["Kill zone", ict.kill_zone ?? "–"],
                    ["Premium/Discount", ict.premium_discount ? `${ict.premium_discount.zone} (${((ict.premium_discount.position ?? 0) * 100).toFixed(0)}%)` : "–"],
                    ["PDH / PDL", ict.levels?.pdh ? `${fmtNum(ict.levels.pdh)} / ${fmtNum(ict.levels.pdl)}` : "–"],
                    ["PWH / PWL", ict.levels?.pwh ? `${fmtNum(ict.levels.pwh)} / ${fmtNum(ict.levels.pwl)}` : "–"],
                    ["Asian range", ict.asian_range ? `${fmtNum(ict.asian_range.low)} – ${fmtNum(ict.asian_range.high)}` : "–"],
                    ["Power of Three", ict.po3 ? `${ict.po3.phase} · ${ict.po3.bias} — ${ict.po3.detail}` : "–"],
                    ["Pivot P / R1 / S1", ict.pivots ? `${fmtNum(ict.pivots.P)} / ${fmtNum(ict.pivots.R1)} / ${fmtNum(ict.pivots.S1)}` : "–"],
                  ]} />
                </Card>
                <Card title="Engine gates">
                  <ul className="space-y-1 text-xs">{(d.decision?.gates ?? []).map((g: any) => <li key={g.name}>{g.passed ? "✅" : "⛔"} {g.name} <span className="muted">{g.detail}</span></li>)}</ul>
                </Card>
              </div>
              <Card title="Timeframes">
                <div className="scroll-x"><table className="data">
                  <thead><tr><th>TF</th><th>Role</th><th>Structure</th><th>EMA trend</th><th>Last events</th><th>ATR</th><th>RSI</th><th>ADX</th><th>MACD hist</th><th>Patterns</th></tr></thead>
                  <tbody>{Object.values(a.timeframes).map((x: any) => (
                    <tr key={x.timeframe}>
                      <td className="font-semibold">{x.timeframe}</td><td className="muted text-xs">{x.role}</td>
                      <td><Badge tone={trendTone(x.structure_trend)}>{x.structure_trend}</Badge></td><td><Badge tone={trendTone(x.ema_trend)}>{x.ema_trend}</Badge></td>
                      <td className="text-xs">{x.events.slice(-2).map((e: any) => `${e.kind} ${e.direction}${e.displacement ? " ⚡" : ""}`).join(", ") || "–"}</td>
                      <td className="num">{fmtNum(x.atr)}</td><td className="num">{fmtNum(x.indicators.rsi, 1)}</td><td className="num">{fmtNum(x.indicators.adx, 1)}</td>
                      <td className="num">{fmtNum(x.indicators.macd_hist, 3)}</td><td className="text-xs">{[...x.patterns, ...x.chart_patterns].map((p: any) => p.name).join(", ") || "–"}</td>
                    </tr>))}</tbody>
                </table></div>
              </Card>
              {a.volume_profile?.poc && <Card title={`Volume profile (${a.volume_profile.kind} volume, last 24h M5)`}>
                <KV rows={[["POC", fmtNum(a.volume_profile.poc)], ["Value area", `${fmtNum(a.volume_profile.val)} – ${fmtNum(a.volume_profile.vah)}`]]} />
                <p className="muted mt-2 text-xs">Built from broker tick activity — spot gold has no consolidated exchange volume.</p>
              </Card>}
            </>
          );
        }}
      </Async>
      <Card title="Recent candidates (scored setups, incl. rejected)">
        <Async state={cands}>{(rows) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>{t("time")}</th><th>{t("decision")}</th><th>{t("strategy")}</th><th>{t("score")}</th><th>Reasons</th></tr></thead>
            <tbody>{rows.map((r, i) => <tr key={i}><td>{fmtTime(r.time, lang)}</td><td>{r.decision}</td><td className="text-xs">{r.strategy ?? "–"}</td><td className="num">{r.score?.toFixed(0) ?? "–"}</td><td className="muted text-xs">{(r.reasons ?? []).join("; ") || r.detail?.rejected || ""}</td></tr>)}</tbody>
          </table></div>)}
        </Async>
      </Card>
      <Card title="Cross-market intelligence">
        <Async state={cross}>{(c) => (
          <>
            <div className="scroll-x"><table className="data"><thead><tr><th>Asset</th><th>TF</th><th>ρ short</th><th>ρ long</th><th>Regime</th><th>Implied for gold</th></tr></thead>
              <tbody>{c.relationships.map((r: any) => <tr key={r.asset + r.timeframe}><td>{r.asset}</td><td>{r.timeframe}</td><td className="num">{r.corr_short ?? "–"}</td><td className="num">{r.corr_long ?? "–"}</td><td>{r.regime}</td><td>{r.implied_gold > 0 ? "↑" : r.implied_gold < 0 ? "↓" : "–"}</td></tr>)}</tbody>
            </table></div>
            {!c.relationships.length && <p className="muted text-sm">No cross-market data (needs FRED_API_KEY and/or broker symbols).</p>}
            {Object.keys(c.errors ?? {}).length > 0 && <p className="muted mt-2 text-xs">Issues: {Object.entries(c.errors).map(([k, v]) => `${k}: ${v}`).join("; ")}</p>}
            <p className="muted mt-2 text-xs">{c.note}</p>
          </>
        )}</Async>
      </Card>
    </div>
  );
}
