"""Import historical candles (MT5 export, Dukascopy or generic CSV) into the local store.

    python -m scripts.import_csv path/to/XAUUSD_M1.csv --name mybroker --timeframe M1 --offset 2 --point 0.01

--offset: broker server UTC offset in hours (MT5 exports use server time).
"""
import argparse

from app.config import get_settings
from app.data.importers import read_candles_csv
from app.data.storage import MarketStore
from app.data.validation import validate_candles
from app.market_hours import GoldMarketHours

ap = argparse.ArgumentParser()
ap.add_argument("path")
ap.add_argument("--name", required=True)
ap.add_argument("--timeframe", default="M1")
ap.add_argument("--offset", type=float, default=0.0)
ap.add_argument("--point", type=float, default=0.01)
a = ap.parse_args()
s = get_settings()
df = read_candles_csv(a.path, a.offset, a.point)
clean, rep = validate_candles(df, a.timeframe, GoldMarketHours())
n = MarketStore(s.market_db_path).upsert_candles(f"import:{a.name}", s.symbol, a.timeframe, clean)
print(f"stored {n} bars as provider import:{a.name}; dropped {rep.dropped_invalid} invalid; "
      f"{len(rep.gaps)} unexpected gaps; {len(rep.spikes)} spikes flagged")
