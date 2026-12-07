import { useState } from "react";
import { Async, Badge, Button, Card, ErrorBox, Field, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtTime } from "../lib/format";

export default function Admin() {
  const { t, lang } = useI18n();
  const settings = useApi<any>("/api/settings", 15000);
  const cfg = useApi<any>("/api/admin/config");
  const val = useApi<any>("/api/admin/validation-summary");
  const audit = useApi<any>("/api/system/audit?limit=50", 30000);
  const notif = useApi<any>("/api/system/notifications?limit=30", 30000);
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { setErr(null); try { await fn(); settings.reload(); audit.reload(); } catch (e) { setErr(String(e instanceof Error ? e.message : e)); } };
  const ks = settings.data?.kill_switch;
  const approved = settings.data?.notifications?.production_approved;

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.admin")} />
      {err && <ErrorBox error={err} />}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("killSwitch")} actions={ks ? <Badge tone="red">ACTIVE</Badge> : <Badge tone="green">off</Badge>}>
          <p className="muted mb-3 text-sm">Immediately stops all NEW signal generation. Open signals continue to be tracked so outcomes are recorded honestly.</p>
          <div className="flex flex-wrap gap-2">
            <input className="input max-w-xs" placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            {ks ? <Button onClick={() => act(() => api("/api/admin/kill-switch", { method: "POST", body: { on: false } }))}>Release</Button>
              : <Button variant="danger" onClick={() => act(() => api("/api/admin/kill-switch", { method: "POST", body: { on: true, reason } }))}>ACTIVATE KILL SWITCH</Button>}
          </div>
          {ks && <p className="mt-2 text-xs">Reason: {settings.data?.kill_switch_reason ?? "–"}</p>}
        </Card>
        <Card title="Production signal notifications" actions={approved ? <Badge tone="green">approved</Badge> : <Badge tone="amber">paper only</Badge>}>
          <p className="muted mb-3 text-sm">Until approved, signals go only to admin Telegram chats tagged PAPER. Broadcast also requires APP_MODE=live_signals and TELEGRAM_CHANNEL_ID.</p>
          <Async state={val}>{(v) => (
            <KV rows={[["Engine signals", v.engine_signals], ["Closed & filled", v.closed_filled], ["Expectancy (R)", v.expectancy_r ?? "–"],
              ["Paper trades closed", v.paper.closed_trades], ["Paper net P&L", v.paper.net_pnl], ["Recommendation", <span className="muted text-xs">{v.recommendation}</span>]]} />
          )}</Async>
          {!approved ? (
            <div className="mt-3 space-y-2">
              <Field label='Type "I HAVE VALIDATED THE SYSTEM" to approve'><input className="input" value={confirm} onChange={(e) => setConfirm(e.target.value)} /></Field>
              <Button variant="gold" disabled={confirm !== "I HAVE VALIDATED THE SYSTEM"} onClick={() => act(() => api("/api/admin/approve-notifications", { method: "POST", body: { approve: true, confirm } }))}>Approve</Button>
            </div>
          ) : <div className="mt-3"><Button onClick={() => act(() => api("/api/admin/approve-notifications", { method: "POST", body: { approve: false } }))}>Revoke approval</Button>
            <p className="muted mt-1 text-xs">Approved by {settings.data?.notifications?.approved_by} at {fmtTime(settings.data?.notifications?.approved_at, lang)}</p></div>}
        </Card>
      </div>
      <Card title="Configuration (no secret values are ever returned)">
        <Async state={cfg}>{(c) => (
          <>
            <KV rows={[["App mode", c.app_mode], ["Free mode", String(c.free_mode)], ["Auth mode", c.auth_mode], ["Environment", c.environment], ["Provider order", c.provider_order.join(" → ")]]} />
            <div className="mt-3 flex flex-wrap gap-1.5">{Object.entries(c.configured).map(([k, v]: any) => <Badge key={k} tone={v ? "green" : "gray"}>{k}{typeof v === "number" ? `: ${v}` : ""}</Badge>)}</div>
            <ul className="mt-3 list-disc space-y-1 ps-5 text-xs text-amber-500">{c.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>
          </>
        )}</Async>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Audit log"><Async state={audit}>{(d) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>{t("time")}</th><th>Actor</th><th>Action</th><th>Target</th><th>IP</th></tr></thead>
            <tbody>{d.items.map((a: any) => <tr key={a.id}><td className="whitespace-nowrap text-xs">{fmtTime(a.time, lang)}</td><td className="text-xs">{a.actor}</td><td className="text-xs">{a.action}</td><td className="text-xs">{a.target ?? ""}</td><td className="text-xs">{a.ip ?? ""}</td></tr>)}</tbody></table></div>)}
        </Async></Card>
        <Card title="Notification log"><Async state={notif}>{(d) => (
          <div className="scroll-x"><table className="data"><thead><tr><th>{t("time")}</th><th>Kind</th><th>Target</th><th>{t("status")}</th></tr></thead>
            <tbody>{d.items.map((n: any) => <tr key={n.id}><td className="whitespace-nowrap text-xs">{fmtTime(n.time, lang)}</td><td className="text-xs">{n.kind}</td><td className="text-xs">{n.target ?? "–"}</td><td><Badge tone={n.status === "sent" ? "green" : n.status === "failed" ? "red" : "gray"}>{n.status}</Badge></td></tr>)}</tbody></table></div>)}
        </Async></Card>
      </div>
    </div>
  );
}
