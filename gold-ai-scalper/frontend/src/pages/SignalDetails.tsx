import { useState } from "react";
import { useParams } from "react-router";
import GoldChart, { type Bar } from "../components/GoldChart";
import { signalLines } from "../components/overlays";
import { Async, Badge, Button, Card, DataClassBadge, DirectionBadge, KV, PageHeader, ScoreBar, StatusBadge } from "../components/ui";
import { useThemeMode } from "../components/Layout";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi, useLive } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtNum, fmtR, fmtTime } from "../lib/format";

export default function SignalDetails() {
  const { id } = useParams();
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const { light } = useThemeMode();
  const st = useApi<any>(`/api/signals/${id}`);
  const candles = useApi<{ bars: Bar[] }>("/api/market/candles?tf=M1&limit=400");
  const [reason, setReason] = useState("");
  useLive(["signal_update"], (_t, d) => d.id === id && st.reload());

  return (
    <Async state={st}>
      {({ signal: s, updates }) => (
        <div className="space-y-4">
          <PageHeader title={`XAUUSD ${s.direction} · ${s.id}`} subtitle={`${fmtTime(s.created_at, lang)} · ${s.strategy_label ?? s.strategy}`}
            actions={<><DirectionBadge d={s.direction} /><StatusBadge status={s.status} /><DataClassBadge dc={s.data_class} />{s.origin !== "engine" && <Badge tone="blue">{s.origin}</Badge>}</>} />
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="Trade plan">
              <KV rows={[
                [t("entryZone"), <span className="num">{fmtNum(s.entry_zone[0])} – {fmtNum(s.entry_zone[1])}</span>],
                [t("stopLoss"), <span className="num down">{fmtNum(s.stop_loss)}</span>],
                ["TP1 / TP2 / TP3", <span className="num up">{fmtNum(s.tp1)} / {fmtNum(s.tp2)} / {fmtNum(s.tp3)}</span>],
                ["Risk (points)", <span className="num">{fmtNum(s.risk_points)}</span>],
                ["R:R gross", <span className="num">{s.rr.join(" / ")}</span>],
                ["R:R net of costs", <span className="num">{s.rr_net.join(" / ")}</span>],
                [t("expires"), fmtTime(s.expires_at, lang)],
                [t("spread"), <span className="num">{fmtNum(s.spread_at_creation)}</span>],
                ["Costs (pts)", <span className="num">{fmtNum(s.costs?.total_points, 3)}</span>],
                ["Fill", s.fill_price ? <span className="num">{fmtNum(s.fill_price)} @ {fmtTime(s.activated_at, lang)}</span> : "–"],
                [t("result"), s.fill_price ? <span className={`num ${s.realized_r >= 0 ? "up" : "down"}`}>{fmtR(s.realized_r)}</span> : "–"],
              ]} />
            </Card>
            <Card title={`${t("score")} ${s.score.toFixed(0)}/100 · ${s.classification}`}>
              <p className="muted mb-2 text-xs">{t("scoreNote")}</p>
              <div className="space-y-1.5">
                {s.score_breakdown?.components?.map((c: any) => (
                  <div key={c.name} className="text-xs">
                    <div className="flex justify-between"><span>{c.name.replace(/_/g, " ")}{!c.available && " (unavailable)"}</span><span className="num">{c.points.toFixed(1)} / {c.weight}</span></div>
                    <ScoreBar score={c.fraction * 100} />
                    <div className="muted truncate" title={c.detail}>{c.detail}</div>
                  </div>
                ))}
              </div>
              {s.ml_probability != null && <p className="mt-2 text-xs">Calibrated model probability (validated model): <b className="num">{(s.ml_probability * 100).toFixed(1)}%</b></p>}
            </Card>
            <Card title="Context">
              <KV rows={[
                [t("session"), t(`sess.${s.session}`)], ["Kill zone", s.kill_zone ?? "–"], [t("marketDirection"), s.market_direction],
                ["News risk", s.news_risk], ["Provider", s.provider ?? "–"],
                ["Recommended risk", `${s.recommended_risk?.risk_per_trade_pct}% per trade`],
                ["Size example", s.recommended_risk?.sizing_example ? `${s.recommended_risk.sizing_example.lots} lots on ${fmtNum(s.recommended_risk.balance_example, 0)}` : "–"],
              ]} />
            </Card>
          </div>
          <Card title="Chart (M1)">
            {candles.data?.bars?.length ? <GoldChart bars={candles.data.bars} lines={signalLines(s)} height={380} light={light} /> : <div className="muted text-sm">No candles.</div>}
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Technical explanation"><ul className="list-disc space-y-1 ps-5 text-sm">{s.technical_explanation.map((r: string) => <li key={r}>{r}</li>)}</ul>
              {s.plan_notes?.length > 0 && <ul className="muted mt-2 list-disc ps-5 text-xs">{s.plan_notes.map((r: string) => <li key={r}>{r}</li>)}</ul>}
            </Card>
            <Card title="News & invalidation">
              <p className="text-sm">{s.news_explanation}</p>
              <div className="muted mt-3 text-xs">Invalidation conditions</div>
              <ul className="list-disc space-y-1 ps-5 text-sm">{s.invalidation_conditions.map((r: string) => <li key={r}>{r}</li>)}</ul>
            </Card>
          </div>
          <Card title="Timeline">
            <table className="data"><thead><tr><th>{t("time")}</th><th>{t("status")}</th><th>{t("price")}</th><th>Note</th></tr></thead>
              <tbody>{updates.map((u: any, i: number) => <tr key={i}><td>{fmtTime(u.time, lang)}</td><td><StatusBadge status={u.status} /></td><td className="num">{fmtNum(u.price)}</td><td className="text-xs">{u.note}</td></tr>)}</tbody>
            </table>
          </Card>
          {isAdmin && !["tp3_reached", "stop_loss_reached", "expired", "cancelled", "invalidated"].includes(s.status) && (
            <Card title="Admin">
              <div className="flex flex-wrap gap-2">
                <input className="input max-w-sm" placeholder="Cancellation reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                <Button variant="danger" disabled={reason.length < 3} onClick={async () => { await api(`/api/signals/${s.id}/cancel`, { method: "POST", body: { reason } }); st.reload(); }}>Cancel signal</Button>
              </div>
            </Card>
          )}
          <p className="muted text-xs">{s.disclaimer}</p>
        </div>
      )}
    </Async>
  );
}
