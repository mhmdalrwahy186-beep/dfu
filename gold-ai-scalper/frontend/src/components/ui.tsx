import type { ReactNode } from "react";
import { useI18n } from "../lib/i18n";
import { statusTone } from "../lib/format";

export function Card({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`surface rounded-xl p-4 ${className}`}>
      {(title || actions) && (
        <header className="mb-3 flex items-center justify-between gap-2">
          {title && <h2 className="text-sm font-semibold tracking-wide gold-text uppercase">{title}</h2>}
          {actions && <div className="flex gap-2">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold sm:text-2xl">{title}</h1>
        {subtitle && <p className="muted mt-1 text-sm">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "up" | "down" | "gold" }) {
  const cls = tone === "up" ? "up" : tone === "down" ? "down" : tone === "gold" ? "gold-text" : "";
  return (
    <div className="surface rounded-xl p-3">
      <div className="muted text-xs">{label}</div>
      <div className={`num mt-1 text-lg font-semibold ${cls}`}>{value}</div>
      {sub && <div className="muted mt-0.5 text-xs">{sub}</div>}
    </div>
  );
}

const TONES = {
  gold: "bg-[color:var(--color-gold-500)]/15 text-[color:var(--color-gold-400)] border-[color:var(--color-gold-500)]/40",
  green: "bg-green-500/15 text-green-500 border-green-500/40",
  red: "bg-red-500/15 text-red-500 border-red-500/40",
  blue: "bg-sky-500/15 text-sky-400 border-sky-500/40",
  gray: "bg-zinc-500/15 muted border-zinc-500/40",
  amber: "bg-amber-500/15 text-amber-500 border-amber-500/40",
};
export type Tone = keyof typeof TONES;

export function Badge({ tone = "gray", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return <span title={title} className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</span>;
}

export function DataClassBadge({ dc }: { dc?: string | null }) {
  const { t } = useI18n();
  const c = dc || "unavailable";
  const tone: Tone = c === "live" ? "green" : c === "delayed" ? "amber" : c === "historical" ? "blue" : c === "simulated" ? "red" : "gray";
  return <Badge tone={tone} title="Data quality label">{c === "live" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-green-500" />}{t(`dc.${c}`)}</Badge>;
}

export function StatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  return <Badge tone={statusTone(status)}>{t(`st.${status}`)}</Badge>;
}

export function DirectionBadge({ d }: { d: string }) {
  return <Badge tone={d === "BUY" ? "green" : d === "SELL" ? "red" : "gray"}>{d}</Badge>;
}

export function SentimentBadge({ s }: { s: string }) {
  const { t } = useI18n();
  const tone: Tone = s === "bullish" ? "green" : s === "bearish" ? "red" : s === "high_volatility_risk" ? "amber" : "gray";
  return <Badge tone={tone}>{t(`sent.${s}`)}</Badge>;
}

export function ScoreBar({ score, max = 100 }: { score: number; max?: number }) {
  const pct = Math.max(0, Math.min(100, (score / max) * 100));
  const color = score >= 90 ? "bg-green-500" : score >= 85 ? "bg-[color:var(--color-gold-500)]" : score >= 70 ? "bg-amber-500" : "bg-zinc-500";
  return (
    <div className="flex items-center gap-2">
      <div className="surface-2 h-2 w-24 overflow-hidden rounded-full"><div className={`h-full ${color}`} style={{ width: `${pct}%` }} /></div>
      <span className="num text-xs">{score.toFixed(0)}</span>
    </div>
  );
}

export function Button({ children, onClick, variant = "default", disabled, type = "button", small }: {
  children: ReactNode; onClick?: () => void; variant?: "default" | "gold" | "danger" | "ghost"; disabled?: boolean; type?: "button" | "submit"; small?: boolean;
}) {
  const v = {
    default: "surface-2 border border-theme hover:border-[color:var(--color-gold-500)]",
    gold: "bg-[color:var(--color-gold-500)] text-black hover:bg-[color:var(--color-gold-400)] font-semibold",
    danger: "bg-red-600 text-white hover:bg-red-500 font-semibold",
    ghost: "hover:bg-[color:var(--surface-2)]",
  }[variant];
  return (
    <button type={type} disabled={disabled} onClick={onClick}
      className={`${v} ${small ? "px-2 py-1 text-xs" : "px-3 py-1.5 text-sm"} rounded-lg transition disabled:cursor-not-allowed disabled:opacity-50`}>
      {children}
    </button>
  );
}

export function Loading() {
  const { t } = useI18n();
  return <div className="muted animate-pulse p-6 text-center text-sm">{t("loading")}</div>;
}

export function ErrorBox({ error, onRetry }: { error: string; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-400">
      <div className="font-medium">{t("error")}</div>
      <div className="mt-1 break-words opacity-90">{error}</div>
      {onRetry && <button className="mt-2 underline" onClick={onRetry}>{t("retry")}</button>}
    </div>
  );
}

export function Empty({ children }: { children?: ReactNode }) {
  const { t } = useI18n();
  return <div className="muted p-6 text-center text-sm">{children ?? t("empty")}</div>;
}

export function Async<T>({ state, children }: { state: { data: T | null; error: string | null; loading: boolean; reload: () => void }; children: (d: T) => ReactNode }) {
  if (state.loading && !state.data) return <Loading />;
  if (state.error && !state.data) return <ErrorBox error={state.error} onRetry={state.reload} />;
  if (!state.data) return <Empty />;
  return <>{children(state.data)}</>;
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="muted">{k}</dt>
          <dd className="break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="muted mb-1 block text-xs">{label}</span>
      {children}
      {hint && <span className="muted mt-1 block text-xs">{hint}</span>}
    </label>
  );
}

export function Disclaimer() {
  const { t } = useI18n();
  return <p className="muted mt-8 border-t border-theme pt-4 text-xs leading-relaxed">{t("disclaimer")}</p>;
}
