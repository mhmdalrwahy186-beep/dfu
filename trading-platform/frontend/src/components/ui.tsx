"use client";
import { AlertTriangle, CheckCircle2, CircleDashed, CircleSlash, Loader2, MinusCircle, WifiOff, XCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect } from "react";
import { cx } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export function Card({ title, actions, children, className, subtitle }: {
  title?: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return (
    <section className={cx("glass glow-edge rounded-xl p-4 shadow-[0_1px_0_rgba(255,255,255,0.03)_inset,0_10px_30px_rgba(0,0,0,0.45)]", className)}>
      {(title || actions) && (
        <header className="mb-3 flex items-start justify-between gap-3">
          <div className="min-w-0">
            {title && <h2 className="flex items-center gap-2 truncate text-[13px] font-semibold tracking-wider text-ink-2 uppercase"><span className="h-3 w-0.5 rounded bg-accent shadow-[0_0_8px_var(--accent-glow)]" />{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-ink-3">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, tone, icon }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: "good" | "bad" | "warn"; icon?: React.ReactNode }) {
  return (
    <div className="glass glow-edge rounded-xl px-4 py-3">
      <div className="flex items-center justify-between text-[11px] font-medium tracking-wide text-ink-3 uppercase">
        <span>{label}</span>{icon}
      </div>
      <div className={cx("num mt-1.5 text-xl font-semibold", tone === "good" && "text-good", tone === "bad" && "text-bad", tone === "warn" && "text-warn")}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-ink-3">{sub}</div>}
    </div>
  );
}

export function Button({ children, variant = "default", size = "md", className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "default" | "primary" | "danger" | "ghost"; size?: "sm" | "md";
}) {
  return (
    <button
      {...p}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        variant === "default" && "border border-line bg-surface-2 text-ink hover:bg-surface-3",
        variant === "primary" && "bg-gradient-to-b from-[#ffd75e] to-[#f5b301] font-semibold text-black shadow-[0_6px_20px_rgba(245,179,1,0.3)] hover:brightness-110",
        variant === "danger" && "bg-bad text-white hover:brightness-110",
        variant === "ghost" && "text-ink-2 hover:bg-surface-2 hover:text-ink",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Input(p: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...p} className={cx("h-9 w-full rounded-lg border border-line bg-surface-0 px-3 text-sm text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none", p.className)} />;
}

export function Select({ options, ...p }: React.SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  return (
    <select {...p} className={cx("h-9 rounded-lg border border-line bg-surface-0 px-2.5 text-sm text-ink focus:border-accent focus:outline-none", p.className)}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-ink-3">{hint}</span>}
    </label>
  );
}

const TONES: Record<string, string> = {
  good: "bg-[var(--good-soft)] text-good border-[color:var(--good)]/30",
  bad: "bg-[var(--critical-soft)] text-[#ff7a7b] border-[color:var(--critical)]/30",
  warn: "bg-[var(--warning-soft)] text-warn border-[color:var(--warning)]/30",
  info: "bg-[var(--accent-soft)] text-accent-2 border-[color:var(--accent)]/30",
  muted: "bg-surface-2 text-ink-2 border-line",
  gold: "bg-[var(--accent)] text-black border-[color:var(--accent)]",
};

export function Badge({ tone = "muted", children, className, title }: { tone?: keyof typeof TONES; children: React.ReactNode; className?: string; title?: string }) {
  return <span title={title} className={cx("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-semibold tracking-wide whitespace-nowrap", TONES[tone], className)}>{children}</span>;
}

/** Data provenance badge: LIVE / DELAYED / HISTORICAL / SIMULATED / UNAVAILABLE. */
export function DataModeBadge({ mode }: { mode?: string | null }) {
  const m = mode ?? "UNAVAILABLE";
  const tone = m === "LIVE" ? "good" : m === "SIMULATED" ? "warn" : m === "UNAVAILABLE" ? "bad" : "info";
  return <Badge tone={tone} title="Data provenance">{m === "LIVE" ? "● " : ""}{m} DATA</Badge>;
}

/** Status semantics: color is always paired with an icon and a label. */
export function StatusPill({ status }: { status?: string | null }) {
  const { t } = useI18n();
  const s = (status ?? "waiting").toLowerCase();
  const map: Record<string, [keyof typeof TONES, React.ReactNode, string]> = {
    approved: ["good", <CheckCircle2 key="i" size={12} />, t("approved")], approve: ["good", <CheckCircle2 key="i" size={12} />, t("approved")],
    trade: ["good", <CheckCircle2 key="i" size={12} />, t("trade")],
    rejected: ["bad", <XCircle key="i" size={12} />, t("rejected")], reject: ["bad", <XCircle key="i" size={12} />, t("rejected")],
    no_trade: ["bad", <XCircle key="i" size={12} />, t("noTrade")],
    error: ["bad", <AlertTriangle key="i" size={12} />, t("errorState")],
    analyzing: ["info", <Loader2 key="i" size={12} className="animate-spin" />, t("analyzing")],
    waiting: ["muted", <CircleDashed key="i" size={12} />, t("waiting")], abstain: ["warn", <MinusCircle key="i" size={12} />, "ABSTAIN"],
    offline: ["muted", <WifiOff key="i" size={12} />, t("offline")],
    not_applicable: ["muted", <CircleSlash key="i" size={12} />, t("notApplicable")],
  };
  const [tone, icon, label] = map[s] ?? ["muted", <CircleDashed key="i" size={12} />, s.toUpperCase()];
  return <Badge tone={tone}>{icon}{label}</Badge>;
}

export function Empty({ children }: { children?: React.ReactNode }) {
  const { t } = useI18n();
  return <div className="rounded-lg border border-dashed border-line px-4 py-8 text-center text-sm text-ink-3">{children ?? t("noData")}</div>;
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <div role="alert" className="flex items-start gap-2 rounded-lg border border-[color:var(--critical)]/30 bg-[var(--critical-soft)] px-3 py-2 text-xs text-[#ff9c9d]"><AlertTriangle size={14} className="mt-0.5 shrink-0" /><span className="break-words">{error}</span></div>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-md bg-surface-2", className)} />;
}

export function Table({ head, children, className }: { head: React.ReactNode[]; children: React.ReactNode; className?: string }) {
  return (
    <div className={cx("overflow-x-auto rounded-lg border border-line", className)}>
      <table className="w-full text-sm">
        <thead className="bg-surface-0 text-[11px] tracking-wide text-ink-3 uppercase">
          <tr>{head.map((h, i) => <th key={i} className="px-3 py-2 text-start font-medium whitespace-nowrap">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

export function Td({ children, className, mono }: { children: React.ReactNode; className?: string; mono?: boolean }) {
  return <td className={cx("px-3 py-2 align-top whitespace-nowrap", mono && "num", className)}>{children}</td>;
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    if (open) window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4 pt-[8vh] backdrop-blur-sm"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
          <motion.div role="dialog" aria-modal="true" aria-label={title} onMouseDown={(e) => e.stopPropagation()}
            initial={{ y: 16, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 16, opacity: 0 }}
            className={cx("glass w-full rounded-2xl p-5", wide ? "max-w-4xl" : "max-w-lg")}>
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-base font-semibold">{title}</h3>
              <button onClick={onClose} aria-label="Close" className="rounded-md p-1 text-ink-3 hover:bg-surface-2 hover:text-ink"><XCircle size={18} /></button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { value: string; label: string }[]; value: string; onChange: (v: string) => void }) {
  return (
    <div role="tablist" className="inline-flex rounded-lg border border-line bg-surface-0 p-0.5">
      {tabs.map((t) => (
        <button key={t.value} role="tab" aria-selected={value === t.value} onClick={() => onChange(t.value)}
          className={cx("rounded-md px-3 py-1.5 text-xs font-medium transition-colors", value === t.value ? "bg-surface-3 text-ink" : "text-ink-3 hover:text-ink")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-3">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Pnl({ v, suffix = "" }: { v: number | null | undefined; suffix?: string }) {
  if (v === null || v === undefined) return <span className="text-ink-3">—</span>;
  const tone = v > 0 ? "text-good" : v < 0 ? "text-[#ff7a7b]" : "text-ink-2";
  return <span className={cx("num", tone)}>{v > 0 ? "+" : ""}{v.toFixed(Math.abs(v) < 1 ? 4 : 2)}{suffix}</span>;
}
