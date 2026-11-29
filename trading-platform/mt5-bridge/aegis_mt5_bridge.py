"""Aegis MT5 bridge - runs on Windows next to the MetaTrader 5 terminal.

What it does
  * Streams account, symbol, quote, candle, position and deal data from MT5 to the Aegis server.
  * Uploads candle history once at start-up (for backtests and strategy validation).
  * Polls the server for approved orders and executes them in MT5 with stop-loss and take-profit
    attached, then reports the result.

Safety
  * Executes ONLY on a DEMO account (MT5 trade_mode 0). Real and contest accounts are refused here
    and again on the server.
  * Re-checks the price just before sending; refuses if it moved more than the allowed drift.
  * Idempotent: an order whose comment already exists in MT5 is never sent twice.
  * Talks to the server over HTTPS (plain HTTP only allowed for localhost).

Run:  python aegis_mt5_bridge.py          (configuration: aegis_bridge.ini or environment variables)
"""
from __future__ import annotations

import configparser
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

VERSION = "1.0.0"
log = logging.getLogger("aegis-bridge")
TIMEFRAMES = {"15m": "TIMEFRAME_M15", "1h": "TIMEFRAME_H1", "4h": "TIMEFRAME_H4", "1d": "TIMEFRAME_D1"}
DONE_RETCODES = {10008, 10009}  # TRADE_RETCODE_PLACED, TRADE_RETCODE_DONE


# ----------------------------------------------------------------------------- configuration
class Config:
    def __init__(self, values: dict[str, str]):
        self.url = values.get("AEGIS_URL", "").rstrip("/")
        self.token = values.get("AEGIS_BRIDGE_TOKEN", "")
        # "XAUUSD" or "XAUUSD=XAUUSDm" (platform symbol = broker symbol name)
        self.symbols: dict[str, str] = {}
        for item in values.get("SYMBOLS", "XAUUSD").split(","):
            item = item.strip()
            if not item:
                continue
            plat, _, broker = item.partition("=")
            self.symbols[plat.strip().upper()] = (broker or plat).strip()
        self.mt5_path = values.get("MT5_PATH") or None
        off = values.get("UTC_OFFSET_HOURS", "").strip()
        self.utc_offset_seconds = int(float(off) * 3600) if off else None
        self.snapshot_seconds = float(values.get("SNAPSHOT_SECONDS", "5"))
        self.candle_seconds = float(values.get("CANDLE_SECONDS", "60"))
        self.poll_seconds = float(values.get("POLL_SECONDS", "2"))
        self.history_bars = int(values.get("HISTORY_BARS", "5000"))
        self.history_refresh_hours = float(values.get("HISTORY_REFRESH_HOURS", "6"))

    def validate(self) -> list[str]:
        problems = []
        if not self.url:
            problems.append("AEGIS_URL is not set")
        else:
            u = urlparse(self.url)
            if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
                problems.append("AEGIS_URL must use https:// (http is only allowed for localhost)")
        if not self.token:
            problems.append("AEGIS_BRIDGE_TOKEN is not set (create it in Aegis: Settings -> MT5)")
        if not self.symbols:
            problems.append("SYMBOLS is empty")
        return problems


def load_config(path: Path | None = None) -> Config:
    values: dict[str, str] = {}
    path = path or Path(__file__).with_name("aegis_bridge.ini")
    if path.exists():
        cp = configparser.ConfigParser()
        cp.optionxform = str
        cp.read(path, encoding="utf-8-sig")  # tolerate the BOM Notepad may add
        if cp.has_section("bridge"):
            values.update(dict(cp.items("bridge")))
    for k in ("AEGIS_URL", "AEGIS_BRIDGE_TOKEN", "SYMBOLS", "MT5_PATH", "UTC_OFFSET_HOURS", "SNAPSHOT_SECONDS",
              "CANDLE_SECONDS", "POLL_SECONDS", "HISTORY_BARS", "HISTORY_REFRESH_HOURS"):
        if os.environ.get(k):
            values[k] = os.environ[k]
    return Config(values)


# ----------------------------------------------------------------------------- HTTP client
class Api:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def _req(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.cfg.url}/api{path}", data=data, method=method,  # noqa: S310 - scheme validated in Config
                                     headers={"X-Bridge-Token": self.cfg.token, "Content-Type": "application/json",
                                              "User-Agent": f"aegis-mt5-bridge/{VERSION}"})
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 - URL scheme validated in Config
            return json.loads(r.read().decode() or "{}")

    def post(self, path: str, body: dict) -> dict:
        return self._req("POST", path, body)

    def get(self, path: str) -> dict:
        return self._req("GET", path)


