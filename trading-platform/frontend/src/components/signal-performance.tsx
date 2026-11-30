"use client";
import { EquityChart } from "./charts";
import { Stat, Table, Td } from "./ui";
import { fmtNum } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Row = { key: string; n: number; wins: number; r: number };
export type Perf = {
  start_balance: number; balance: number; return_pct: number; profit_factor: number | null; profit_factor_infinite: boolean;
  max_drawdown_pct: number; max_drawdown_r: number; net_r: number; risk_pct: number;
  cost_model: { spread_pct: number; slippage_pct_each_side: number };
  curve: { t: string; balance: number; r: number }[]; by_asset: Row[]; by_strategy: Row[]; monthly: Row[];
};

function Breakdown({ rows, title }: { rows: Row[]; title: string }) {
  const { lang } = useI18n();
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold text-ink-3">{title}</h4>
      <Table head={["", "#", "✓", "R"]}>
        {rows.slice(0, 8).map((x) => (
          <tr key={x.key}>
            <Td className="text-xs">{x.key}</Td><Td mono>{x.n}</Td><Td mono>{x.wins}</Td>
            <Td mono className={x.r > 0 ? "text-good" : x.r < 0 ? "text-bad" : ""}>{x.r > 0 ? "+" : ""}{fmtNum(x.r, 2, lang)}</Td>
          </tr>
        ))}
      </Table>
    </div>
  );
}

/** Cost-adjusted, HYPOTHETICAL performance of notified signals (not executed trades). */
export function PerformanceBlock({ pf }: { pf: Perf }) {
  const { t, lang } = useI18n();
  const pfText = pf.profit_factor_infinite ? "∞" : pf.profit_factor === null ? "—" : fmtNum(pf.profit_factor, 2, lang);
  return (
    <div className="mt-4 space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label={t("profitFactor")} value={pfText} />
        <Stat label={t("maxDrawdown")} value={`${fmtNum(pf.max_drawdown_pct, 2, lang)}%`} tone={pf.max_drawdown_pct > 3 ? "warn" : undefined} />
        <Stat label={t("simBalance")} value={`$${fmtNum(pf.balance, 2, lang)}`}
          sub={`${pf.return_pct > 0 ? "+" : ""}${fmtNum(pf.return_pct, 2, lang)}% · ${t("riskEach")} ${pf.risk_pct}%`}
          tone={pf.return_pct > 0 ? "good" : pf.return_pct < 0 ? "bad" : undefined} />
        <Stat label={t("netR")} value={`${pf.net_r > 0 ? "+" : ""}${fmtNum(pf.net_r, 2, lang)}R`} sub={t("afterCosts")} />
      </div>
      {pf.curve.length > 1 && <EquityChart data={pf.curve.map((c) => ({ t: c.t, equity: c.balance }))} baseline={pf.start_balance} height={180} />}
      <div className="grid gap-4 lg:grid-cols-3">
        <Breakdown rows={pf.by_asset} title={t("byAsset")} />
        <Breakdown rows={pf.by_strategy} title={t("byStrategy")} />
        <Breakdown rows={pf.monthly} title={t("byMonth")} />
      </div>
      <p className="text-[11px] text-ink-3">
        {t("costNote")} (spread {pf.cost_model.spread_pct}% + slippage {pf.cost_model.slippage_pct_each_side}% ×2)
      </p>
    </div>
  );
}
