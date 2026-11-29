"use client";
import { Copy, KeyRound } from "lucide-react";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtNum } from "@/lib/format";
import { Badge, Button, Card, ErrorNote, Table, Td } from "./ui";

/** MT5 connection: bridge status, one-time bridge token, recent bridge commands, setup steps. */
export function MT5Setup() {
  const { can } = useAuth();
  const st = useApi<any>("/mt5/status", 10000);
  const [token, setToken] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const create = async () => {
    setErr(null);
    try { setToken((await api<any>("/mt5/token", { method: "POST" })).token); st.reload(); } catch (e) { setErr((e as Error).message); }
  };
  const d = st.data;
  return (
    <Card title="MetaTrader 5 (MT5)" subtitle="Connect your MT5 terminal on Windows through the VX bridge. Demo accounts only."
      actions={d && <Badge tone={d.online ? "good" : "bad"}>{d.online ? "bridge online" : "bridge offline"}</Badge>}>
      <ol className="list-decimal space-y-1 ps-5 text-xs text-ink-2">
        <li>Server: set <code className="num">MARKET_DATA_PROVIDER=mt5</code> and <code className="num">WATCHLIST=XAUUSD</code>, then restart. {d && (d.provider_is_mt5 ? <Badge tone="good">done</Badge> : <Badge tone="warn">not yet</Badge>)}</li>
        <li>Create a bridge token below and copy it (it is shown only once). {d?.token_configured && <Badge tone="good">token exists</Badge>}</li>
        <li>On your Windows PC: install Python, then in the <code className="num">mt5-bridge</code> folder run <code className="num">pip install -r requirements.txt</code>.</li>
        <li>Copy <code className="num">aegis_bridge.ini.example</code> to <code className="num">aegis_bridge.ini</code>, set <code className="num">AEGIS_URL</code> and <code className="num">AEGIS_BRIDGE_TOKEN</code>. If your broker names gold differently use e.g. <code className="num">SYMBOLS = XAUUSD=XAUUSDm</code>.</li>
        <li>Open MT5, log in to your <b>demo</b> account, enable <b>Algo Trading</b>, then double-click <code className="num">start_bridge.bat</code>.</li>
      </ol>
      {can("admin") && <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button onClick={create}><KeyRound size={14} /> {d?.token_configured ? "Create new token (revokes old)" : "Create bridge token"}</Button>
        {token && <span className="flex items-center gap-2 rounded-lg bg-surface-0 px-2 py-1"><code className="num text-xs break-all">{token}</code>
          <button aria-label="Copy" onClick={() => navigator.clipboard?.writeText(token)} className="text-ink-3 hover:text-ink"><Copy size={13} /></button></span>}
      </div>}
      <ErrorNote error={err} />
      {d?.account && (
        <div className="mt-4 grid gap-3 text-xs sm:grid-cols-2">
          <dl className="grid grid-cols-2 gap-y-1">
            <dt className="text-ink-3">Account</dt><dd><Badge tone={d.account.mode === "DEMO" ? "good" : "bad"}>{d.account.mode}</Badge> <span className="num">{d.account.login}</span></dd>
            <dt className="text-ink-3">Server</dt><dd>{d.account.server}</dd>
            <dt className="text-ink-3">Balance / equity</dt><dd className="num" dir="ltr">{fmtNum(d.account.balance, 2)} / {fmtNum(d.account.equity, 2)} {d.account.currency}</dd>
            <dt className="text-ink-3">Leverage</dt><dd className="num" dir="ltr">1:{d.account.leverage} · VX uses no leverage</dd>
            <dt className="text-ink-3">Server time</dt><dd className="num" dir="ltr">UTC{d.utc_offset_seconds !== null ? `${d.utc_offset_seconds >= 0 ? "+" : ""}${d.utc_offset_seconds / 3600}h` : " ?"}</dd>
            <dt className="text-ink-3">Last update</dt><dd className="num">{d.last_seen ? `${ago(d.last_seen)} ago` : "—"}</dd>
          </dl>
          <div>
            {Object.entries(d.symbols ?? {}).map(([k, v]: any) => (
              <div key={k} className="mb-1 rounded-md bg-surface-0 px-2 py-1"><b>{k}</b> → {v.broker_symbol} · contract {v.contract_size} · min {v.volume_min} lot · step {v.volume_step} · {v.currency_profit} · tick {v.tick_age_s !== null ? `${Math.round(v.tick_age_s)}s` : "—"}</div>
            ))}
            {Object.keys(d.rejected_series ?? {}).length > 0 && <p className="text-[#ff9c9d]">Rejected data: {JSON.stringify(d.rejected_series)}</p>}
          </div>
        </div>
      )}
      {d?.commands?.length > 0 && (
        <div className="mt-4"><div className="mb-1 text-xs font-semibold text-ink-2">Recent bridge orders</div>
          <Table head={["Kind", "Symbol", "Side", "Lots", "Status", "Result"]}>
            {d.commands.map((c: any) => <tr key={c.id}><Td>{c.kind}</Td><Td>{c.symbol}</Td><Td>{c.side}</Td><Td mono>{c.volume}</Td>
              <Td><Badge tone={c.status === "done" ? "good" : ["failed", "expired", "cancelled"].includes(c.status) ? "bad" : "info"}>{c.status}</Badge></Td>
              <Td className="max-w-xs truncate text-xs">{c.result?.message ?? ""}</Td></tr>)}
          </Table>
        </div>
      )}
    </Card>
  );
}