# ----------------------------------------------------------------------------- bridge
class Bridge:
    def __init__(self, cfg: Config, mt5, api: Api | None = None, clock=time.time):
        self.cfg = cfg
        self.mt5 = mt5
        self.api = api or Api(cfg)
        self.clock = clock
        self.offset = cfg.utc_offset_seconds
        self.broker_to_platform = {b: p for p, b in cfg.symbols.items()}

    # ------------------------------------------------------------------ MT5 connection
    def connect(self) -> None:
        ok = self.mt5.initialize(path=self.cfg.mt5_path) if self.cfg.mt5_path else self.mt5.initialize()
        if not ok:
            raise RuntimeError(f"MT5 initialize() failed: {self.mt5.last_error()} - is the terminal installed and logged in?")
        acct = self.mt5.account_info()
        if acct is None:
            raise RuntimeError("MT5 is not logged in to a trading account")
        mode = {0: "DEMO", 1: "CONTEST", 2: "REAL"}.get(acct.trade_mode, "UNKNOWN")
        log.info("Connected to MT5: %s (%s) account mode %s, currency %s", acct.server, acct.company, mode, acct.currency)
        if acct.trade_mode != 0:
            log.warning("This is NOT a demo account: data will be streamed, but ORDERS WILL BE REFUSED.")
        for plat, broker in self.cfg.symbols.items():
            if not self.mt5.symbol_select(broker, True):
                raise RuntimeError(f"symbol {broker} (for {plat}) not available at this broker; set SYMBOLS=XAUUSD=<broker name>")
        self.detect_offset()

    def detect_offset(self) -> None:
        """MT5 timestamps are in broker server time. Convert to UTC using a configured or detected offset."""
        if self.cfg.utc_offset_seconds is not None:
            self.offset = self.cfg.utc_offset_seconds
            return
        for broker in self.cfg.symbols.values():
            tick = self.mt5.symbol_info_tick(broker)
            if not tick:
                continue
            raw = tick.time - self.clock()
            rounded = round(raw / 1800) * 1800
            if abs(raw - rounded) < 120 and abs(rounded) <= 14 * 3600:
                if self.offset != rounded:
                    log.info("Broker server time offset detected: UTC%+.1fh", rounded / 3600)
                self.offset = int(rounded)
                return
        if self.offset is None:
            log.warning("Could not detect broker UTC offset (market closed?). Set UTC_OFFSET_HOURS in aegis_bridge.ini.")
            self.offset = 0

    def utc(self, server_ts: float) -> int:
        return int(server_ts - (self.offset or 0))

    # ------------------------------------------------------------------ data
    @staticmethod
    def _obj(o, fields: list[str]) -> dict:
        return {f: getattr(o, f, None) for f in fields}

    def account(self) -> dict:
        return self._obj(self.mt5.account_info(), ["login", "server", "company", "currency", "balance", "equity",
                                                   "margin_free", "leverage", "trade_mode", "trade_allowed", "trade_expert"])

    def terminal(self) -> dict:
        return self._obj(self.mt5.terminal_info(), ["connected", "trade_allowed", "build", "name"])

    def symbols(self) -> dict:
        out = {}
        for plat, broker in self.cfg.symbols.items():
            i = self.mt5.symbol_info(broker)
            if i is None:
                continue
            d = self._obj(i, ["digits", "point", "trade_tick_size", "trade_tick_value", "trade_contract_size", "volume_min",
                              "volume_max", "volume_step", "currency_profit", "currency_base", "filling_mode",
                              "trade_stops_level", "spread", "trade_mode"])
            d["broker_symbol"] = broker
            out[plat] = d
        return out

    def ticks(self) -> dict:
        out = {}
        for plat, broker in self.cfg.symbols.items():
            t = self.mt5.symbol_info_tick(broker)
            if t:
                out[plat] = {"bid": t.bid, "ask": t.ask, "last": getattr(t, "last", 0) or 0, "time": self.utc(t.time)}
        return out

    def rates(self, broker: str, tf: str, count: int) -> list[list[float]]:
        rows = self.mt5.copy_rates_from_pos(broker, getattr(self.mt5, TIMEFRAMES[tf]), 0, count)
        if rows is None:
            return []
        return [[self.utc(int(r["time"])), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                 float(r["tick_volume"])] for r in rows]

    def candles(self) -> dict:
        return {f"{plat}|{tf}": self.rates(broker, tf, 300) for plat, broker in self.cfg.symbols.items() for tf in TIMEFRAMES}

    def positions(self) -> list[dict]:
        out = []
        for p in self.mt5.positions_get() or []:
            d = self._obj(p, ["ticket", "type", "volume", "price_open", "price_current", "sl", "tp", "profit", "magic", "comment"])
            d["symbol"] = self.broker_to_platform.get(p.symbol, p.symbol)
            d["time"] = self.utc(p.time)
            out.append(d)
        return out

    def deals(self, days: int = 3) -> list[dict]:
        now = datetime.now(timezone.utc)
        rows = self.mt5.history_deals_get(now - timedelta(days=days), now + timedelta(days=1)) or []
        out = []
        for d in rows:
            x = self._obj(d, ["ticket", "position_id", "entry", "reason", "price", "volume", "profit", "commission", "swap",
                              "fee", "magic", "type"])
            x["symbol"] = self.broker_to_platform.get(d.symbol, d.symbol)
            x["time"] = self.utc(d.time)
            out.append(x)
        return out

    def snapshot(self, include_candles: bool) -> dict:
        self.detect_offset()
        snap = {"bridge_version": VERSION, "utc_offset_seconds": self.offset, "account": self.account(),
                "terminal": self.terminal(), "symbols": self.symbols(), "ticks": self.ticks(),
                "positions": self.positions(), "deals": self.deals()}
        if include_candles:
            snap["candles"] = self.candles()
        return snap

    def upload_history(self) -> None:
        for plat, broker in self.cfg.symbols.items():
            for tf in TIMEFRAMES:
                rows = self.rates(broker, tf, self.cfg.history_bars)
                if rows:
                    res = self.api.post("/mt5/bridge/history", {"symbol": plat, "timeframe": tf, "rows": rows})
                    log.info("History %s %s: %s bars sent, %s new", plat, tf, len(rows), res.get("added"))

    # ------------------------------------------------------------------ execution
    def _fail(self, message: str, retcode: int | None = None) -> dict:
        log.warning("Order refused/failed: %s", message)
        return {"ok": False, "retcode": retcode, "message": message}

    def _filling(self, info) -> int:
        fm = int(getattr(info, "filling_mode", 0) or 0)
        if fm & 1:
            return self.mt5.ORDER_FILLING_FOK
        if fm & 2:
            return self.mt5.ORDER_FILLING_IOC
        return self.mt5.ORDER_FILLING_RETURN

    def execute(self, cmd: dict) -> dict:
        p = cmd["payload"]
        acct = self.mt5.account_info()
        if acct is None:
            return self._fail("MT5 not logged in")
        if acct.trade_mode != 0:
            return self._fail("refused: MT5 account is not a DEMO account (live trading is disabled)")
        term = self.mt5.terminal_info()
        if not term or not term.trade_allowed:
            return self._fail("AutoTrading (Algo Trading) is disabled in the MT5 terminal")
        if cmd["kind"] == "open":
            return self._open(p)
        if cmd["kind"] == "close":
            return self._close(p)
        return self._fail(f"unknown command kind {cmd['kind']}")

    def _open(self, p: dict) -> dict:
        broker = p["broker_symbol"]
        for pos in self.mt5.positions_get(symbol=broker) or []:
            if pos.comment == p["comment"] and pos.magic == p["magic"]:
                return {"ok": True, "message": "already open (idempotent)", "price": pos.price_open, "volume": pos.volume,
                        "position_ticket": pos.ticket}
        info = self.mt5.symbol_info(broker)
        tick = self.mt5.symbol_info_tick(broker)
        if info is None or tick is None:
            return self._fail(f"no quote for {broker}")
        buy = p["side"] == "buy"
        price = tick.ask if buy else tick.bid
        drift = abs(price - p["reference_price"]) / p["reference_price"] * 100
        if drift > p.get("max_price_drift_pct", 0.4):
            return self._fail(f"price moved {drift:.3f}% since approval; not sent")
        request = {"action": self.mt5.TRADE_ACTION_DEAL, "symbol": broker, "volume": float(p["volume"]),
                   "type": self.mt5.ORDER_TYPE_BUY if buy else self.mt5.ORDER_TYPE_SELL, "price": price,
                   "sl": float(p["sl"]), "tp": float(p["tp"]), "deviation": int(p.get("deviation_points", 20)),
                   "magic": int(p["magic"]), "comment": p["comment"][:31], "type_time": self.mt5.ORDER_TIME_GTC,
                   "type_filling": self._filling(info)}
        result = self.mt5.order_send(request)
        if result is None:
            return self._fail(f"order_send returned None: {self.mt5.last_error()}")
        if result.retcode not in DONE_RETCODES:
            return self._fail(f"{result.comment}", result.retcode)
        position_ticket, commission = result.order, 0.0
        deals = self.mt5.history_deals_get(ticket=result.deal) if result.deal else None
        if deals:
            position_ticket, commission = deals[0].position_id, float(deals[0].commission)
        log.info("Opened %s %s %s lots @ %s (SL %s, TP %s)", p["side"], broker, result.volume, result.price, p["sl"], p["tp"])
        return {"ok": True, "retcode": result.retcode, "message": result.comment, "price": result.price, "volume": result.volume,
                "order_ticket": result.order, "deal_ticket": result.deal, "position_ticket": position_ticket,
                "commission": commission}

    def _close(self, p: dict) -> dict:
        rows = self.mt5.positions_get(ticket=int(p["ticket"])) or []
        if not rows:
            return {"ok": True, "message": "position already closed"}
        pos = rows[0]
        if pos.magic != p["magic"]:
            return self._fail("refused: position was not opened by Aegis")
        tick = self.mt5.symbol_info_tick(pos.symbol)
        info = self.mt5.symbol_info(pos.symbol)
        sell = pos.type == self.mt5.POSITION_TYPE_BUY
        request = {"action": self.mt5.TRADE_ACTION_DEAL, "symbol": pos.symbol, "volume": pos.volume, "position": pos.ticket,
                   "type": self.mt5.ORDER_TYPE_SELL if sell else self.mt5.ORDER_TYPE_BUY,
                   "price": tick.bid if sell else tick.ask, "deviation": int(p.get("deviation_points", 50)),
                   "magic": int(p["magic"]), "comment": "aegis:close", "type_time": self.mt5.ORDER_TIME_GTC,
                   "type_filling": self._filling(info)}
        result = self.mt5.order_send(request)
        if result is None or result.retcode not in DONE_RETCODES:
            return self._fail(f"close failed: {getattr(result, 'comment', self.mt5.last_error())}", getattr(result, "retcode", None))
        return {"ok": True, "retcode": result.retcode, "price": result.price, "volume": result.volume,
                "position_ticket": pos.ticket}

    def process_commands(self) -> int:
        cmds = self.api.get("/mt5/bridge/commands").get("commands", [])
        for c in cmds:
            try:
                res = self.execute(c)
            except Exception as exc:  # noqa: BLE001 - report every failure to the server
                res = self._fail(f"bridge exception: {type(exc).__name__}: {exc}")
            self.api.post(f"/mt5/bridge/commands/{c['id']}/result", res)
        return len(cmds)

    # ------------------------------------------------------------------ main loop
    def run(self) -> None:
        self.connect()
        history_done, last_history_try = False, 0.0
        last_snap = last_candles = 0.0
        while True:
            now = self.clock()
            # Re-upload periodically so a restarted server (or a new database) always gets history,
            # and backtests include recent bars. The server ignores bars it already has.
            if history_done and now - last_history_try >= self.cfg.history_refresh_hours * 3600:
                history_done = False
            if not history_done and now - last_history_try >= 60:
                last_history_try = now
                try:
                    self.upload_history()
                    history_done = True
                except (urllib.error.URLError, OSError) as exc:
                    log.warning("History upload failed (retrying in 60s): %s", exc)
            try:
                if now - last_snap >= self.cfg.snapshot_seconds:
                    include = now - last_candles >= self.cfg.candle_seconds
                    self.api.post("/mt5/bridge/snapshot", self.snapshot(include))
                    last_snap = now
                    if include:
                        last_candles = now
                self.process_commands()
            except urllib.error.HTTPError as exc:
                log.error("Server rejected request: HTTP %s %s", exc.code, exc.reason)
                if exc.code == 401:
                    log.error("Bridge token invalid - create a new one in Aegis: Settings -> MT5")
                time.sleep(10)
            except (urllib.error.URLError, OSError) as exc:
                log.warning("Server unreachable: %s (retrying)", exc)
                time.sleep(5)
            except Exception as exc:
                log.exception("Bridge error: %s - reconnecting to MT5", exc)
                time.sleep(5)
                try:
                    self.mt5.shutdown()
                    self.connect()
                except Exception as exc2:  # noqa: BLE001
                    log.error("Reconnect failed: %s", exc2)
            time.sleep(self.cfg.poll_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    problems = cfg.validate()
    if problems:
        for p in problems:
            log.error(p)
        sys.exit(2)
    try:
        import MetaTrader5 as mt5
    except ImportError:
        log.error("The MetaTrader5 package is missing. Run:  pip install -r requirements.txt  (Windows only)")
        sys.exit(2)
    log.info("Aegis MT5 bridge %s -> %s, symbols %s", VERSION, cfg.url, cfg.symbols)
    try:
        Bridge(cfg, mt5).run()
    except KeyboardInterrupt:
        log.info("Stopped.")
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
