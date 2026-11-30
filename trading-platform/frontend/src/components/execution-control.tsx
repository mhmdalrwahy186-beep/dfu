"use client";
import { BellRing, Hand, Zap } from "lucide-react";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEventRefresh } from "@/lib/events";
import { cx } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { Button, ErrorNote, Modal, Select } from "./ui";

type Exec = { venue: string; mode: string; provider: string };

/** Auto / Manual switch (admins change it; everyone sees it). Switching to auto needs confirmation. */
export function ExecutionControl({ showVenue = true }: { showVenue?: boolean }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const ex = useApi<Exec>("/execution/settings");
  const [ask, setAsk] = useState<{ venue: string; mode: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEventRefresh(["execution.settings"], ex.reload);
  const d = ex.data;
  const save = async (venue: string, mode: string, confirm = false) => {
    setErr(null);
    try { await api("/execution/settings", { method: "PUT", body: { venue, mode, confirm } }); ex.reload(); setAsk(null); }
    catch (e) { setErr((e as Error).message); }
  };
  const choose = (venue: string, mode: string) => {
    if (venue === "signals") return save(venue, "manual"); // signals are never executed; mode does not apply
    return mode === "auto" && (d?.mode !== "auto" || d?.venue === "signals") ? setAsk({ venue, mode }) : save(venue, mode);
  };
  if (!d) return null;
  const opt = (mode: string, Icon: typeof Zap, label: string, desc: string) => (
    <button disabled={!can("admin")} onClick={() => choose(d.venue, mode)} aria-pressed={d.mode === mode}
      className={cx("flex flex-1 items-start gap-3 rounded-xl border p-3 text-start transition-colors disabled:cursor-not-allowed",
        d.mode === mode ? (mode === "auto" ? "border-[color:var(--warning)] bg-[var(--warning-soft)]" : "border-[color:var(--accent)] bg-[var(--accent-soft)]")
          : "border-line bg-surface-0 hover:border-line-strong")}>
      <Icon size={20} className={d.mode === mode ? (mode === "auto" ? "text-warn" : "text-accent") : "text-ink-3"} />
      <span><span className="block text-sm font-semibold">{label}</span><span className="mt-0.5 block text-xs text-ink-3">{desc}</span></span>
    </button>
  );
  return (
    <div className="space-y-3">
      {d.venue === "signals" ? (
        <div className="flex items-start gap-3 rounded-xl border border-[color:var(--accent)] bg-[var(--accent-soft)] p-3">
          <BellRing size={20} className="shrink-0 text-accent" />
          <span><span className="block text-sm font-semibold">{t("signalsOnly")}</span><span className="mt-0.5 block text-xs text-ink-3">{t("signalsOnlyDesc")}</span></span>
        </div>
      ) : (
        <div className="flex flex-col gap-2 sm:flex-row">
          {opt("manual", Hand, t("manual"), t("manualDesc"))}
          {opt("auto", Zap, t("auto"), t("autoDesc"))}
        </div>
      )}
      {showVenue && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-ink-3">{t("venue")}:</span>
          <Select value={d.venue} disabled={!can("admin")} onChange={(e) => choose(e.target.value, e.target.value === "signals" || d.venue === "signals" ? "manual" : d.mode)}
            options={[{ value: "signals", label: t("venueSignals") }, { value: "internal_paper", label: t("venuePaper") }, { value: "mt5", label: t("venueMt5") }]} />
          {d.venue === "mt5" && d.provider !== "mt5" && <span className="text-ink-3">MT5 requires MARKET_DATA_PROVIDER=mt5</span>}
        </div>
      )}
      {!can("admin") && <p className="text-[11px] text-ink-3">Only an administrator can change the execution mode.</p>}
      <ErrorNote error={err} />
      <Modal open={!!ask} onClose={() => setAsk(null)} title={t("auto")}>
        <p className="text-sm text-ink-2">{t("confirmAuto")}</p>
        <p className="mt-2 text-xs text-ink-3">Every order is still re-validated (kill switch, expiry, price drift, demo-only for MT5) and carries stop-loss and take-profit.</p>
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => setAsk(null)}>{t("cancel")}</Button>
          <Button variant="primary" onClick={() => ask && save(ask.venue, ask.mode, true)}>{t("confirm")}</Button>
        </div>
      </Modal>
    </div>
  );
}
