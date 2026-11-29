"use client";
import { useState } from "react";
import { ExecutionControl } from "@/components/execution-control";
import { MT5Setup } from "@/components/mt5-setup";
import { Badge, Button, Card, ErrorNote, Field, Input, PageHeader, Select, Table, Td } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export default function Settings() {
  const { t, lang, setLang, tz, setTz } = useI18n();
  const { can, user, refresh } = useAuth();
  const s = useApi<any>("/settings");
  const np = useApi<any>("/notifications/preferences");
  const policy = useApi<any>("/policies/crypto");
  const brokers = useApi<any[]>(can("admin") ? "/brokers" : null);
  const users = useApi<any[]>(can("admin") ? "/auth/users" : null);
  const live = useApi<any>("/live/preflight");
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [mfa, setMfa] = useState<{ uri?: string; secret?: string; code: string }>({ code: "" });
  const [wl, setWl] = useState("");
  const [b, setB] = useState({ name: "", provider: "binance", environment: "paper", api_key: "", api_secret: "" });
  const [nu, setNu] = useState({ email: "", password: "", role: "viewer" });
  const run = async (fn: () => Promise<unknown>, ok = "Saved") => { setErr(null); setMsg(null); try { await fn(); setMsg(ok); } catch (e) { setErr((e as Error).message); } };
  const known = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  const zones = Array.from(new Set(["UTC", tz, ...known]));

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_settings")} subtitle="Secret API keys are configured on the server (environment / secret manager) and are never sent to the browser." />
      <ErrorNote error={err} />{msg && <p className="text-xs text-good">{msg}</p>}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={t("executionMode")}><ExecutionControl /></Card>
        <MT5Setup />
        <Card title="Preferences">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("language")}><Select className="w-full" value={lang} onChange={(e) => setLang(e.target.value as "en" | "ar")} options={[{ value: "en", label: "English" }, { value: "ar", label: "العربية" }]} /></Field>
            <Field label={t("timezone")}><Select className="w-full" value={tz} onChange={(e) => setTz(e.target.value)} options={zones.map((z) => ({ value: z, label: z }))} /></Field>
          </div>
          <Button className="mt-3" onClick={() => run(async () => { await api("/auth/me/preferences", { method: "PUT", body: { language: lang, timezone: tz } }); await refresh(); })}>{t("save")}</Button>
          <div className="mt-4 border-t border-line pt-3">
            <div className="text-xs font-semibold text-ink-2">Multi-factor authentication</div>
            {user?.mfa_enabled ? <Badge tone="good">MFA enabled</Badge> : mfa.uri ? (
              <div className="mt-2 space-y-2 text-xs">
                <p className="text-ink-3">Add this secret to your authenticator app, then enter a code.</p>
                <code className="num block rounded bg-surface-0 p-2 break-all">{mfa.secret}</code>
                <div className="flex gap-2"><Input value={mfa.code} onChange={(e) => setMfa({ ...mfa, code: e.target.value })} placeholder="123456" className="w-32" />
                  <Button onClick={() => run(async () => { await api("/auth/mfa/enable", { method: "POST", body: { code: mfa.code } }); await refresh(); setMfa({ code: "" }); }, "MFA enabled")}>Enable</Button></div>
              </div>
            ) : <Button size="sm" className="mt-2" onClick={() => run(async () => { const r = await api<any>("/auth/mfa/setup", { method: "POST" }); setMfa({ uri: r.otpauth_uri, secret: r.secret, code: "" }); }, "Scan the secret")}>Set up MFA</Button>}
          </div>
        </Card>
        <Card title="Platform configuration">
          {s.data && (
            <div className="space-y-2 text-xs">
              {[["Market data provider", s.data.market_data_provider], ["Trading mode", s.data.trading_mode], ["Paper starting balance", s.data.paper_starting_balance],
                ["Scan interval (s)", s.data.scan_interval_seconds], ["Approval TTL (s)", s.data.approval_ttl_seconds], ["Agent timeout (s)", s.data.agent_timeout_seconds],
                ["News feeds", s.data.news_feeds.length ? s.data.news_feeds.join(", ") : "none"], ["AI budget", `$${s.data.ai_budget.daily_usd}/day · $${s.data.ai_budget.monthly_usd}/month`],
                ["LLM models", Object.entries(s.data.llm_models).map(([k, v]) => `${k}: ${v}`).join(" · ")]].map(([k, v]) => (
                <div key={k as string} className="flex justify-between gap-3"><span className="text-ink-3">{k}</span><span className="num text-end break-all">{String(v)}</span></div>))}
              <div className="flex flex-wrap gap-1.5 pt-2">{Object.entries(s.data.secrets_configured).map(([k, v]) => <Badge key={k} tone={v ? "good" : "muted"}>{k}: {v ? "set" : "not set"}</Badge>)}</div>
            </div>
          )}
          {can("admin") && <div className="mt-4 flex gap-2"><Input placeholder={s.data?.watchlist?.join(",")} value={wl} onChange={(e) => setWl(e.target.value)} />
            <Button onClick={() => run(() => api("/market/watchlist", { method: "PUT", body: { symbols: wl.split(",").map((x) => x.trim()).filter(Boolean) } }))}>Update watchlist</Button></div>}
        </Card>
        <Card title="Voting policy (crypto)" subtitle="Core agents are always required. Integration agents become required as soon as their source is configured.">
          {policy.data && <Table head={["Agent", "Rule"]}>{Object.entries(policy.data.rules).sort(([a], [b]) => a.localeCompare(b)).map(([a, r]: any) => <tr key={a}><Td mono>{a}</Td><Td><Badge tone={r === "required" ? "good" : "warn"}>{r}</Badge></Td></tr>)}</Table>}
        </Card>
        <Card title="Notifications">
          {np.data && <>
            <div className="mb-2 flex flex-wrap gap-1.5">{Object.entries(np.data.channels).map(([k, v]) => <Badge key={k} tone={v ? "good" : "muted"}>{k}: {v ? "connected" : "not configured"}</Badge>)}</div>
            <div className="grid grid-cols-2 gap-1 text-xs sm:grid-cols-3">{np.data.categories.map((c: string) => (
              <label key={c} className="flex items-center gap-1.5"><input type="checkbox" checked={np.data.prefs.enabled?.[c] ?? true}
                onChange={(e) => np.setData({ ...np.data, prefs: { ...np.data.prefs, enabled: { ...np.data.prefs.enabled, [c]: e.target.checked } } })} />{c}</label>))}</div>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <Field label="Quiet hours start"><Input type="time" value={np.data.prefs.quiet_hours?.start ?? ""} onChange={(e) => np.setData({ ...np.data, prefs: { ...np.data.prefs, quiet_hours: { ...np.data.prefs.quiet_hours, start: e.target.value } } })} /></Field>
              <Field label="Quiet hours end"><Input type="time" value={np.data.prefs.quiet_hours?.end ?? ""} onChange={(e) => np.setData({ ...np.data, prefs: { ...np.data.prefs, quiet_hours: { ...np.data.prefs.quiet_hours, end: e.target.value } } })} /></Field>
            </div>
            {can("trader") && <div className="mt-3 flex gap-2"><Button onClick={() => run(() => api("/notifications/preferences", { method: "PUT", body: { ...np.data.prefs, timezone: tz } }))}>{t("save")}</Button>
              <Button variant="ghost" onClick={() => run(() => api("/notifications/test", { method: "POST" }), "Test sent")}>Send test</Button></div>}
            <p className="mt-2 text-[11px] text-ink-3">Emergency and risk-limit alerts ignore quiet hours.</p>
          </>}
        </Card>
        {can("admin") && <Card title="Broker credentials" subtitle="Encrypted at rest. Never grant withdrawal, transfer or margin permissions. Use separate keys for paper and live.">
          <Table head={["Name", "Provider", "Env", "Key", "Status"]}>{(brokers.data ?? []).map((x) => <tr key={x.id}><Td>{x.name}</Td><Td>{x.provider}</Td><Td>{x.environment}</Td><Td mono>{x.api_key_hint}</Td><Td><Badge>{x.status}</Badge></Td></tr>)}</Table>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <Input placeholder="Name" value={b.name} onChange={(e) => setB({ ...b, name: e.target.value })} />
            <Select value={b.provider} onChange={(e) => setB({ ...b, provider: e.target.value })} options={["binance", "kraken", "coinbase", "alpaca", "ibkr", "mt5"].map((x) => ({ value: x, label: x }))} />
            <Select value={b.environment} onChange={(e) => setB({ ...b, environment: e.target.value })} options={[{ value: "paper", label: "paper / testnet" }, { value: "live", label: "live" }]} />
            <Input placeholder="API key" autoComplete="off" value={b.api_key} onChange={(e) => setB({ ...b, api_key: e.target.value })} />
            <Input placeholder="API secret" type="password" autoComplete="off" value={b.api_secret} onChange={(e) => setB({ ...b, api_secret: e.target.value })} />
            <Button onClick={() => run(async () => { await api("/brokers", { method: "POST", body: { ...b, permissions: ["trade"] } }); setB({ ...b, api_key: "", api_secret: "" }); brokers.reload(); })}>Add (encrypted)</Button>
          </div>
        </Card>}
        <Card title="Live trading preflight" subtitle={live.data?.blocker}>
          {live.data && <ul className="space-y-1 text-xs">{Object.entries(live.data.checks).map(([k, v]) => <li key={k} className={v ? "text-good" : "text-[#ff7a7b]"}>{v ? "✓" : "✕"} {k.replaceAll("_", " ")}</li>)}</ul>}
          <p className="mt-2 text-[11px] text-ink-3">Live trading stays disabled by default and requires the environment flag, explicit authorization, a verified live broker adapter and passing all checks.</p>
        </Card>
        {can("admin") && <Card title="Users & roles">
          <Table head={["Email", "Role", "MFA"]}>{(users.data ?? []).map((u) => <tr key={u.id}><Td>{u.email}</Td><Td><Badge>{u.role}</Badge></Td><Td>{u.mfa_enabled ? "on" : "off"}</Td></tr>)}</Table>
          <div className="mt-3 grid gap-2 sm:grid-cols-4">
            <Input placeholder="email" value={nu.email} onChange={(e) => setNu({ ...nu, email: e.target.value })} />
            <Input placeholder="password (12+)" type="password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} />
            <Select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })} options={["viewer", "trader", "admin"].map((r) => ({ value: r, label: r }))} />
            <Button onClick={() => run(async () => { await api("/auth/users", { method: "POST", body: nu }); setNu({ email: "", password: "", role: "viewer" }); users.reload(); }, "User created")}>Create</Button>
          </div>
          <p className="mt-2 text-[11px] text-ink-3">Session expires {fmtTime(new Date(Date.now() + 3600e3).toISOString(), tz, lang)} (60 min tokens).</p>
        </Card>}
      </div>
    </div>
  );
}
