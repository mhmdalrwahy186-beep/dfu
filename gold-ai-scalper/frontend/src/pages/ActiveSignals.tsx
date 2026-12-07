import SignalTable, { type Signal } from "../components/SignalTable";
import { Async, Card, PageHeader } from "../components/ui";
import { useApi, useLive } from "../lib/hooks";
import { useI18n } from "../lib/i18n";

export default function ActiveSignals() {
  const { t } = useI18n();
  const st = useApi<{ items: Signal[] }>("/api/signals/active", 10000);
  useLive(["signal", "signal_update"], () => st.reload());
  return (
    <div>
      <PageHeader title={t("nav.active")} subtitle="Signals waiting for entry or in progress. Updated live from real bid/ask quotes." />
      <Card><Async state={st}>{(d) => <SignalTable items={d.items} />}</Async></Card>
    </div>
  );
}
