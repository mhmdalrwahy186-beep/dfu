"use client";
import { Lock, ShieldCheck, Users, Vote } from "lucide-react";
import { motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { MarketBackdrop } from "@/components/market-backdrop";
import { VxMark } from "@/components/shell";
import { Button, ErrorNote, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

export default function Login() {
  const { t, lang, setLang } = useI18n();
  const { user, refresh } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (user) router.replace("/"); }, [user, router]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      await api("/auth/login", { method: "POST", body: { email, password, mfa_code: mfa || null } });
      await refresh();
      router.replace("/");
    } catch (ex) {
      const m = (ex as Error).message;
      if (m === "mfa_required") { setNeedMfa(true); setErr(null); } else setErr(m);
    } finally { setBusy(false); }
  };

  const stats = [
    { icon: Users, v: "20", l: t("heroStat1") },
    { icon: Vote, v: "100%", l: t("heroStat2") },
    { icon: ShieldCheck, v: "0.5%", l: t("heroStat3") },
  ];

  return (
    <div className="relative isolate flex min-h-screen flex-col overflow-hidden">
      <MarketBackdrop intensity="hero" />
      <div className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(ellipse_at_center,transparent_30%,rgba(3,4,6,0.85)_85%)]" />
      <header className="flex items-center justify-between px-5 py-4 sm:px-10">
        <div className="flex items-center gap-2.5"><VxMark size={36} /><span className="text-lg font-black tracking-widest"><span className="text-gold">VX</span> TRADING</span></div>
        <button onClick={() => setLang(lang === "en" ? "ar" : "en")} className="rounded-lg border border-line bg-black/40 px-3 py-1.5 text-xs font-semibold text-ink-2 backdrop-blur hover:text-ink">
          {lang === "en" ? "العربية" : "English"}
        </button>
      </header>
      <main className="mx-auto grid w-full max-w-6xl flex-1 items-center gap-10 px-5 pb-10 sm:px-10 lg:grid-cols-[1.2fr_1fr]">
        <motion.section initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7 }}>
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-[color:var(--accent)]/30 bg-black/50 px-3 py-1 text-[11px] font-semibold tracking-wider text-accent-2 backdrop-blur">
            <span className="live-dot" /> XAUUSD · MetaTrader 5
          </div>
          <h1 className="text-4xl leading-tight font-black tracking-tight sm:text-6xl">
            <span className="text-gold">VX</span> TRADING
          </h1>
          <p className="mt-4 text-xl font-semibold text-ink sm:text-2xl">{t("heroTitle")}</p>
          <p className="mt-3 max-w-xl text-sm text-ink-2 sm:text-base">{t("heroSub")}</p>
          <div className="mt-8 grid max-w-lg grid-cols-3 gap-3">
            {stats.map(({ icon: Icon, v, l }, i) => (
              <motion.div key={l} initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3 + i * 0.12 }}
                className="glass rounded-xl p-3 text-center">
                <Icon size={18} className="mx-auto text-accent" />
                <div className="num mt-1 text-xl font-bold text-ink sm:text-2xl">{v}</div>
                <div className="text-[11px] text-ink-3">{l}</div>
              </motion.div>
            ))}
          </div>
        </motion.section>
        <motion.form onSubmit={submit} initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.5, delay: 0.15 }}
          className="glass glow-edge mx-auto w-full max-w-sm space-y-4 rounded-2xl p-6 shadow-[0_20px_60px_rgba(0,0,0,0.6)]">
          <div className="flex items-center gap-2 text-sm font-semibold"><Lock size={15} className="text-accent" /> {t("login")}</div>
          <Field label={t("email")}><Input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <Field label={t("password")}><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          {needMfa && <Field label={t("mfa")}><Input inputMode="numeric" autoComplete="one-time-code" autoFocus value={mfa} onChange={(e) => setMfa(e.target.value)} /></Field>}
          <ErrorNote error={err} />
          <Button variant="primary" className="h-11 w-full text-base" disabled={busy}>{t("login")}</Button>
          <p className="text-center text-[11px] text-ink-3">{t("simulatedFunds")} · {t("bestDecision")}</p>
        </motion.form>
      </main>
    </div>
  );
}
