import { Link } from "react-router";
import { fmtNum, fmtR, fmtTime } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { DirectionBadge, Empty, ScoreBar, StatusBadge } from "./ui";

export interface Signal {
  id: string; direction: string; entry: number; entry_zone: [number, number]; stop_loss: number; tp1: number; tp2: number; tp3: number;
  score: number; strategy: string; strategy_label?: string; session: string; status: string; created_at: string; expires_at: string;
  realized_r: number; fill_price: number | null; rr_net: number[]; data_class: string; news_risk?: string; [k: string]: any;
}

export default function SignalTable({ items, compact }: { items: Signal[]; compact?: boolean }) {
  const { t, lang } = useI18n();
  if (!items.length) return <Empty>{t("noSignalExplain")}</Empty>;
  return (
    <div className="scroll-x">
      <table className="data">
        <thead>
          <tr>
            <th>{t("time")}</th><th>{t("direction")}</th><th>{t("entryZone")}</th><th>{t("stopLoss")}</th><th>TP1 / TP2 / TP3</th>
            <th>{t("score")}</th>{!compact && <th>{t("strategy")}</th>}{!compact && <th>{t("session")}</th>}<th>{t("status")}</th><th>{t("result")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((s) => (
            <tr key={s.id}>
              <td className="whitespace-nowrap"><Link className="gold-text hover:underline" to={`/signals/${s.id}`}>{fmtTime(s.created_at, lang)}</Link></td>
              <td><DirectionBadge d={s.direction} /></td>
              <td className="num">{fmtNum(s.entry_zone[0])}–{fmtNum(s.entry_zone[1])}</td>
              <td className="num down">{fmtNum(s.stop_loss)}</td>
              <td className="num up whitespace-nowrap">{fmtNum(s.tp1)} / {fmtNum(s.tp2)} / {fmtNum(s.tp3)}</td>
              <td><ScoreBar score={s.score} /></td>
              {!compact && <td className="text-xs">{s.strategy_label ?? s.strategy}</td>}
              {!compact && <td className="text-xs">{t(`sess.${s.session}`)}</td>}
              <td><StatusBadge status={s.status} /></td>
              <td className={`num ${s.realized_r > 0 ? "up" : s.realized_r < 0 ? "down" : "muted"}`}>{s.fill_price !== null ? fmtR(s.realized_r) : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
