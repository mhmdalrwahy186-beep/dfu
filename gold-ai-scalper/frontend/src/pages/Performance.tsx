import { useState } from "react";
import { Breakdown, EquityCurve, MetricsGrid } from "../components/Metrics";
import { Async, Badge, Card, PageHeader } from "../components/ui";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";

export default function Performance() {
  const { t } = useI18n();
  const [days, setDays] = useState(30);
  const st = useApi<any>(`/api/performance?days=${days}`, 60000);
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.performance")} subtitle="Results of signals produced by the live engine, after estimated costs. Backtest and paper-trading results are on their own pages and never mixed in."
        actions={<select className="input w-auto" value={days} onChange={(e) => setDays(+e.target.value)}>{[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} days</option>)}</select>} />
      <Async state={st}>{(d) => (
        <>
          <div className="flex gap-2"><Badge tone="amber">{d.label}</Badge><Badge>{d.signals} signals</Badge></div>
          <Card><MetricsGrid m={d.metrics} /><EquityCurve points={d.metrics.equity_curve} /></Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="By strategy"><Breakdown rows={d.metrics.by_strategy} keyName="strategy" label={t("strategy")} /></Card>
            <Card title="By session"><Breakdown rows={d.metrics.by_session} keyName="session" label={t("session")} /></Card>
            <Card title="By direction"><Breakdown rows={d.metrics.by_direction} keyName="direction" label={t("direction")} /></Card>
          </div>
          <p className="muted text-xs">{d.separation} Past performance does not guarantee future results.</p>
        </>
      )}</Async>
    </div>
  );
}
