import { useState } from "react";
import { Async, Badge, Card, PageHeader } from "../components/ui";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

const COLORS: Record<string, string> = { asian: "bg-sky-500/50", london: "bg-indigo-500/50", new_york: "bg-[color:var(--color-gold-500)]/60", overlap: "bg-green-500/60",
  asian_kz: "bg-sky-300/40", london_kz: "bg-indigo-300/40", new_york_kz: "bg-amber-300/50", london_close_kz: "bg-zinc-400/40" };

export default function Sessions() {
  const { t, lang } = useI18n();
  const [day, setDay] = useState(() => new Date().toISOString().slice(0, 10));
  const st = useApi<any>(`/api/market/sessions?day=${day}`);
  const perf = useApi<any>("/api/performance?days=90");
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.sessions")} subtitle="Session windows are computed in local exchange time and converted automatically, so DST changes in London and New York are handled." />
      <input type="date" className="input w-auto" value={day} onChange={(e) => setDay(e.target.value)} />
      <Async state={st}>{(d) => {
        const dayStart = new Date(`${d.date}T00:00:00+04:00`).getTime();
        const span = 36 * 3600 * 1000;
        return (
          <>
            <Card title={`Timeline (Oman time) — ${d.date}`}>
              <div className="space-y-2" dir="ltr">
                {Object.entries(d.windows_utc).map(([name, w]: any) => {
                  const s = new Date(w.start).getTime(), e = new Date(w.end).getTime();
                  const left = Math.max(0, ((s - dayStart) / span) * 100), width = Math.max(0.5, ((e - s) / span) * 100);
                  return (
                    <div key={name} className="flex items-center gap-3 text-xs">
                      <div className="w-32 shrink-0">{name.endsWith("_kz") ? `KZ ${name.replace("_kz", "")}` : t(`sess.${name}`)}</div>
                      <div className="surface-2 relative h-5 flex-1 rounded"><div className={`absolute h-5 rounded ${COLORS[name] ?? "bg-zinc-500/40"}`} style={{ left: `${left}%`, width: `${width}%` }} /></div>
                      <div className="num w-40 shrink-0 text-end">{fmtTime(w.start, lang, false)}–{fmtTime(w.end, lang, false)}</div>
                    </div>
                  );
                })}
              </div>
              <p className="muted mt-3 text-xs">Axis: 36 hours from 00:00 GST. Market now: {d.market.open ? `open · ${d.market.session}` : "closed"}.</p>
            </Card>
            <Card title="Enabled for signal generation">
              <div className="flex flex-wrap gap-2">{Object.entries(d.enabled).map(([k, v]) => <Badge key={k} tone={v ? "green" : "gray"}>{k}: {String(v)}</Badge>)}</div>
              <p className="muted mt-2 text-xs">Change on the Settings page (admin).</p>
            </Card>
          </>
        );
      }}</Async>
      <Card title="Historical performance by session (engine signals, 90 days)">
        <Async state={perf}>{(p) => p.metrics.by_session ? (
          <table className="data"><thead><tr><th>{t("session")}</th><th>Trades</th><th>Win rate</th><th>Expectancy</th><th>Total R</th></tr></thead>
            <tbody>{p.metrics.by_session.map((r: any) => <tr key={r.session}><td>{t(`sess.${r.session}`)}</td><td className="num">{r.trades}</td><td className="num">{(r.win_rate * 100).toFixed(0)}%</td><td className="num">{r.expectancy_r}</td><td className="num">{r.total_r}</td></tr>)}</tbody>
          </table>) : <p className="muted text-sm">No closed signals yet. Backtest results by session are on the Backtesting page.</p>}
        </Async>
      </Card>
    </div>
  );
}
