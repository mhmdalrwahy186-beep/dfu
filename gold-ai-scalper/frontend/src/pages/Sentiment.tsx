import { Async, Card, KV, PageHeader, SentimentBadge } from "../components/ui";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

export default function Sentiment() {
  const { t, lang } = useI18n();
  const st = useApi<any>("/api/news/sentiment", 60000);
  const impact = useApi<any>("/api/news/impact?days=60", 300000);
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.sentiment")} subtitle="Gold-specific interpretation: e.g. strong US data or a hawkish Fed is usually negative for gold even when 'positive' for markets." />
      <Async state={st}>{(d) => (
        <>
          <div className="grid gap-4 md:grid-cols-3">
            <Card title="Distribution (24h)">
              <div className="space-y-2">{Object.entries(d.distribution_24h).map(([k, v]: any) => (
                <div key={k} className="flex items-center justify-between"><SentimentBadge s={k} /><span className="num">{v}</span></div>
              ))}{!Object.keys(d.distribution_24h).length && <p className="muted text-sm">No items.</p>}</div>
            </Card>
            <Card title="News view for BUY setups"><KV rows={[["Support", `${(d.view_buy.fraction * 100).toFixed(0)}%`], ["Risk", d.view_buy.risk_level], ["Available", String(d.view_buy.available)]]} /><p className="muted mt-2 text-xs">{d.view_buy.summary}</p></Card>
            <Card title="News view for SELL setups"><KV rows={[["Support", `${(d.view_sell.fraction * 100).toFixed(0)}%`], ["Risk", d.view_sell.risk_level], ["Available", String(d.view_sell.available)]]} /><p className="muted mt-2 text-xs">{d.view_sell.summary}</p></Card>
          </div>
          <Card title="Timeline (24h)">
            <div className="flex h-40 items-end gap-0.5" dir="ltr">
              {d.timeline.map((p: any, i: number) => (
                <div key={i} title={`${fmtTime(p.time, lang)} ${p.title}`} className={p.score >= 0 ? "bg-green-500/70" : "bg-red-500/70"}
                  style={{ height: `${Math.max(4, Math.abs(p.score) * 100)}%`, width: 6, opacity: p.impact === "high" ? 1 : 0.5 }} />
              ))}
            </div>
            <p className="muted mt-2 text-xs">{d.method}</p>
          </Card>
        </>
      )}</Async>
      <Card title="Historical news impact (60 days, M5 moves after publication)">
        <Async state={impact}>{(d) => d.n ? (
          <div className="scroll-x"><table className="data"><thead><tr><th>Group</th><th>Value</th><th>N</th><th>Mean |move| 15m</th><th>Mean |move| 60m</th><th>Mean move 60m</th><th>Direction agreement</th></tr></thead>
            <tbody>{d.groups.map((g: any) => <tr key={g.group + g.name}><td>{g.group}</td><td>{g.name}</td><td className="num">{g.n}</td><td className="num">{g.mean_abs_move_15}</td><td className="num">{g.mean_abs_move_60}</td><td className="num">{g.mean_move_60}</td><td className="num">{g.direction_agreement != null ? `${(g.direction_agreement * 100).toFixed(0)}%` : "–"}</td></tr>)}</tbody>
          </table></div>) : <p className="muted text-sm">Not enough stored news with matching price history yet.</p>}
        </Async>
      </Card>
    </div>
  );
}
