"use client";
import { ExternalLink, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, Tabs } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtNum, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const VS: Record<string, "good" | "warn" | "bad" | "muted"> = { CONFIRMED: "good", UNVERIFIED: "warn", MISLEADING: "bad", FALSE: "bad", OUTDATED: "muted" };

function Item({ title, url, source, published, retrieved, status, cred, sent, impact, assets, inj, extra }: any) {
  const { tz, lang } = useI18n();
  return (
    <li className="rounded-lg border border-line bg-surface-0 p-3">
      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
        <Badge tone={VS[status] ?? "muted"}>{status}</Badge>
        {impact !== "low" && <Badge tone={impact === "high" ? "bad" : "warn"}>impact {impact}</Badge>}
        {inj && <Badge tone="bad" title="Contains instruction-like text; treated as untrusted data">injection pattern</Badge>}
        {extra}
        {assets?.map((a: string) => <Badge key={a} tone="info">{a}</Badge>)}
      </div>
      <p className="mt-1.5 text-sm break-words text-ink" dir="auto">{title}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-3">
        <span>{source}</span><span>published {fmtTime(published, tz, lang)}</span><span>retrieved {ago(retrieved)} ago</span>
        <span className="num">cred {fmtNum(cred, 2)}</span><span className={`num ${sent > 0.1 ? "text-good" : sent < -0.1 ? "text-[#ff7a7b]" : ""}`}>sent {sent > 0 ? "+" : ""}{fmtNum(sent, 2)}</span>
        {url && <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 text-accent">source <ExternalLink size={11} /></a>}
      </div>
    </li>
  );
}

export default function Intelligence() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const [tab, setTab] = useState("news");
  const [vf, setVf] = useState("");
  const q = vf ? `?status=${vf}` : "";
  const news = useApi<any[]>(`/intel/news${q}`, 60000);
  const x = useApi<any[]>(`/intel/x${q}`, 60000);
  const status = useApi<any>("/intel/status", 60000);
  const cal = useApi<any[]>("/calendar", 60000);
  const alerts = useApi<any>("/intel/alerts", 60000);
  const [busy, setBusy] = useState(false);
  const refresh = async () => { setBusy(true); try { await api("/intel/refresh", { method: "POST" }); } finally { setBusy(false); news.reload(); x.reload(); status.reload(); cal.reload(); } };
  const st = status.data;

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_intel")} subtitle="Every external item is untrusted data. Trades are never executed on unverified social media posts."
        actions={<>
          <Select value={vf} onChange={(e) => setVf(e.target.value)} options={[{ value: "", label: "All statuses" }, ...["CONFIRMED", "UNVERIFIED", "MISLEADING", "FALSE", "OUTDATED"].map((v) => ({ value: v, label: v }))]} />
          {can("trader") && <Button onClick={refresh} disabled={busy}><RefreshCw size={14} className={busy ? "animate-spin" : ""} /> {t("refresh")}</Button>}
        </>} />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {[["News feeds", st?.news?.configured, st?.news?.last_success_at, "Set NEWS_RSS_FEEDS (permitted RSS / licensed feeds)"],
          ["X API v2", st?.x?.configured, st?.x?.last_success_at, st?.x?.last_error ?? "Set X_BEARER_TOKEN (paid X API access)"],
          ["Economic calendar", st?.calendar?.configured, st?.calendar?.last_success_at, st?.calendar?.last_error ?? "Set ECONOMIC_CALENDAR_URL or add events below"],
          ["On-chain (Whale Alert)", st?.onchain?.configured, null, st?.onchain?.error ?? "Set WHALE_ALERT_API_KEY"],
          ["Fear & Greed", !!st?.fear_greed?.value, st?.fear_greed?.value?.retrieved_at, st?.fear_greed?.error ?? ""]].map(([n, c, at, hint]: any) => (
          <div key={n} className="glass rounded-xl p-3 text-xs">
            <div className="flex items-center justify-between"><span className="font-medium">{n}</span><Badge tone={c ? "good" : "muted"}>{c ? t("configured") : "DISCONNECTED"}</Badge></div>
            <div className="mt-1 break-words text-ink-3">{c && at ? `last success ${ago(at)} ago` : hint}</div>
          </div>
        ))}
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "news", label: t("news") }, { value: "x", label: t("xfeed") }, { value: "calendar", label: t("calendar") },
        { value: "whales", label: t("whales") }, { value: "alerts", label: t("alerts") }]} />
      {tab === "news" && <Card title={t("news")}><ErrorNote error={news.error} />{!news.data?.length ? <Empty>No articles stored. Configure feeds to start collecting — headlines are never fabricated.</Empty> :
        <ul className="space-y-2">{news.data.map((n) => <Item key={n.id} title={n.title} url={n.url} source={n.source} published={n.published_at} retrieved={n.retrieved_at}
          status={n.verification_status} cred={n.credibility} sent={n.sentiment} impact={n.impact} assets={n.assets} inj={n.injection_flag}
          extra={n.breaking && <Badge tone="bad">BREAKING</Badge>} />)}</ul>}</Card>}
      {tab === "x" && <Card title={t("xfeed")}><ErrorNote error={x.error} />{!x.data?.length ? <Empty>No posts. The X integration is disconnected until an authorized bearer token is configured.</Empty> :
        <ul className="space-y-2">{x.data.map((p) => <Item key={p.id} title={p.text} url={p.url} source={`@${p.author_username}`} published={p.published_at} retrieved={p.retrieved_at}
          status={p.verification_status} cred={p.credibility} sent={p.sentiment} impact={p.impact} assets={p.assets} inj={p.injection_flag}
          extra={<>{p.metrics?.coordinated && <Badge tone="bad">coordinated</Badge>}{p.duplicate_of && <Badge>duplicate</Badge>}</>} />)}</ul>}</Card>}
      {tab === "calendar" && <CalendarTab cal={cal} />}
      {tab === "whales" && <Card title={t("whales")}>{!st?.onchain?.recent?.length ? <Empty>{st?.onchain?.configured ? "No large verified transfers in the window." : "On-chain data disconnected (no Whale Alert key)."}</Empty> :
        <ul className="space-y-1 text-xs">{st.onchain.recent.map((w: any) => <li key={w.hash} className="flex flex-wrap gap-3 rounded-md bg-surface-0 px-3 py-1.5"><span className="font-medium">{w.symbol}</span><span className="num">${fmtNum(w.amount_usd, 0)}</span><span className="text-ink-3">{w.from_type} → {w.to_type}</span><span className="ms-auto text-ink-3">{fmtTime(w.ts, tz, lang)}</span></li>)}</ul>}
        <p className="mt-2 text-[11px] text-ink-3">Large transfers are verified facts, not price predictions.</p></Card>}
      {tab === "alerts" && <Card title={t("alerts")}>
        {!alerts.data || (!alerts.data.posts.length && !alerts.data.news.length && !alerts.data.manipulation_vetoes.length) ? <Empty>No suspicious activity detected in the last 48h.</Empty> : (
          <div className="space-y-3 text-xs">
            {alerts.data.manipulation_vetoes.map((v: any, i: number) => <div key={i} className="rounded-lg bg-[var(--critical-soft)] p-2 text-[#ffb0b1]">Manipulation veto on {v.symbol}: {v.rejection_reasons.join("; ")}</div>)}
            <ul className="space-y-2">{alerts.data.posts.map((p: any) => <Item key={p.id} title={p.text} url={p.url} source={`@${p.author_username}`} published={p.published_at} retrieved={p.retrieved_at}
              status={p.verification_status} cred={p.credibility} sent={p.sentiment} impact={p.impact} assets={p.assets} inj={p.injection_flag} />)}</ul>
          </div>)}
      </Card>}
    </div>
  );
}

