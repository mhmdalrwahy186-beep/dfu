"use client";
import { OctagonX, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { Button, ErrorNote, Field, Input, Modal, Select } from "./ui";

export function KillSwitchButton({ active, onChange }: { active: boolean; onChange: () => void }) {
  const { t } = useI18n();
  const { can, user } = useAuth();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [policy, setPolicy] = useState("keep_protective");
  const [phrase, setPhrase] = useState("");
  const [mfa, setMfa] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const activate = async () => {
    setBusy(true); setErr(null);
    try { await api("/killswitch/activate", { method: "POST", body: { reason, policy } }); setOpen(false); onChange(); }
    catch (e) { setErr(String((e as Error).message)); } finally { setBusy(false); }
  };
  const resume = async () => {
    setBusy(true); setErr(null);
    try { await api("/killswitch/resume", { method: "POST", body: { confirmation: phrase, mfa_code: mfa || null } }); setOpen(false); onChange(); }
    catch (e) { setErr(String((e as Error).message)); } finally { setBusy(false); }
  };

  return (
    <>
      {active ? (
        <button onClick={() => setOpen(true)} className="pulse inline-flex h-9 items-center gap-2 rounded-lg border border-[color:var(--critical)] bg-[var(--critical-soft)] px-3 text-xs font-bold tracking-wider text-[#ff8e8f]">
          <OctagonX size={16} /> {t("killActive")}
        </button>
      ) : (
        <button onClick={() => setOpen(true)} aria-label={t("killSwitch")} className="inline-flex h-9 shrink-0 items-center gap-2 rounded-lg bg-bad px-3 text-xs font-bold tracking-wider text-white shadow-[0_0_0_1px_rgba(255,255,255,0.08)_inset,0_6px_18px_rgba(220,60,61,0.35)] hover:brightness-110">
          <OctagonX size={16} /> <span className="sm:hidden">{t("stopShort")}</span><span className="hidden sm:inline">{t("killSwitch")}</span>
        </button>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title={active ? t("resume") : t("killSwitch")}>
        {!active ? (
          <div className="space-y-3">
            <p className="text-sm text-ink-2">Stops all new positions immediately, cancels pending entry orders and records the event. Protective stop-loss/take-profit orders are preserved by default.</p>
            <Field label="Reason"><Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. unexpected market event" /></Field>
            <Field label="Existing positions policy" hint="Closing everything at market can add risk in illiquid conditions.">
              <Select value={policy} onChange={(e) => setPolicy(e.target.value)} className="w-full" options={[
                { value: "keep_protective", label: "Keep positions with protective orders (recommended)" },
                { value: "close_all", label: "Close all positions at market" },
              ]} />
            </Field>
            <ErrorNote error={err} />
            <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>{t("cancel")}</Button>
              <Button variant="danger" disabled={busy || reason.length < 3} onClick={activate}><OctagonX size={14} /> Activate emergency stop</Button></div>
          </div>
        ) : can("admin") ? (
          <div className="space-y-3">
            <p className="text-sm text-ink-2">Resuming requires explicit authorization. Verify the cause has been resolved.</p>
            <Field label='Type "RESUME TRADING" to confirm'><Input value={phrase} onChange={(e) => setPhrase(e.target.value)} /></Field>
            {user?.mfa_enabled && <Field label={t("mfa")}><Input inputMode="numeric" value={mfa} onChange={(e) => setMfa(e.target.value)} /></Field>}
            <ErrorNote error={err} />
            <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>{t("cancel")}</Button>
              <Button variant="primary" disabled={busy || phrase !== "RESUME TRADING"} onClick={resume}><ShieldCheck size={14} /> {t("resume")}</Button></div>
          </div>
        ) : (
          <p className="text-sm text-ink-2">Trading is halted. Only an administrator can resume trading.</p>
        )}
      </Modal>
    </>
  );
}
