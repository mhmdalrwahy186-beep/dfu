import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router";
import { useAuth } from "../lib/auth";
import { useApi, useLiveTick } from "../lib/hooks";
import { useI18n } from "../lib/i18n";
import { fmtNum } from "../lib/format";
import { Badge, DataClassBadge, Disclaimer } from "./ui";

const NAV: { group: string; items: [string, string, boolean?][] }[] = [
  { group: "nav.group.markets", items: [["/", "nav.dashboard"], ["/chart", "nav.chart"], ["/analysis", "nav.analysis"], ["/sessions", "nav.sessions"]] },
  { group: "nav.group.signals", items: [["/signals/active", "nav.active"], ["/signals", "nav.history"], ["/paper", "nav.paper"], ["/risk", "nav.risk"]] },
  { group: "nav.group.research", items: [["/news", "nav.news"], ["/calendar", "nav.calendar"], ["/sentiment", "nav.sentiment"], ["/performance", "nav.performance"], ["/backtests", "nav.backtests"], ["/models", "nav.models"], ["/reports", "nav.reports"]] },
  { group: "nav.group.system", items: [["/system", "nav.system"], ["/providers", "nav.providers"], ["/settings", "nav.settings"], ["/admin", "nav.admin", true]] },
];

export function useThemeMode() {
  const [light, setLight] = useState(() => localStorage.getItem("gas.theme") === "light");
  useEffect(() => {
    document.documentElement.classList.toggle("light", light);
    localStorage.setItem("gas.theme", light ? "light" : "dark");
  }, [light]);
  return { light, toggle: () => setLight((v) => !v) };
}

export default function Layout() {
  const { t, lang, setLang } = useI18n();
  const { me, logout, isAdmin } = useAuth();
  const { light, toggle } = useThemeMode();
  const [open, setOpen] = useState(false);
  const tick = useLiveTick();
  const status = useApi<any>("/api/market/status", tick ? 30000 : 5000);
  const health = useApi<any>("/api/system/health", 60000);
  const q = tick?.quality ?? status.data?.quality;
  const last = tick ?? status.data?.last_tick;
  const paper = health.data ? !health.data.components?.engine?.production_notifications : true;
  const kill = health.data?.components?.engine?.kill_switch;

  const nav = (
    <nav className="space-y-5 p-3 text-sm">
      {NAV.map((g) => (
        <div key={g.group}>
          <div className="muted mb-1.5 px-2 text-[11px] uppercase tracking-wider">{t(g.group)}</div>
          {g.items.filter(([, , admin]) => !admin || isAdmin).map(([to, key]) => (
            <NavLink key={to} to={to} end={to === "/" || to === "/signals"} onClick={() => setOpen(false)}
              className={({ isActive }) => `block rounded-lg px-2 py-1.5 ${isActive ? "bg-[color:var(--color-gold-500)]/15 gold-text font-medium" : "hover:bg-[color:var(--surface-2)]"}`}>
              {t(key)}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-full">
      <aside className="surface sticky top-0 hidden h-screen w-60 shrink-0 overflow-y-auto border-y-0 border-s-0 lg:block">
        <div className="flex items-center gap-2 px-4 py-4">
          <img src="/icons/icon.svg" className="h-8 w-8" alt="" />
          <div className="text-sm font-bold tracking-wide gold-text">{t("appName")}</div>
        </div>
        {nav}
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" onClick={() => setOpen(false)}>
          <div className="absolute inset-0 bg-black/60" />
          <aside className="surface absolute inset-y-0 start-0 w-64 overflow-y-auto" onClick={(e) => e.stopPropagation()}>{nav}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="surface sticky top-0 z-30 flex flex-wrap items-center gap-x-3 gap-y-2 border-x-0 border-t-0 px-3 py-2 sm:px-5">
          <button className="rounded-lg px-2 py-1 text-xl lg:hidden" onClick={() => setOpen(true)} aria-label="menu">☰</button>
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold gold-text">XAUUSD</span>
            <span className="num text-sm">{last ? `${fmtNum(last.bid)} / ${fmtNum(last.ask)}` : "– / –"}</span>
            {last && <span className="muted num text-xs">({fmtNum(last.ask - last.bid)})</span>}
            <DataClassBadge dc={q?.data_class} />
            {q && !q.market_open && <Badge>{t("marketClosed")}</Badge>}
          </div>
          <div className="ms-auto flex items-center gap-2">
            {kill && <Badge tone="red">KILL SWITCH</Badge>}
            {paper && <Badge tone="amber">{t("paperMode")}</Badge>}
            <button className="rounded-lg px-2 py-1 text-xs hover:bg-[color:var(--surface-2)]" onClick={() => setLang(lang === "ar" ? "en" : "ar")}>{t("language")}</button>
            <button className="rounded-lg px-2 py-1 text-xs hover:bg-[color:var(--surface-2)]" onClick={toggle} aria-label={t("theme")}>{light ? "☾" : "☀"}</button>
            <span className="muted hidden text-xs sm:inline">{me?.email ?? me?.subject} · {me?.role}</span>
            <button className="rounded-lg px-2 py-1 text-xs hover:bg-[color:var(--surface-2)]" onClick={logout}>{t("logout")}</button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1500px] flex-1 p-3 sm:p-5">
          <Outlet />
          <Disclaimer />
        </main>
      </div>
    </div>
  );
}
