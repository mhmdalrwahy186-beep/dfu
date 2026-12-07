import { useState } from "react";
import { Button, Card, ErrorBox, Field, KV, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { fmtNum } from "../lib/format";

export default function RiskCalculator() {
  const { t } = useI18n();
  const [f, setF] = useState({ balance: 10000, risk_pct: 0.5, entry: 0, stop_loss: 0, take_profit: 0, spread: 0.3, contract_size: 100, commission_per_lot: 7 });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const num = (k: keyof typeof f) => (
    <input className="input num" type="number" step="any" value={f[k] || ""} onChange={(e) => setF({ ...f, [k]: parseFloat(e.target.value) || 0 })} />
  );
  const calc = async () => {
    setErr(null);
    try {
      setRes(await api("/api/risk/calculate", { method: "POST", body: { ...f, take_profit: f.take_profit || null } }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.risk")} subtitle="Position size so that a stop-out (including spread, slippage and commission) loses at most the chosen % of the account. Verify contract size with your broker." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Account balance">{num("balance")}</Field>
            <Field label="Risk per trade (%)">{num("risk_pct")}</Field>
            <Field label={t("entry")}>{num("entry")}</Field>
            <Field label={t("stopLoss")}>{num("stop_loss")}</Field>
            <Field label="Take profit (optional)">{num("take_profit")}</Field>
            <Field label={t("spread")}>{num("spread")}</Field>
            <Field label="Contract size (oz per lot)">{num("contract_size")}</Field>
            <Field label="Commission per lot (round turn)">{num("commission_per_lot")}</Field>
          </div>
          <div className="mt-4"><Button variant="gold" onClick={calc}>Calculate</Button></div>
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
        </Card>
        <Card title="Result">
          {res ? (
            <>
              <KV rows={[
                ["Position size", <b className="num gold-text text-lg">{res.lots} lots</b>],
                ["Risk budget", <span className="num">{fmtNum(res.risk_amount)}</span>],
                ["Actual risk at stop", <span className="num">{fmtNum(res.actual_risk)} ({res.actual_risk_pct}%)</span>],
                ["Loss per oz incl. costs", <span className="num">{fmtNum(res.per_oz_loss, 3)}</span>],
                ...(res.rr_gross ? [["R:R gross / net", <span className="num">{res.rr_gross} / {res.rr_net}</span>] as [string, any]] : []),
              ]} />
              {res.warning && <p className="mt-3 rounded-lg bg-amber-500/10 p-2 text-sm text-amber-500">{res.warning}</p>}
            </>
          ) : <p className="muted text-sm">Enter values and calculate.</p>}
        </Card>
      </div>
    </div>
  );
}
