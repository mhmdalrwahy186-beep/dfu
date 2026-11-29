"use client";
import { BarChart3, Lock } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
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

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[#338ced] to-[#00a888] shadow-[0_10px_30px_rgba(51,140,237,0.35)]"><BarChart3 className="text-white" /></div>
          <div><div className="text-lg font-bold">{t("appName")}</div><div className="text-xs text-ink-3">{t("tagline")}</div></div>
        </div>
        <form onSubmit={submit} className="glass space-y-4 rounded-2xl p-6">
          <Field label={t("email")}><Input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <Field label={t("password")}><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          {needMfa && <Field label={t("mfa")}><Input inputMode="numeric" autoComplete="one-time-code" autoFocus value={mfa} onChange={(e) => setMfa(e.target.value)} /></Field>}
          <ErrorNote error={err} />
          <Button variant="primary" className="w-full" disabled={busy}><Lock size={14} /> {t("login")}</Button>
          <p className="text-center text-[11px] text-ink-3">Paper trading is enabled by default. No profits are guaranteed.</p>
        </form>
        <button onClick={() => setLang(lang === "en" ? "ar" : "en")} className="mx-auto mt-4 block text-xs text-ink-3 hover:text-ink">{lang === "en" ? "العربية" : "English"}</button>
      </div>
    </div>
  );
}