const FF_FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json";

function CalendarFeed({ onChange }: { onChange: () => void }) {
  const { can } = useAuth();
  const st = useApi<any>("/intel/status");
  const [url, setUrl] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const cur = st.data?.calendar;
  const save = async (u: string | null) => {
    setErr(null); setMsg(null);
    try {
      const r = await api<any>("/settings/calendar-url", { method: "PUT", body: { url: u } });
      setMsg(r.refresh?.error ? `Saved, but fetching failed: ${r.refresh.error}` : `Saved. ${r.refresh?.added ?? 0} new events loaded.`);
      st.reload(); onChange();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="mb-4 rounded-lg border border-line bg-surface-0 p-3 text-xs">
      <div className="mb-1 font-semibold text-ink-2">Automatic calendar feed</div>
      <p className="text-ink-3">{cur?.feed_url_set ? <>Current feed: <code className="num break-all">{cur.feed_url}</code>{cur.last_success_at ? " · last update OK" : cur.last_error ? ` · error: ${cur.last_error}` : ""}</> : "No feed configured: events must be entered manually below."}</p>
      {can("admin") && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button size="sm" variant="primary" onClick={() => save(FF_FEED)}>Use ForexFactory weekly feed</Button>
          <Input className="max-w-sm" placeholder="or another https:// JSON feed" value={url} onChange={(e) => setUrl(e.target.value)} />
          <Button size="sm" onClick={() => save(url || null)}>Save URL</Button>
          {cur?.feed_url_set && <Button size="sm" variant="ghost" onClick={() => save(null)}>Remove feed</Button>}
        </div>
      )}
      <p className="mt-2 text-[11px] text-ink-3">ForexFactory is a third-party source (refreshed at most hourly). Cross-check important releases with the official agency schedule.</p>
      {msg && <p className="mt-1 text-good">{msg}</p>}
      <ErrorNote error={err} />
    </div>
  );
}

