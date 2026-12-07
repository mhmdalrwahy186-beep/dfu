"""Run a backtest from the command line on stored data.

    python -m scripts.run_backtest --provider import:mybroker --start 2025-01-06 --end 2025-02-01
"""
import argparse
import json

from app.backtest.engine import BacktestConfig, Backtester
from app.config import get_settings
from app.core.db import Database
from app.core.timeutils import parse_iso
from app.core.trading_settings import SettingsStore
from app.data.storage import MarketStore

ap = argparse.ArgumentParser()
ap.add_argument("--provider", required=True)
ap.add_argument("--start", required=True)
ap.add_argument("--end", required=True)
ap.add_argument("--spread", type=float, default=0.30)
ap.add_argument("--eval", default="M5")
ap.add_argument("--out", default="")
a = ap.parse_args()
s = get_settings()
ts = SettingsStore(Database(s.sqlite_path)).get()
start, end = parse_iso(a.start + ("T00:00:00+00:00" if len(a.start) == 10 else "")), parse_iso(a.end + ("T00:00:00+00:00" if len(a.end) == 10 else ""))
m1 = MarketStore(s.market_db_path).load_candles(a.provider, s.symbol, "M1", end=end)
res = Backtester(ts).run(m1, BacktestConfig(start=start, end=end, spread=a.spread, eval_timeframe=a.eval),
                         progress=lambda p: print(f"\r{p:5.1%}", end="", flush=True), data_label=a.provider)
print()
m = {k: v for k, v in res.metrics.items() if not isinstance(v, (list, dict))}
print(json.dumps({"metrics": m, "monte_carlo": res.monte_carlo, "assumptions": res.assumptions}, indent=2))
out = a.out or str(s.data_dir / "backtests" / f"{res.id}.json")
(s.data_dir / "backtests").mkdir(parents=True, exist_ok=True)
with open(out, "w") as f:
    json.dump(res.to_dict() | {"candidates": res.candidates}, f, default=str)
print("saved", out)
