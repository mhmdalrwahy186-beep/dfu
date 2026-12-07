import { useEffect, useState } from "react";
import { Async, Button, Card, ErrorBox, Field, PageHeader } from "../components/ui";
import { useThemeMode } from "../components/Layout";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";

const SECTIONS = ["scoring", "thresholds", "risk", "news", "sessions", "strategies", "ml", "notifications"];

function Editor({ value, onChange, disabled, path = "" }: { value: any; onChange: (v: any) => void; disabled: boolean; path?: string }) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    if (typeof value === "boolean") return <input type="checkbox" checked={value} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />;
    if (typeof value === "number") return <input className="input num" type="number" step="any" value={value} disabled={disabled} onChange={(e) => onChange(parseFloat(e.target.value))} />;
    if (Array.isArray(value)) return <input className="input num" value={value.join(", ")} disabled={disabled} onChange={(e) => onChange(e.target.value.split(",").map((x) => parseFloat(x.trim())))} />;
    return <input className="input" value={value ?? ""} disabled={disabled} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {Object.entries(value).map(([k, v]) => (
        typeof v === "object" && v !== null && !Array.isArray(v)
          ? <div key={k} className="surface-2 rounded-lg p-3 sm:col-span-2 xl:col-span-3"><div className="mb-2 text-xs font-semibold">{k}</div><Editor value={v} disabled={disabled} path={`${path}.${k}`} onChange={(nv) => onChange({ ...value, [k]: nv })} /></div>
          : <Field key={k} label={k.replace(/_/g, " ")}><Editor value={v} disabled={disabled} path={`${path}.${k}`} onChange={(nv) => onChange({ ...value, [k]: nv })} /></Field>
      ))}
    </div>
  );
}

export default function Settings() {
  const { t, lang, setLang } = useI18n();
  const { isAdmin } = useAuth();
  const { light, toggle } = useThemeMode();
  const st = useApi<any>("/api/settings");
  const [draft, setDraft] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (st.data) setDraft(st.data); }, [st.data]);

  const save = async (section: string) => {
    setErr(null); setMsg(null);
    const body = { [section]: draft[section] };
    if (section === "notifications") {
      const { production_approved, approved_by, approved_at, ...rest } = draft.notifications;
      body.notifications = rest;
    }
    try { await api("/api/settings", { method: "PATCH", body }); setMsg(`${section} saved`); st.reload(); } catch (e) { setErr(String(e instanceof Error ? e.message : e)); }
  };

  return (
    <div className="space-y-4">
      <PageHeader title={t("nav.settings")} subtitle="All values are conservative experimental defaults, not optimised parameters. Changes are validated and written to the audit log." />
      <Card title="Display">
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setLang(lang === "ar" ? "en" : "ar")}>{t("language")}</Button>
          <Button onClick={toggle}>{light ? t("dark") : t("light")}</Button>
          <span className="muted self-center text-xs">Times are shown in Asia/Muscat (GST, UTC+4).</span>
        </div>
      </Card>
      {!isAdmin && <p className="muted text-sm">Read-only: only administrators can change trading settings.</p>}
      {msg && <p className="text-sm text-green-500">{msg}</p>}
      {err && <ErrorBox error={err} />}
      <Async state={st}>{() => draft && (
        <>{SECTIONS.map((s) => (
          <Card key={s} title={s} actions={isAdmin && <Button small variant="gold" onClick={() => save(s)}>{t("save")}</Button>}>
            {s === "scoring" && <p className="muted mb-2 text-xs">Weights must add up to 100. The score is a quality rating, not a probability.</p>}
            {s === "notifications" && <p className="muted mb-2 text-xs">Production approval is managed on the Admin page.</p>}
            <Editor value={draft[s]} disabled={!isAdmin} onChange={(v) => setDraft({ ...draft, [s]: v })} />
          </Card>
        ))}</>
      )}</Async>
    </div>
  );
}
