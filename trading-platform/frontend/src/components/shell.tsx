"use client";
import {
  Activity, Bot, BrainCircuit, CandlestickChart, FlaskConical, Ghost, History, LayoutDashboard, LogOut, Menu,
  Newspaper, Radio, Settings, ShieldAlert, Vote, X, Zap,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEventRefresh, useEvents } from "@/lib/events";
import { cx } from "@/lib/format";
import { type Key, useI18n } from "@/lib/i18n";
import { KillSwitchButton } from "./killswitch";
import { MarketBackdrop } from "./market-backdrop";
import { SignalAlerts } from "./signal-alerts";
import { TickerTape } from "./ticker-tape";
import { Badge, DataModeBadge } from "./ui";

const NAV: { href: string; key: Key; icon: React.ComponentType<{ size?: number }> }[] = [
  { href: "/", key: "nav_dashboard", icon: LayoutDashboard },
  { href: "/markets", key: "nav_markets", icon: CandlestickChart },
  { href: "/agents", key: "nav_agents", icon: Bot },
  { href: "/signals", key: "nav_signals", icon: Zap },
  { href: "/consensus", key: "nav_consensus", icon: Vote },
  { href: "/intelligence", key: "nav_intel", icon: Newspaper },
  { href: "/trades", key: "nav_trades", icon: History },
  { href: "/shadow", key: "nav_shadow", icon: Ghost },
  { href: "/risk", key: "nav_risk", icon: ShieldAlert },
  { href: "/backtest", key: "nav_backtest", icon: FlaskConical },
  { href: "/learning", key: "nav_learning", icon: BrainCircuit },
  { href: "/settings", key: "nav_settings", icon: Settings },
];

export type SystemStatus = {
  trading_mode: string; data_mode: string; kill_switch: { active: boolean; reason?: string };
  integrations: Record<string, any>; market: any; worker: { enabled: boolean; heartbeat: Record<string, string> }; last_scan: any; watchlist: string[];
  execution?: { venue: string; mode: string };
};

