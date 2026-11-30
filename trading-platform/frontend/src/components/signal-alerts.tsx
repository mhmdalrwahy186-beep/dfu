"use client";
import { Bell, BellOff, Zap } from "lucide-react";
import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useEvents } from "@/lib/events";
import { useI18n } from "@/lib/i18n";

type Toast = { id: number; title: string; body: string; tone: "gold" | "good" | "bad"; href?: string };

/** In-app alerts for new signals and fills: toast + sound + vibration + system notification (opt-in). */
export function SignalAlerts() {
  const { lang } = useI18n();
  const { subscribe } = useEvents();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [enabled, setEnabled] = useState(false);
  const audio = useRef<AudioContext | null>(null);
  const ar = lang === "ar";

  useEffect(() => { try { setEnabled(localStorage.getItem("vx.alerts") === "1"); } catch { /* storage unavailable */ } }, []);

  const beep = useCallback(() => {
    const ctx = audio.current;
    if (!ctx) return;
    [880, 1320].forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = f; o.type = "sine";
      g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.18);
      g.gain.exponentialRampToValueAtTime(0.25, ctx.currentTime + i * 0.18 + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.18 + 0.16);
      o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + i * 0.18); o.stop(ctx.currentTime + i * 0.18 + 0.17);
    });
  }, []);

  const push = useCallback((t: Omit<Toast, "id">, loud: boolean) => {
    const id = Date.now() + Math.random();
    setToasts((x) => [...x.slice(-3), { ...t, id }]);
    setTimeout(() => setToasts((x) => x.filter((y) => y.id !== id)), 12000);
    if (loud && enabled) {
      beep();
      try { navigator.vibrate?.([200, 100, 200]); } catch { /* not supported */ }
      try {
        if ("Notification" in window && Notification.permission === "granted" && document.hidden)
          new Notification(t.title, { body: t.body, icon: "/icon-192.png", tag: "vx-signal" });
      } catch { /* not supported */ }
    }
  }, [beep, enabled]);

  useEffect(() => subscribe((e) => {
    const d = e.data ?? {};
    if (e.topic === "signal.pending")
      push({ tone: "gold", href: "/signals", title: ar ? `⚡ إشارة جديدة: ${d.symbol}` : `⚡ New signal: ${d.symbol}`,
        body: `${d.direction === "long" ? (ar ? "شراء" : "BUY") : (ar ? "بيع" : "SELL")} · ${d.entry} · SL ${d.stop_loss} · TP ${d.take_profit}` }, true);
    if (e.topic === "signal.sent")
      push({ tone: "gold", href: "/signals", title: ar ? `🔔 إشارة: ${d.symbol}` : `🔔 Signal: ${d.symbol}`,
        body: `${d.direction === "long" ? (ar ? "شراء" : "BUY") : (ar ? "بيع" : "SELL")} · ${d.entry} · SL ${d.stop_loss} · TP ${d.take_profit}` }, true);
    if (e.topic === "position.opened")
      push({ tone: "good", href: "/trades", title: ar ? "✅ تم فتح صفقة" : "✅ Position opened", body: `${d.symbol ?? ""} ${d.side ?? ""} ${d.price ?? d.avg_price ?? ""}` }, true);
    if (e.topic === "position.closed")
      push({ tone: (d.pnl ?? 0) >= 0 ? "good" : "bad", href: "/trades", title: ar ? "صفقة مغلقة" : "Position closed",
        body: `${d.symbol ?? ""} · ${d.reason ?? ""} · P&L ${typeof d.pnl === "number" ? d.pnl.toFixed(2) : ""}` }, true);
  }), [subscribe, push, ar]);

  const toggle = async () => {
    const next = !enabled;
    if (next) {
      try { audio.current = audio.current ?? new AudioContext(); await audio.current.resume(); } catch { /* audio unavailable */ }
      try { if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission(); } catch { /* ignore */ }
    }
    setEnabled(next);
    try { localStorage.setItem("vx.alerts", next ? "1" : "0"); } catch { /* ignore */ }
    if (next) { beep(); try { navigator.vibrate?.(80); } catch { /* ignore */ } }
  };

  return (
    <>
      <button onClick={toggle} aria-pressed={enabled} title={ar ? "تنبيهات الصوت والاهتزاز" : "Sound & vibration alerts"}
        className={`h-9 shrink-0 rounded-lg border px-2.5 ${enabled ? "border-[color:var(--accent)] bg-[var(--accent-soft)] text-accent" : "border-line text-ink-3 hover:text-ink"}`}>
        {enabled ? <Bell size={16} /> : <BellOff size={16} />}
      </button>
      <div className="pointer-events-none fixed end-3 top-24 z-50 flex w-[min(92vw,360px)] flex-col gap-2" aria-live="polite">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div key={t.id} initial={{ opacity: 0, x: 40 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 40 }}
              className={`pointer-events-auto glass rounded-xl border p-3 shadow-[0_12px_40px_rgba(0,0,0,0.6)] ${t.tone === "gold" ? "border-[color:var(--accent)]" : t.tone === "good" ? "border-[color:var(--good)]" : "border-[color:var(--critical)]"}`}>
              <div className="flex items-start gap-2">
                <Zap size={16} className={t.tone === "gold" ? "text-accent" : t.tone === "good" ? "text-good" : "text-bad"} />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold">{t.title}</div>
                  <div className="num mt-0.5 truncate text-xs text-ink-2">{t.body}</div>
                  {t.href && <Link href={t.href} className="mt-1 inline-block text-xs font-semibold text-accent">{ar ? "افتح ←" : "Open →"}</Link>}
                </div>
                <button onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))} className="text-ink-3 hover:text-ink" aria-label="Close">×</button>
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </>
  );
}
