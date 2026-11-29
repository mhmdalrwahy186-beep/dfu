"""Read basic facts from the running MetaTrader 5 terminal (used by install.ps1). Prints one JSON line."""
import json
import sys

out = {"ok": False}
try:
    import MetaTrader5 as mt5
except ImportError:
    out["error"] = "MetaTrader5 package not installed"
    print(json.dumps(out))
    sys.exit(0)

if not mt5.initialize():
    out["error"] = f"MT5 initialize failed: {mt5.last_error()} (open MetaTrader 5 and log in first)"
else:
    acct = mt5.account_info()
    term = mt5.terminal_info()
    names = [s.name for s in (mt5.symbols_get() or [])]
    gold = [n for n in names if "XAU" in n.upper() or "GOLD" in n.upper()]
    gold.sort(key=lambda n: (n.upper() != "XAUUSD", not n.upper().startswith("XAUUSD"), len(n)))
    out.update(ok=acct is not None,
               account_mode={0: "DEMO", 1: "CONTEST", 2: "REAL"}.get(getattr(acct, "trade_mode", -1), "UNKNOWN"),
               currency=getattr(acct, "currency", None), balance=getattr(acct, "balance", None),
               server=getattr(acct, "server", None), algo_trading=bool(getattr(term, "trade_allowed", False)),
               gold_symbols=gold[:10])
    if acct is None:
        out["error"] = "MT5 is open but not logged in to an account"
    mt5.shutdown()
print(json.dumps(out))
