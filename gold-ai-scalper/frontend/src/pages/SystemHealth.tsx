import { Async, Badge, Card, KV, PageHeader, Stat } from "../components/ui";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

const ok = (v: any) => (v === true ? <Badge tone="green">OK</Badge> : v === false ? <Badge tone="red">problem</Badge> : <Badge>n/a</Badge>);

export default function SystemHealth() {
  const { t, lang } = useI18n();
  const { isAdmin } = useAuth();
  const st = useApi<any>("/api/system/health", 15000);
  const logs = useApi<any>(isAdmin ? "/api/system/logs?limit=60" : null, 30000);
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.system")} subtitle="Automatic recovery restarts failed loops with back-off. The kill switch on the Admin page stops new signals immediately." />
      <Async state={st}>{(h) => (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
            <Stat label="Overall" value={h.overall} tone={h.overall === "ok" ? "up" : "down"} sub={h.problems.join(", ") || "no problems"} />
            <Stat label="CPU" value={`${h.resources.cpu_pct}%`} />
            <Stat label="Memory" value={`${h.resources.mem_pct}%`} sub={`process ${h.resources.process_rss_mb} MB`} />
            <Stat label="Disk" value={`${h.resources.disk_pct}%`} />
            <Stat label="Uptime" value={`${Math.floor(h.resources.uptime_s / 3600)}h ${Math.floor((h.resources.uptime_s % 3600) / 60)}m`} />
            <Stat label="Data availability today" value={h.availability_today != null ? `${(h.availability_today * 100).toFixed(1)}%` : "–"} sub="of market-open checks" />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {Object.entries(h.components).map(([name, c]: any) => (
              <Card key={name} title={name.replace(/_/g, " ")} actions={ok(c.ok)}>
                <KV rows={Object.entries(c).filter(([k]) => !["ok", "adapters", "relationships", "assets_daily"].includes(k)).slice(0, 10).map(([k, v]) => [k, typeof v === "object" ? JSON.stringify(v) : String(v)])} />
                {name === "news" && c.adapters && (
                  <table className="data mt-2"><thead><tr><th>Adapter</th><th>Last OK</th><th>Items</th><th>Error</th></tr></thead>
                    <tbody>{c.adapters.map((a: any) => <tr key={a.key + (a.last_run ?? "")}><td className="text-xs">{a.key}{!a.configured && " (not configured)"}</td><td className="text-xs">{fmtTime(a.last_ok, lang)}</td><td className="num">{a.items_last_run}</td><td className="text-xs text-red-400">{a.last_error ?? ""}</td></tr>)}</tbody></table>
                )}
              </Card>
            ))}
          </div>
          <Card title="Last activity"><KV rows={[["Last analysis", fmtTime(h.last_analysis, lang)], ["Last signal", fmtTime(h.last_signal, lang)], ["Loop errors", Object.keys(h.loop_errors).length ? JSON.stringify(h.loop_errors) : "none"]]} /></Card>
        </>
      )}</Async>
      {isAdmin && <Card title="System log">
        <Async state={logs}>{(d) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>{t("time")}</th><th>Level</th><th>Component</th><th>Message</th></tr></thead>
            <tbody>{d.items.map((l: any) => <tr key={l.id}><td className="whitespace-nowrap text-xs">{fmtTime(l.time, lang)}</td><td><Badge tone={l.level === "ERROR" ? "red" : l.level === "WARNING" ? "amber" : "gray"}>{l.level}</Badge></td><td className="text-xs">{l.component}</td><td className="text-xs">{l.message}</td></tr>)}</tbody></table></div>)}
        </Async>
      </Card>}
    </div>
  );
}
