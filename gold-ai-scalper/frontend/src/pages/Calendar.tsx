import { useEffect, useState } from "react";
import { Async, Badge, Button, Card, Field, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { countdown, fmtTime } from "../lib/format";

export default function Calendar() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const [ahead, setAhead] = useState(7);
  const [minImpact, setMinImpact] = useState("medium");
  const st = useApi<any>(`/api/calendar?days_back=2&days_ahead=${ahead}`, 60000);
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(id); }, []);
  const [form, setForm] = useState({ name: "", country: "US", scheduled_at: "", impact: "high", source_url: "", forecast: "", previous: "" });
  const order: Record<string, number> = { low: 0, medium: 1, high: 2, holiday: 0 };
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.calendar")} subtitle="Official schedules first (FRED/BLS), calendar feeds for consensus forecasts. Missing values are left empty — never estimated." />
      <Async state={st}>{(d) => (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {d.calendar_ok ? <Badge tone="green">calendar data OK</Badge> : <Badge tone="red">calendar unavailable — signals blocked</Badge>}
            {d.blackout.active && <Badge tone="amber">blackout: {d.blackout.reason}</Badge>}
            <select className="input w-auto" value={ahead} onChange={(e) => setAhead(+e.target.value)}>{[1, 3, 7, 14, 30].map((n) => <option key={n} value={n}>{n}d</option>)}</select>
            <select className="input w-auto" value={minImpact} onChange={(e) => setMinImpact(e.target.value)}><option value="low">all</option><option value="medium">medium+</option><option value="high">high</option></select>
          </div>
          <Card>
            <div className="scroll-x"><table className="data">
              <thead><tr><th>{t("time")} (GST)</th><th>⏱</th><th>{t("country")}</th><th>{t("event")}</th><th>{t("impact")}</th><th>{t("actual")}</th><th>{t("forecast")}</th><th>{t("previous")}</th><th>Surprise</th><th>Gold impact</th><th>Verification</th><th>{t("source")}</th></tr></thead>
              <tbody>{d.events.filter((e: any) => order[e.impact] >= order[minImpact]).map((e: any) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap">{fmtTime(e.scheduled_at, lang)}</td><td className="num text-xs">{countdown(e.scheduled_at)}</td><td>{e.country}</td><td>{e.name}</td>
                  <td><Badge tone={e.impact === "high" ? "red" : e.impact === "medium" ? "amber" : "gray"}>{e.impact}</Badge></td>
                  <td className="num">{e.actual ?? "–"}</td><td className="num">{e.forecast ?? "–"}</td><td className="num">{e.previous ?? "–"}</td>
                  <td className="num">{e.surprise ?? "–"}</td>
                  <td><Badge tone={e.gold_impact === "bullish" ? "green" : e.gold_impact === "bearish" ? "red" : "gray"}>{e.gold_impact}</Badge></td>
                  <td className="text-xs">{e.verification}</td>
                  <td className="text-xs">{e.source_url ? <a className="gold-text underline" href={e.source_url} target="_blank" rel="noopener noreferrer">{e.source}</a> : e.source}</td>
                </tr>))}</tbody>
            </table></div>
            {!d.events.length && <p className="muted p-4 text-sm">No events stored. Configure FRED_API_KEY, ICS calendars or the opt-in Forex Factory feed.</p>}
          </Card>
        </>
      )}</Async>
      {isAdmin && (
        <Card title="Add event manually (with source URL)">
          <div className="grid gap-3 md:grid-cols-4">
            <Field label="Name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="Country"><input className="input" value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} /></Field>
            <Field label="Time (ISO, e.g. 2026-12-10T13:30:00Z)"><input className="input num" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} /></Field>
            <Field label="Impact"><select className="input" value={form.impact} onChange={(e) => setForm({ ...form, impact: e.target.value })}><option>high</option><option>medium</option><option>low</option></select></Field>
            <Field label="Source URL"><input className="input" value={form.source_url} onChange={(e) => setForm({ ...form, source_url: e.target.value })} /></Field>
            <Field label="Forecast"><input className="input" value={form.forecast} onChange={(e) => setForm({ ...form, forecast: e.target.value })} /></Field>
            <Field label="Previous"><input className="input" value={form.previous} onChange={(e) => setForm({ ...form, previous: e.target.value })} /></Field>
            <div className="flex items-end"><Button variant="gold" onClick={async () => {
              await api("/api/calendar/events", { method: "POST", body: { ...form, forecast: form.forecast || null, previous: form.previous || null } });
              st.reload();
            }}>{t("save")}</Button></div>
          </div>
        </Card>
      )}
    </div>
  );
}
