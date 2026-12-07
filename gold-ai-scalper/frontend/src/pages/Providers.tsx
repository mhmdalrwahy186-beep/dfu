import { useState } from "react";
import { Async, Badge, Button, Card, DataClassBadge, ErrorBox, Field, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

export default function Providers() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const st = useApi<any>("/api/market/providers", 15000);
  const src = useApi<any>("/api/news/sources");
  const cfg = useApi<any>(isAdmin ? "/api/admin/config" : null);
  const [file, setFile] = useState<File | null>(null);
  const [imp, setImp] = useState({ name: "history", timeframe: "M1", offset: 0, point: 0.01 });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  const upload = async () => {
    if (!file) return;
    setErr(null);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("name", imp.name);
    fd.append("timeframe", imp.timeframe);
    fd.append("server_utc_offset_hours", String(imp.offset));
    fd.append("point", String(imp.point));
    try { setRes(await api("/api/market/import", { method: "POST", form: fd })); st.reload(); } catch (e) { setErr(String(e instanceof Error ? e.message : e)); }
  };

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.providers")} subtitle="Only LIVE-capable providers (MT5, MT5 bridge, OANDA) can drive signals. Reference providers are shown as DELAYED and never mixed into the analysed series."
        actions={isAdmin && <Button onClick={async () => { await api("/api/market/providers/reconnect", { method: "POST" }); st.reload(); }}>Reconnect</Button>} />
      {cfg.data?.warnings?.length > 0 && <Card title="Free-tier & configuration warnings"><ul className="list-disc space-y-1 ps-5 text-sm text-amber-500">{cfg.data.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul></Card>}
      <Async state={st}>{(d) => (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            {d.providers.map((p: any) => (
              <Card key={p.name} title={p.name} actions={<>{d.active === p.name && <Badge tone="gold">active</Badge>}<DataClassBadge dc={p.data_class} />{p.health.connected ? <Badge tone="green">connected</Badge> : <Badge tone="red">disconnected</Badge>}</>}>
                <KV rows={[["Configured", String(p.configured)], ["Live-capable", String(p.capabilities.live_capable)], ["Bid/Ask", String(p.capabilities.bid_ask)],
                  ["Limits", `${p.capabilities.requests_per_minute ?? "∞"}/min, ${p.capabilities.requests_per_day ?? "∞"}/day`], ["Requests today", p.requests_today],
                  ["Symbol", p.health.symbol ?? "–"], ["Last tick", fmtTime(p.health.last_tick_at, lang)], ["Errors", p.health.errors],
                  ["Last error", <span className="text-xs text-red-400">{p.health.last_error ?? "–"}</span>], ["Notes", <span className="muted text-xs">{p.capabilities.notes}</span>]]} />
              </Card>
            ))}
            {!d.providers.length && <Card><p className="muted text-sm">No providers configured. Set PROVIDER_ORDER in .env (e.g. mt5 or mt5_bridge,oanda).</p></Card>}
          </div>
          <Card title="Stored datasets (local SQLite)">
            <table className="data"><thead><tr><th>Provider</th><th>TF</th><th>From</th><th>To</th><th>Bars</th></tr></thead>
              <tbody>{d.datasets.map((x: any) => <tr key={x.provider + x.timeframe}><td>{x.provider}</td><td>{x.timeframe}</td><td>{x.start.slice(0, 16)}</td><td>{x.end.slice(0, 16)}</td><td className="num">{x.count}</td></tr>)}</tbody></table>
          </Card>
        </>
      )}</Async>
      {isAdmin && <Card title="Import historical data (CSV)">
        <div className="grid gap-3 md:grid-cols-5">
          <Field label="File (MT5 export, Dukascopy or time,open,high,low,close)"><input type="file" accept=".csv,.txt" className="input" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
          <Field label="Dataset name"><input className="input" value={imp.name} onChange={(e) => setImp({ ...imp, name: e.target.value })} /></Field>
          <Field label="Timeframe"><select className="input" value={imp.timeframe} onChange={(e) => setImp({ ...imp, timeframe: e.target.value })}>{["M1", "M5", "M15", "H1"].map((x) => <option key={x}>{x}</option>)}</select></Field>
          <Field label="Server UTC offset (h)" hint="MT5 exports use broker server time"><input className="input num" type="number" step="0.5" value={imp.offset} onChange={(e) => setImp({ ...imp, offset: +e.target.value })} /></Field>
          <div className="flex items-end"><Button variant="gold" disabled={!file} onClick={upload}>Import</Button></div>
        </div>
        {err && <div className="mt-3"><ErrorBox error={err} /></div>}
        {res && <p className="mt-3 text-sm">Stored {res.rows} bars as <b>{res.provider}</b>; dropped {res.validation.dropped_invalid} invalid; {res.validation.gaps.length} unexpected gaps; {res.validation.spikes.length} spikes flagged.</p>}
      </Card>}
      <Card title="News & calendar sources">
        <Async state={src}>{(d) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>Source</th><th>Tier</th><th>Access</th><th>Reliability</th><th>Feed status</th><th>Licence / notes</th></tr></thead>
            <tbody>{d.sources.map((s: any) => <tr key={s.key}><td><a className="gold-text underline" href={s.homepage} target="_blank" rel="noopener noreferrer">{s.name}</a>{!s.enabled && <span className="muted text-xs"> (off)</span>}</td>
              <td>{s.tier}</td><td><Badge tone={s.access === "link" ? "gray" : "green"}>{s.access}</Badge></td><td className="num">{s.reliability}</td><td className="text-xs">{s.feed_status}</td><td className="muted text-xs">{s.licence} {s.notes}</td></tr>)}</tbody></table></div>)}
        </Async>
      </Card>
    </div>
  );
}
