import { useState } from "react";
import SignalTable, { type Signal } from "../components/SignalTable";
import { Async, Button, Card, PageHeader } from "../components/ui";
import { download } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useI18n } from "../lib/i18n";

const STATUSES = ["", "open", "ready", "active", "tp1_reached", "tp2_reached", "tp3_reached", "stop_loss_reached", "expired", "cancelled", "invalidated"];

export default function SignalHistory() {
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const [direction, setDirection] = useState("");
  const [page, setPage] = useState(0);
  const limit = 25;
  const qs = new URLSearchParams({ limit: String(limit), offset: String(page * limit) });
  if (status) qs.set("status", status);
  if (direction) qs.set("direction", direction);
  const st = useApi<{ items: Signal[]; total: number }>(`/api/signals?${qs}`);
  const pages = st.data ? Math.max(1, Math.ceil(st.data.total / limit)) : 1;
  return (
    <div>
      <PageHeader title={t("nav.history")} actions={<Button onClick={() => download("/api/signals/export.csv", "signals.csv")}>{t("export")} CSV</Button>} />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <select className="input w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }}>
            {STATUSES.map((s) => <option key={s} value={s}>{s ? (s === "open" ? "open" : t(`st.${s}`)) : t("all")}</option>)}
          </select>
          <select className="input w-auto" value={direction} onChange={(e) => { setDirection(e.target.value); setPage(0); }}>
            <option value="">{t("all")}</option><option>BUY</option><option>SELL</option>
          </select>
        </div>
        <Async state={st}>{(d) => <SignalTable items={d.items} />}</Async>
        <div className="mt-3 flex items-center justify-end gap-2 text-sm">
          <Button small disabled={page === 0} onClick={() => setPage(page - 1)}>‹</Button>
          <span className="num muted">{page + 1} / {pages} · {st.data?.total ?? 0}</span>
          <Button small disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>›</Button>
        </div>
      </Card>
    </div>
  );
}
