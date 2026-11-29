"use client";
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const axis = { stroke: "var(--text-muted)", fontSize: 11, tickLine: false, axisLine: false } as const;
const tip = { contentStyle: { background: "var(--surface-2)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--text-primary)" },
  labelStyle: { color: "var(--text-secondary)" }, cursor: { stroke: "var(--border-strong)" } };

function short(t: string) {
  const d = new Date(t);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

/** Single-series equity curve (title names the series; no legend needed). */
export function EquityChart({ data, height = 220, baseline }: { data: { t: string; equity: number }[]; height?: number; baseline?: number }) {
  if (!data.length) return null;
  return (
    <div dir="ltr" style={{ height }}>
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="t" tickFormatter={short} minTickGap={40} {...axis} />
          <YAxis domain={["auto", "auto"]} width={64} tickFormatter={(v) => Number(v).toFixed(0)} {...axis} />
          <Tooltip {...tip} labelFormatter={(l) => new Date(l as string).toLocaleString()} formatter={(v) => [Number(v).toFixed(2), "Equity"]} />
          {baseline !== undefined && <Line dataKey={() => baseline} stroke="var(--text-muted)" strokeDasharray="4 4" dot={false} strokeWidth={1} isAnimationActive={false} />}
          <Line dataKey="equity" stroke="var(--series-1)" strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: "var(--surface-1)", strokeWidth: 2 }} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function DrawdownChart({ data, height = 140 }: { data: { t: string; drawdown_pct: number }[]; height?: number }) {
  if (!data.length) return null;
  return (
    <div dir="ltr" style={{ height }}>
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="t" tickFormatter={short} minTickGap={40} {...axis} />
          <YAxis width={64} tickFormatter={(v) => `${Number(v).toFixed(1)}%`} {...axis} />
          <Tooltip {...tip} labelFormatter={(l) => new Date(l as string).toLocaleString()} formatter={(v) => [`${Number(v).toFixed(2)}%`, "Drawdown"]} />
          <Area dataKey="drawdown_pct" stroke="var(--critical)" fill="var(--critical)" fillOpacity={0.18} strokeWidth={2} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Approve / reject / other tally bar with 2px gaps; counts are labelled in text, not color alone. */
export function VoteBar({ approved, rejected, other, required }: { approved: number; rejected: number; other: number; required: number }) {
  const total = Math.max(required, 1);
  const seg = (n: number, c: string, label: string) => n > 0 && (
    <div title={`${label}: ${n}`} style={{ width: `${(n / total) * 100}%`, background: c }} className="h-full first:rounded-s last:rounded-e" />
  );
  const pending = Math.max(0, required - approved - rejected - other);
  return (
    <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded bg-surface-0" role="img" aria-label={`${approved} approved, ${rejected} rejected, ${other} other of ${required}`}>
      {seg(approved, "var(--good)", "approved")}{seg(rejected, "var(--critical)", "rejected")}{seg(other, "var(--warning)", "abstain/error")}{seg(pending, "var(--surface-3)", "pending")}
    </div>
  );
}