function CalendarTab({ cal }: { cal: any }) {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const [f, setF] = useState({ title: "", country: "USD", impact: "high", scheduled_at: "" });
  const [err, setErr] = useState<string | null>(null);
  const add = async () => {
    setErr(null);
    try { await api("/calendar", { method: "POST", body: { ...f, scheduled_at: new Date(f.scheduled_at).toISOString() } }); setF({ ...f, title: "" }); cal.reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <Card title={t("calendar")} subtitle={`Times shown in ${tz}`}>
      <CalendarFeed onChange={cal.reload} />
      {!cal.data?.length ? <Empty>No scheduled events. The Economic Calendar agent abstains (blocking trades) until a source is configured or events are entered.</Empty> : (
        <ul className="space-y-1.5">{cal.data.map((e: any) => (
          <li key={e.id} className="flex flex-wrap items-center gap-3 rounded-lg bg-surface-0 px-3 py-2 text-sm">
            <Badge tone={e.impact === "high" ? "bad" : e.impact === "medium" ? "warn" : "muted"}>{e.impact}</Badge><span className="num w-10 text-xs">{e.country}</span>
            <span className="flex-1">{e.title}</span><span className="num text-xs text-ink-2">{fmtTime(e.scheduled_at, tz, lang)}</span>
            <span className="text-[11px] text-ink-3">{e.source.startsWith("manual") ? "manual" : e.source}</span>
            {can("trader") && <button className="text-[11px] text-ink-3 hover:text-bad" onClick={async () => { await api(`/calendar/${e.id}`, { method: "DELETE" }); cal.reload(); }}>remove</button>}
          </li>))}</ul>
      )}
      {can("trader") && (
        <div className="mt-4 grid gap-2 sm:grid-cols-5">
          <Field label="Event"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="US CPI (YoY)" /></Field>
          <Field label="Currency"><Input value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} /></Field>
          <Field label="Impact"><Select className="w-full" value={f.impact} onChange={(e) => setF({ ...f, impact: e.target.value })} options={["low", "medium", "high"].map((v) => ({ value: v, label: v }))} /></Field>
          <Field label={`Time (${tz})`}><Input type="datetime-local" value={f.scheduled_at} onChange={(e) => setF({ ...f, scheduled_at: e.target.value })} /></Field>
          <div className="flex items-end"><Button className="w-full" onClick={add} disabled={!f.title || !f.scheduled_at}>Add event</Button></div>
          <div className="sm:col-span-5"><ErrorNote error={err} /><p className="text-[11px] text-ink-3">Enter only events from an official schedule (e.g. BLS, Federal Reserve). Datetime is interpreted in your browser&apos;s local time.</p></div>
        </div>
      )}
    </Card>
  );
}