export function Shell({ children }: { children: React.ReactNode }) {
  const { t, lang, setLang } = useI18n();
  const { user, loading, logout } = useAuth();
  const { connected } = useEvents();
  const path = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const status = useApi<SystemStatus>(user ? "/system/status" : null, 15000);
  useEventRefresh(["killswitch", "health", "execution.settings"], status.reload);

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => setOpen(false), [path]);
  if (!user) return <div className="flex h-screen items-center justify-center text-sm text-ink-3">{t("loading")}</div>;
  const s = status.data;

  const nav = (
    <nav className="flex flex-col gap-0.5">
      {NAV.map(({ href, key, icon: Icon }) => {
        const active = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <Link key={href} href={href} className={cx("flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
            active ? "bg-[var(--accent-soft)] text-ink shadow-[inset_2px_0_0_var(--accent)] rtl:shadow-[inset_-2px_0_0_var(--accent)]" : "text-ink-2 hover:bg-surface-2 hover:text-ink")}>
            <Icon size={16} /> <span>{t(key)}</span>
            {active && <span className="ms-auto h-1.5 w-1.5 rounded-full bg-accent" />}
          </Link>
        );
      })}
    </nav>
  );

  return (
    <div className="relative isolate flex min-h-screen">
      <MarketBackdrop />
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-e border-line bg-surface-0/70 p-3 backdrop-blur lg:flex">
        <Brand />
        <div className="mt-4 flex-1 overflow-y-auto">{nav}</div>
        <div className="mt-3 rounded-lg border border-line p-3 text-[11px] text-ink-3">
          <div className="flex items-center gap-1.5"><Activity size={12} /> {t("bestDecision")}</div>
        </div>
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 bg-black/60 lg:hidden" onClick={() => setOpen(false)}>
          <aside className="h-full w-64 border-e border-line bg-surface-0 p-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between"><Brand /><button aria-label="Close menu" onClick={() => setOpen(false)}><X size={18} /></button></div>
            <div className="mt-4">{nav}</div>
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="sticky top-0 z-30">
        <TickerTape />
        <header className="flex h-14 items-center gap-2 border-b border-line bg-bg/80 px-3 backdrop-blur sm:px-5">
          <button className="rounded-md p-1.5 text-ink-2 hover:bg-surface-2 lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu size={18} /></button>
          <div className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto">
            {s?.execution?.venue === "internal_paper" && <Badge tone={s?.trading_mode === "live" ? "bad" : "info"} title={t("simulatedFunds")}>{s?.trading_mode === "live" ? t("live") : t("paper")}</Badge>}
            <DataModeBadge mode={s?.data_mode} />
            {s?.execution && <Link href="/signals" className="shrink-0"><Badge tone={s.execution.venue === "signals" ? "gold" : s.execution.mode === "auto" ? "warn" : "info"} title={t("executionMode")}>
              {s.execution.venue === "signals" ? t("signalsBadge") : <>{s.execution.venue === "mt5" ? "MT5 DEMO" : t("paper")} · {s.execution.mode === "auto" ? t("auto") : t("manual")}</>}</Badge></Link>}
            <Badge tone={connected ? "good" : "muted"}><Radio size={11} /> {connected ? "WS" : "WS off"}</Badge>
            {s && !s.worker.enabled && <Badge tone="warn" title="Background worker disabled">worker off</Badge>}
          </div>
          <SignalAlerts />
          <KillSwitchButton active={!!s?.kill_switch?.active} onChange={status.reload} />
          <button onClick={() => setLang(lang === "en" ? "ar" : "en")} className="h-9 rounded-lg border border-line px-2.5 text-xs font-semibold text-ink-2 hover:bg-surface-2" aria-label={t("language")}>
            {lang === "en" ? "العربية" : "EN"}
          </button>
          <div className="hidden items-center gap-2 sm:flex">
            <span className="max-w-40 truncate text-xs text-ink-3" title={user.email}>{user.email} · {user.role}</span>
            <button onClick={logout} className="rounded-md p-1.5 text-ink-3 hover:bg-surface-2 hover:text-ink" aria-label={t("logout")}><LogOut size={16} /></button>
          </div>
        </header>
        </div>
        {s?.kill_switch?.active && (
          <div className="border-b border-[color:var(--critical)]/40 bg-[var(--critical-soft)] px-5 py-2 text-xs text-[#ffb0b1]">
            <ShieldAlert size={13} className="me-1 inline" /> {t("killActive")}: {s.kill_switch.reason}
          </div>
        )}
        {s?.data_mode === "SIMULATED" && (
          <div className="border-b border-[color:var(--warning)]/30 bg-[var(--warning-soft)] px-5 py-1.5 text-[11px] text-warn">
            SIMULATED market data (synthetic prices for development). Nothing shown reflects real markets.
          </div>
        )}
        <main className="mx-auto w-full max-w-[1600px] flex-1 p-3 sm:p-5">{children}</main>
      </div>
    </div>
  );
}

export function VxMark({ size = 32 }: { size?: number }) {
  return (
    <div style={{ width: size, height: size }} className="relative flex shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#ffe08a] via-[#f5b301] to-[#a87400] shadow-[0_6px_22px_rgba(245,179,1,0.45)]">
      <span className="font-black tracking-tighter text-black" style={{ fontSize: size * 0.42 }}>VX</span>
    </div>
  );
}

function Brand() {
  const { t } = useI18n();
  return (
    <div className="flex items-center gap-2.5 px-1">
      <VxMark />
      <div className="leading-tight">
        <div className="text-sm font-black tracking-widest"><span className="text-gold">VX</span> TRADING</div>
        <div className="text-[10px] text-ink-3">{t("tagline")}</div>
      </div>
    </div>
  );
}
