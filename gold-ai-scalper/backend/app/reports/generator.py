"""Daily / weekly / monthly reports with CSV and PDF export.

Performance figures come only from recorded engine signals. Paper-trading and
backtest results are reported separately and labelled; nothing is estimated
or filled in when there is no data.
"""
from __future__ import annotations

import csv
import io
import secrets
from datetime import datetime, timedelta

import numpy as np

from app.backtest.metrics import breakdown, compute_metrics
from app.core.db import Database, dumps, loads
from app.core.timeutils import MUSCAT, ensure_utc, iso, utcnow
from app.signals.lifecycle import outcome
from app.signals.repository import SignalRepository


def period_bounds(kind: str, ref: datetime | None = None) -> tuple[datetime, datetime, str]:
    """Previous complete period in Oman time."""
    local = ensure_utc(ref or utcnow()).astimezone(MUSCAT)
    today = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "daily":
        start, end = today - timedelta(days=1), today
        label = start.strftime("%Y-%m-%d")
    elif kind == "weekly":
        start = today - timedelta(days=today.weekday() + 7)
        end = start + timedelta(days=7)
        label = f"{start:%Y-%m-%d} → {end - timedelta(days=1):%Y-%m-%d}"
    elif kind == "monthly":
        first = today.replace(day=1)
        end = first
        start = (first - timedelta(days=1)).replace(day=1)
        label = start.strftime("%Y-%m")
    else:
        raise ValueError(kind)
    return start.astimezone(ensure_utc(ref or utcnow()).tzinfo), end.astimezone(ensure_utc(ref or utcnow()).tzinfo), label


class ReportGenerator:
    def __init__(self, db: Database, repo: SignalRepository, risk_pct: float = 0.5, balance: float = 10000.0):
        self.db = db
        self.repo = repo
        self.risk_pct = risk_pct
        self.balance = balance

    def build(self, kind: str, start: datetime, end: datetime, label: str, availability: float | None = None) -> dict:
        sigs, _ = self.repo.list(limit=500, start=start, end=end, origin="engine")
        outcomes = [outcome(s) for s in sigs]
        filled = [s for s in sigs if s.get("fill_price") is not None and s.get("closed_at")]
        counts = {"total": len(sigs), "wins": outcomes.count("win"), "losses": outcomes.count("loss"),
                  "breakeven": outcomes.count("breakeven"), "open": outcomes.count("open"),
                  "expired": sum(1 for s in sigs if s["status"] == "expired" and s.get("fill_price") is None),
                  "cancelled": sum(1 for s in sigs if s["status"] == "cancelled"),
                  "invalidated": sum(1 for s in sigs if s["status"] == "invalidated")}
        metrics = compute_metrics(filled, self.balance, self.risk_pct) if filled else {"trades": 0}
        metrics.pop("equity_curve", None)
        strat = breakdown(filled, "strategy") if filled else []
        sess = breakdown(filled, "session") if filled else []
        news_perf = breakdown([dict(s, news_bucket="news_risk_" + str(s.get("news_risk", "unknown"))) for s in filled],
                              "news_bucket") if filled else []
        ml = [s for s in filled if s.get("ml_probability") is not None]
        ml_perf = None
        if ml:
            ml_perf = {"n": len(ml), "mean_predicted": round(float(np.mean([s["ml_probability"] for s in ml])), 3),
                       "realized_win_rate": round(float(np.mean([s["realized_r"] > 0.05 for s in ml])), 3)}
        errors = self.db.one("SELECT COUNT(*) n FROM system_logs WHERE level IN ('ERROR','CRITICAL') AND time>=? AND time<?",
                             (iso(start), iso(end)))["n"]
        r = {
            "id": f"{kind}-{label.replace(' ', '').replace('→', '_')}-{secrets.token_hex(2)}",
            "kind": kind, "period_label": label, "period_start": iso(start), "period_end": iso(end),
            "created_at": iso(utcnow()), "counts": counts, "metrics": metrics,
            "avg_rr_net_tp2": round(float(np.mean([s["rr_net"][1] for s in sigs])), 3) if sigs else None,
            "by_strategy": strat, "by_session": sess, "news_performance": news_perf,
            "best_strategy": max(strat, key=lambda x: x["total_r"])["strategy"] if strat else None,
            "worst_strategy": min(strat, key=lambda x: x["total_r"])["strategy"] if strat else None,
            "best_session": max(sess, key=lambda x: x["total_r"])["session"] if sess else None,
            "ai_model": ml_perf or "rule-based baseline (no model in use)",
            "data_availability": f"{availability:.1%}" if availability is not None else "not measured",
            "system_errors": errors,
            "source": "engine signals (paper mode unless production approved)",
        }
        self.db.execute("INSERT INTO reports(id,kind,period_start,period_end,created_at,data) VALUES(?,?,?,?,?,?)",
                        (r["id"], kind, r["period_start"], r["period_end"], r["created_at"], dumps(r)))
        return r

    def list(self, kind: str | None = None, limit: int = 50) -> list[dict]:
        if kind:
            rows = self.db.query("SELECT data FROM reports WHERE kind=? ORDER BY period_start DESC LIMIT ?", (kind, limit))
        else:
            rows = self.db.query("SELECT data FROM reports ORDER BY created_at DESC LIMIT ?", (limit,))
        return [loads(r["data"]) for r in rows]

    def get(self, rid: str) -> dict | None:
        row = self.db.one("SELECT data FROM reports WHERE id=?", (rid,))
        return loads(row["data"]) if row else None


