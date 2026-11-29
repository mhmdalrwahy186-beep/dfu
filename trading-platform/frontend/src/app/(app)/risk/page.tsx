"use client";
import { useEffect, useState } from "react";
import { KillSwitchButton } from "@/components/killswitch";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Stat, Table, Td } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEventRefresh } from "@/lib/events";
import { fmtNum, fmtPct, fmtTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const FIELDS: [string, string, string][] = [
  ["risk_per_trade_pct", "Max risk per trade (% equity)", "0.05"], ["max_daily_loss_pct", "Max daily loss (%)", "0.1"], ["max_drawdown_pct", "Max total drawdown (%)", "0.5"],
  ["min_reward_risk", "Min reward:risk after costs", "0.1"], ["max_positions", "Max simultaneous positions", "1"], ["max_portfolio_exposure_pct", "Max portfolio exposure (%)", "5"],
  ["max_position_pct", "Max single position (% equity)", "1"], ["max_correlated_positions", "Max correlated positions", "1"], ["correlation_threshold", "Correlation threshold", "0.05"],
  ["taker_fee_pct", "Taker fee (%)", "0.01"], ["max_spread_pct", "Max spread (%)", "0.01"], ["max_slippage_pct", "Max slippage (%)", "0.01"],
];

export default function Risk() {
  const { t, tz, lang } = useI18n();
  const { can } = useAuth();
  const { data, error, reload } = useApi<any>("/risk", 15000);
  const [form, setForm] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEventRefresh(["killswitch", "position"], reload);
  useEffect(() => { if (data && !Object.keys(form).length) setForm(Object.fromEntries(FIELDS.map(([k]) => [k, String(data.config[k])]))); }, [data, form]);

  const save = async () => {
    setErr(null); setMsg(null);
    try { await api("/risk/config", { method: "PUT", body: Object.fromEntries(Object.entries(form).map(([k, v]) => [k, Number(v)])) }); setMsg("Saved"); reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  const c = data?.config, p = data?.portfolio;
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav_risk")} subtitle={data?.disclaimer} />
      <ErrorNote error={error} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Daily P&L vs limit" value={fmtPct(p?.daily_pnl_pct)} sub={c ? `limit −${c.max_daily_loss_pct}%` : ""} tone={p && c && p.daily_pnl_pct <= -c.max_daily_loss_pct * 0.75 ? "bad" : undefined} />
        <Stat label="Drawdown vs limit" value={fmtPct(p?.current_drawdown_pct, 2, false)} sub={c ? `limit ${c.max_drawdown_pct}%` : ""} />
        <Stat label="Open risk at stops" value={fmtPct(data?.open_risk_pct, 3, false)} sub={fmtNum(data?.open_risk, 4, lang)} />
        <Stat label={t("exposure")} value={fmtPct(p?.exposure_pct, 1, false)} sub={c ? `max ${c.max_portfolio_exposure_pct}%` : ""} />
        <Stat label={t("openPositions")} value={data?.limits_usage?.positions ?? "—"} />
        <Stat label="Leverage / borrowing" value="1× · off" sub="permanently disabled" tone="good" />
      </div>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title={t("riskSettings")} subtitle="Values are only accepted within hard-coded safe bounds." className="xl:col-span-2">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {FIELDS.map(([k, label, step]) => {
              const b = data?.bounds?.[k];
              return <Field key={k} label={label} hint={b ? `allowed ${b[0]} – ${b[1]}` : undefined}>
                <Input type="number" step={step} value={form[k] ?? ""} disabled={!can("admin")} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></Field>;
            })}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-ink-3">
            <Badge tone={c?.allow_short ? "warn" : "muted"}>short selling {c?.allow_short ? "enabled (paper)" : "disabled"}</Badge>
            <Badge tone="good">no martingale · no grid · no averaging down · no position doubling</Badge>
          </div>
          <ErrorNote error={err} />{msg && <p className="mt-2 text-xs text-good">{msg}</p>}
          {can("admin") && <div className="mt-3 flex justify-end"><Button variant="primary" onClick={save}>{t("save")}</Button></div>}
        </Card>
        <Card title={t("emergency")}>
          <p className="mb-3 text-sm text-ink-2">The kill switch halts new positions, cancels pending entries, preserves protective orders and requires explicit admin authorization to resume. It also activates automatically on daily-loss/drawdown breaches, reconciliation failures, unexpected orders, stale data with open positions, or failing veto agents.</p>
          <KillSwitchButton active={!!data?.kill_switch?.active} onChange={reload} />
          {data?.kill_switch?.active && <p className="mt-2 text-xs text-[#ff9c9d]">Active since {fmtTime(data.kill_switch.activated_at, tz, lang)}: {data.kill_switch.reason}</p>}
          {data?.kill_switch?.last_resumed_at && <p className="mt-2 text-[11px] text-ink-3">Last resumed {fmtTime(data.kill_switch.last_resumed_at, tz, lang)}</p>}
          <div className="mt-4"><div className="mb-1 text-xs font-semibold text-ink-2">{t("correlations")}</div>
            {!data || !Object.keys(data.correlations).length ? <p className="text-xs text-ink-3">Shown when two or more positions are open.</p> :
              Object.entries(data.correlations).map(([k, v]: any) => <div key={k} className="flex justify-between text-xs"><span>{k}</span><span className={`num ${v >= (c?.correlation_threshold ?? 0.8) ? "text-warn" : ""}`}>{v.toFixed(2)}</span></div>)}
          </div>
        </Card>
      </div>
      <Card title={t("riskEvents")}>
        {!data?.events?.length ? <Empty /> : (
          <Table head={[t("time"), "Type", "Severity", "Message"]}>
            {data.events.map((e: any) => <tr key={e.id}><Td className="text-xs">{fmtTime(e.created_at, tz, lang)}</Td><Td>{e.event_type}</Td>
              <Td><Badge tone={e.severity === "critical" ? "bad" : e.severity === "warning" ? "warn" : "muted"}>{e.severity}</Badge></Td><Td className="text-xs whitespace-normal">{e.message}</Td></tr>)}
          </Table>
        )}
      </Card>
    </div>
  );
}
