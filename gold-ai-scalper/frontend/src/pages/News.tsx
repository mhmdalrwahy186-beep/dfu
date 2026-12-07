import { useState } from "react";
import { Async, Badge, Button, Card, PageHeader, SentimentBadge } from "../components/ui";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { countdown, fmtTime } from "../lib/format";

const FILTERS: [string, Record<string, string>][] = [
  ["All", {}], ["High impact", { impact: "high" }], ["US economy", { category: "us_economy" }], ["Central banks", { category: "central_bank" }],
  ["Geopolitical", { category: "geopolitical" }], ["Gold", { category: "gold_specific" }], ["Bullish", { sentiment: "bullish" }],
  ["Bearish", { sentiment: "bearish" }], ["Neutral", { sentiment: "neutral" }], ["Official only", { official: "true" }], ["Verified", { verified: "true" }],
];

export default function News() {
  const { t, lang } = useI18n();
  const [f, setF] = useState(0);
  const [page, setPage] = useState(0);
  const qs = new URLSearchParams({ limit: "30", offset: String(page * 30), ...FILTERS[f][1] });
  const st = useApi<any>(`/api/news?${qs}`, 60000);
  const cal = useApi<any>("/api/calendar?days_back=0&days_ahead=2", 60000);
  const next = (cal.data?.events ?? []).filter((e: any) => e.impact === "high" && new Date(e.scheduled_at) > new Date()).slice(0, 4);
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.news")} subtitle="Headlines and short excerpts only, always linked to the original publisher. Official sources are prioritised; syndicated wire copies count as one confirmation." />
      {next.length > 0 && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{next.map((e: any) => (
          <div key={e.id} className="surface rounded-xl p-3"><div className="muted text-xs">{e.country} · {e.name}</div><div className="num mt-1 text-lg gold-text">{countdown(e.scheduled_at)}</div><div className="muted text-xs">{fmtTime(e.scheduled_at, lang)}</div></div>
        ))}</div>
      )}
      <div className="flex flex-wrap gap-1.5">{FILTERS.map(([label], i) => (
        <button key={label} onClick={() => { setF(i); setPage(0); }} className={`rounded-full px-3 py-1 text-xs ${i === f ? "bg-[color:var(--color-gold-500)] text-black" : "surface"}`}>{label}</button>
      ))}</div>
      <Async state={st}>{(d) => (
        <div className="space-y-2">
          {d.items.map((n: any) => (
            <Card key={n.id}>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <Badge tone={n.tier === 1 ? "gold" : "gray"}>{n.source_name}{n.tier === 1 ? " · official" : ""}</Badge>
                <Badge tone={n.impact === "high" ? "red" : n.impact === "medium" ? "amber" : "gray"}>{n.impact}</Badge>
                <SentimentBadge s={n.sentiment} />
                {n.verified ? <Badge tone="green">{t("verified")}</Badge> : <Badge>{t("unverified")}</Badge>}
                {n.breaking && <Badge tone="red">BREAKING</Badge>}
                {n.suspicious && <Badge tone="red" title="Possible manipulation / prompt-injection text — excluded from analysis">flagged</Badge>}
                <span className="muted">{fmtTime(n.published_at, lang)}{!n.publish_time_verified && " (time unverified)"}</span>
                <span className="muted">· {t("confirmations")}: {n.confirmations}</span>
              </div>
              <a href={n.url} target="_blank" rel="noopener noreferrer nofollow" className="mt-2 block font-medium hover:underline">{n.title}</a>
              {n.summary && <p className="muted mt-1 text-sm">{n.summary}</p>}
              {n.sentiment_rules?.length > 0 && <p className="muted mt-1 text-xs">Drivers: {n.sentiment_rules.join(", ")} · category {n.category}</p>}
            </Card>
          ))}
          {!d.items.length && <Card><p className="muted text-sm">No news stored for this filter. Check the Data Providers page for adapter status.</p></Card>}
          <div className="flex justify-end gap-2"><Button small disabled={page === 0} onClick={() => setPage(page - 1)}>‹</Button><Button small disabled={(page + 1) * 30 >= d.total} onClick={() => setPage(page + 1)}>›</Button></div>
          <p className="muted text-xs">{d.note}</p>
        </div>
      )}</Async>
    </div>
  );
}