SIGNAL_CSV_FIELDS = ["id", "created_at", "direction", "entry", "stop_loss", "tp1", "tp2", "tp3", "score", "strategy",
                     "session", "status", "fill_price", "activated_at", "closed_at", "close_reason", "realized_r",
                     "news_risk", "data_class", "provider", "origin"]


def signals_csv(signals: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=SIGNAL_CSV_FIELDS, extrasaction="ignore")
    w.writeheader()
    for s in signals:
        w.writerow({k: s.get(k) for k in SIGNAL_CSV_FIELDS})
    return buf.getvalue()


def report_csv(r: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["field", "value"])
    for k in ("kind", "period_label", "period_start", "period_end", "avg_rr_net_tp2", "best_strategy", "worst_strategy",
              "best_session", "data_availability", "system_errors"):
        w.writerow([k, r.get(k)])
    for k, v in r["counts"].items():
        w.writerow([f"count_{k}", v])
    for k, v in r["metrics"].items():
        if not isinstance(v, (list, dict)):
            w.writerow([f"metric_{k}", v])
    for row in r.get("by_strategy", []):
        w.writerow([f"strategy_{row['strategy']}", f"trades={row['trades']} total_r={row['total_r']} win_rate={row['win_rate']}"])
    return buf.getvalue()


def report_pdf(r: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"GOLD AI SCALPER {r['kind']} report")
    st = getSampleStyleSheet()
    gold = colors.HexColor("#C9A227")
    els = [Paragraph(f"GOLD AI SCALPER — {r['kind'].title()} report", st["Title"]),
           Paragraph(f"Period: {r['period_label']} (Asia/Muscat) · generated {r['created_at'][:16]} UTC", st["Normal"]),
           Spacer(1, 12)]
    m = r["metrics"]
    rows = [["Total signals", r["counts"]["total"]], ["Wins / Losses", f"{r['counts']['wins']} / {r['counts']['losses']}"],
            ["Expired / Cancelled", f"{r['counts']['expired']} / {r['counts']['cancelled']}"],
            ["Win rate", f"{100 * m['win_rate']:.1f}%" if m.get("win_rate") is not None else "-"],
            ["Profit factor", m.get("profit_factor") or "-"], ["Expectancy (R)", m.get("expectancy_r", "-")],
            ["Max drawdown", f"{m['max_drawdown_pct']:.2f}%" if m.get("max_drawdown_pct") is not None else "-"],
            ["Avg net R:R (TP2)", r.get("avg_rr_net_tp2") or "-"], ["Best strategy", r.get("best_strategy") or "-"],
            ["Worst strategy", r.get("worst_strategy") or "-"], ["Best session", r.get("best_session") or "-"],
            ["AI model", str(r.get("ai_model"))[:80]], ["Data availability", r.get("data_availability")],
            ["System errors", r.get("system_errors")]]
    t = Table([["Metric", "Value"]] + [[a, str(b)] for a, b in rows], colWidths=[200, 280])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), gold), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]))
    els += [t, Spacer(1, 12)]
    if r.get("by_strategy"):
        rows = [["Strategy", "Trades", "Win rate", "Expectancy R", "Total R"]] + [
            [x["strategy"], x["trades"], x["win_rate"], x["expectancy_r"], x["total_r"]] for x in r["by_strategy"]]
        t2 = Table(rows)
        t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), gold)]))
        els += [t2, Spacer(1, 12)]
    els.append(Paragraph("Statistics of recorded engine signals. Past performance does not guarantee future results. "
                         "This system never executes trades.", st["Italic"]))
    doc.build(els)
    return buf.getvalue()
