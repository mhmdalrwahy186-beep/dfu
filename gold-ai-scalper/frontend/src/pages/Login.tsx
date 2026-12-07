import { useState, type FormEvent } from "react";
import { Navigate } from "react-router";
import { Button, ErrorBox, Field } from "../components/ui";
import { useAuth } from "../lib/auth";
import { useI18n } from "../lib/i18n";

export default function Login() {
  const { t, lang, setLang } = useI18n();
  const auth = useAuth();
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (auth.me) return <Navigate to="/" replace />;

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-full items-center justify-center p-4">
      <div className="surface w-full max-w-sm rounded-2xl p-6">
        <div className="mb-6 text-center">
          <img src="/icons/icon.svg" alt="" className="mx-auto h-14 w-14" />
          <h1 className="mt-3 text-lg font-bold tracking-wide gold-text">{t("appName")}</h1>
          <p className="muted mt-1 text-xs">{t("tagline")}</p>
        </div>
        {(err || auth.error) && <div className="mb-4"><ErrorBox error={err ?? auth.error ?? ""} /></div>}
        {auth.firebaseEnabled && (
          <form className="space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); run(() => auth.loginWithEmail(email, password)); }}>
            <Field label={t("email")}><input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
            <Field label={t("password")}><input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
            <Button type="submit" variant="gold" disabled={busy}>{t("login")}</Button>
            <div><Button onClick={() => run(auth.loginWithGoogle)} disabled={busy}>{t("google")}</Button></div>
            <hr className="border-theme" />
          </form>
        )}
        <form className="mt-3 space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); run(() => auth.loginWithToken(token)); }}>
          <Field label={t("tokenLogin")} hint={t("tokenHint")}>
            <input className="input num" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} required minLength={16} />
          </Field>
          <Button type="submit" variant={auth.firebaseEnabled ? "default" : "gold"} disabled={busy}>{t("login")}</Button>
        </form>
        <button className="muted mt-6 block w-full text-center text-xs underline" onClick={() => setLang(lang === "ar" ? "en" : "ar")}>{t("language")}</button>
        <p className="muted mt-4 text-[11px] leading-relaxed">{t("disclaimer")}</p>
      </div>
    </div>
  );
}
