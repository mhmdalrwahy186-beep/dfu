"""API, security, Telegram, Firestore quota and integration tests (TEST DOUBLES only)."""
import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.db import Database
from app.core.security import sha256_hex
from app.core.timeutils import UTC, iso, utcnow
from app.data.storage import MarketStore
from app.domain import DataClass, Tick
from app.firebase.sync import FirestoreSync, QuotaGuard
from app.main import create_app
from app.news.engine import NewsEngine
from app.services.container import Container
from app.telegram.bot import TelegramBot
from tests.test_market_data import FakeProvider

ADMIN, VIEWER = "admin-token-" + "x" * 40, "viewer-token-" + "y" * 40


@pytest.fixture
def container(tmp_path):
    s = Settings(environment="test", run_engine=False, data_dir=tmp_path, auth_mode="local",
                 local_admin_token_sha256=sha256_hex(ADMIN), local_viewer_token_sha256=sha256_hex(VIEWER),
                 telegram_admin_ids=[111], firestore_sync_enabled=False, fred_api_key=None)
    db = Database(tmp_path / "app.db")
    return Container(s, db=db, store=MarketStore(tmp_path / "m.db"), providers=[FakeProvider("fake")],
                     news=NewsEngine(db, [], []))


@pytest.fixture
def client(container):
    app = create_app(container.settings, container)
    with TestClient(app) as c:
        yield c


def h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_public_health_and_auth_required(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/signals").status_code == 401
    assert client.get("/api/signals", headers=h("wrong")).status_code == 401
    r = client.get("/api/signals", headers=h(VIEWER))
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/api/auth/me", headers=h(ADMIN)).json()["role"] == "admin"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_viewer_cannot_use_admin_endpoints(client):
    assert client.patch("/api/settings", json={"kill_switch": True}, headers=h(VIEWER)).status_code == 403
    assert client.post("/api/admin/kill-switch", json={"on": True}, headers=h(VIEWER)).status_code == 403
    assert client.get("/api/system/audit", headers=h(VIEWER)).status_code == 403


def test_settings_patch_validation_and_audit(client, container):
    r = client.patch("/api/settings", json={"risk": {"max_signals_per_day": 4}}, headers=h(ADMIN))
    assert r.status_code == 200 and r.json()["risk"]["max_signals_per_day"] == 4
    assert client.patch("/api/settings", json={"scoring": {"momentum": 40}}, headers=h(ADMIN)).status_code == 422
    assert client.patch("/api/settings", json={"notifications": {"production_approved": True}},
                        headers=h(ADMIN)).status_code == 422
    actions = [a["action"] for a in client.get("/api/system/audit", headers=h(ADMIN)).json()["items"]]
    assert "settings_changed" in actions and "auth_failed" not in actions


def test_kill_switch_and_approval_flow(client, container):
    assert client.post("/api/admin/kill-switch", json={"on": True, "reason": "test"}, headers=h(ADMIN)).status_code == 200
    assert container.settings_store.get().kill_switch
    assert client.post("/api/admin/approve-notifications", json={"approve": True, "confirm": "yes"},
                       headers=h(ADMIN)).status_code == 422
    r = client.post("/api/admin/approve-notifications", json={"approve": True, "confirm": "I HAVE VALIDATED THE SYSTEM"},
                    headers=h(ADMIN))
    assert r.status_code == 200 and r.json()["effective"] is False  # still paper mode without channel/live mode


def test_risk_calculator_and_input_validation(client):
    r = client.post("/api/risk/calculate", json={"balance": 10000, "risk_pct": 1, "entry": 2400, "stop_loss": 2396,
                                                 "take_profit": 2408}, headers=h(VIEWER))
    assert r.status_code == 200 and r.json()["actual_risk"] <= 100 and r.json()["rr_net"] < r.json()["rr_gross"]
    assert client.post("/api/risk/calculate", json={"balance": -5, "risk_pct": 1, "entry": 1, "stop_loss": 2},
                       headers=h(VIEWER)).status_code == 422
    assert client.get("/api/signals?direction=HOLD", headers=h(VIEWER)).status_code == 422


def test_admin_config_never_returns_secrets(client):
    body = client.get("/api/admin/config", headers=h(ADMIN)).text
    assert ADMIN not in body and sha256_hex(ADMIN) not in body


def test_reports_csv_pdf(client):
    r = client.post("/api/reports/generate", json={"kind": "daily"}, headers=h(ADMIN)).json()
    assert r["counts"]["total"] == 0
    assert client.get(f"/api/reports/{r['id']}.csv", headers=h(VIEWER)).text.startswith("field,value")
    pdf = client.get(f"/api/reports/{r['id']}.pdf", headers=h(VIEWER))
    assert pdf.content[:4] == b"%PDF"


def test_rate_limit(container):
    container.settings.rate_limit_per_minute, container.settings.rate_limit_burst = 60, 3
    app = create_app(container.settings, container)
    with TestClient(app) as c:
        codes = [c.get("/api/signals", headers=h(VIEWER)).status_code for _ in range(6)]
    assert 429 in codes


def test_websocket_requires_token(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"token": "nope"})
        assert ws.receive_json()["type"] == "error"
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"token": VIEWER})
        assert ws.receive_json()["type"] == "hello"


@pytest.mark.asyncio
async def test_signal_tracking_updates_paper_account(container):
    await container.data.start()
    now = utcnow()
    s = {"id": "GAS-T1", "symbol": "XAUUSD", "direction": "BUY", "entry": 2400.5, "entry_zone": [2400.0, 2400.5],
         "stop_loss": 2397.0, "tp1": 2404.0, "tp2": 2407.5, "tp3": 2411.0, "risk_points": 3.5, "rr": [1, 2, 3],
         "rr_net": [0.8, 1.6, 2.4], "score": 90, "strategy": "test", "session": "london", "status": "ready",
         "created_at": iso(now), "expires_at": iso(now + timedelta(minutes=30)), "max_close_at": iso(now + timedelta(hours=4)),
         "data_class": "live", "provider": "fake", "origin": "engine", "fill_price": None, "realized_r": 0.0,
         "remaining_weight": 1.0, "tp_hits": 0, "recommended_risk": {"risk_per_trade_pct": 0.5}}
    container.repo.save(s)
    await container.track_signals(Tick("XAUUSD", now, 2400.2, 2400.5, "fake", DataClass.LIVE), now)
    assert container.repo.get("GAS-T1")["status"] == "active"
    await container.track_signals(Tick("XAUUSD", now, 2404.1, 2404.4, "fake", DataClass.LIVE), now)
    await container.track_signals(Tick("XAUUSD", now, 2396.9, 2397.2, "fake", DataClass.LIVE), now)
    sig = container.repo.get("GAS-T1")
    assert sig["status"] == "stop_loss_reached" and len(container.repo.updates("GAS-T1")) == 3
    trades = container.paper.trades()
    assert trades and trades[0]["status"] == "closed"
    # a signal from another venue is never tracked with this provider's prices
    s2 = dict(s, id="GAS-T2", provider="other", status="ready")
    container.repo.save(s2)
    await container.track_signals(Tick("XAUUSD", now, 2400.2, 2400.5, "fake", DataClass.LIVE), now)
    assert container.repo.get("GAS-T2")["status"] == "ready"


@pytest.mark.asyncio
async def test_run_analysis_without_data_is_no_trade(container):
    await container.data.start()
    d = await container.run_analysis()
    assert d["decision"] == "NO_TRADE" and d["signal"] is None


# ---------------------------------------------------------------- telegram
@pytest.mark.asyncio
@respx.mock
async def test_telegram_admin_commands_restricted(tmp_db):
    route = respx.post(url__regex=r"https://api\.telegram\.org/bot.*/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {}}))
    bot = TelegramBot("123:ABC", [111], tmp_db, httpx.AsyncClient())
    calls = []

    async def handler(cmd, args, uid, admin):
        calls.append((cmd, admin))
        return "ok"

    upd = lambda uid, text: {"update_id": 1, "message": {"text": text, "from": {"id": uid}, "chat": {"id": uid}}}  # noqa: E731
    assert "restricted" in await bot.handle_update(upd(999, "/pause"), handler)
    assert calls == []
    assert await bot.handle_update(upd(111, "/pause"), handler) == "ok"
    assert await bot.handle_update(upd(999, "/gold"), handler) == "ok"
    assert "Unknown" in await bot.handle_update(upd(999, "/buy"), handler)
    assert route.called
    logs = tmp_db.query("SELECT * FROM notification_logs")
    assert logs and all("ABC" not in (l["error"] or "") for l in logs)


@pytest.mark.asyncio
@respx.mock
async def test_telegram_retries_after_429(tmp_db):
    respx.post(url__regex=r".*/sendMessage").mock(side_effect=[
        httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 0}}),
        httpx.Response(200, json={"ok": True})])
    bot = TelegramBot("1:A", [], tmp_db, httpx.AsyncClient())
    assert await bot.send(5, "hi")


def test_telegram_message_escapes_html():
    from app.telegram.formatter import signal_message

    s = {"id": "X<1>", "direction": "BUY", "entry_zone": [1, 2], "stop_loss": 0.5, "tp1": 3, "tp2": 4, "tp3": 5,
         "rr_net": [1, 2, 3], "score": 90, "session": "london", "strategy_label": "<b>evil</b>", "status": "ready",
         "expires_at": iso(utcnow()), "technical_explanation": ["<script>x</script>"],
         "recommended_risk": {"risk_per_trade_pct": 0.5}, "news_risk": "low", "spread_at_creation": 0.2}
    msg = signal_message(s, "https://example.invalid", paper=True)
    assert "<script>" not in msg and "&lt;b&gt;evil" in msg and "PAPER" in msg


# ---------------------------------------------------------------- firestore
class FakeDoc:
    def __init__(self, store, key):
        self.store, self.key = store, key

    def set(self, data, merge=True):
        self.store[self.key] = data


class FakeCollection:
    def __init__(self, store, name):
        self.store, self.name = store, name

    def document(self, doc_id):
        return FakeDoc(self.store, f"{self.name}/{doc_id}")


class FakeFirestore:
    def __init__(self):
        self.data = {}

    def collection(self, name):
        return FakeCollection(self.data, name)


def test_firestore_quota_guard_blocks_writes():
    fs = FirestoreSync(FakeFirestore(), QuotaGuard(write_budget=3, read_budget=10))
    assert fs.signal({"id": "a", "features": {"x": 1}}) and "features" not in fs.client.data["signals/a"]
    assert fs.signal({"id": "b"})
    assert not fs.snapshot({"bid": 1})  # low priority stops at 70 % of budget
    assert fs.signal({"id": "c"})
    assert not fs.signal({"id": "d"})
    assert fs.status()["quota"]["blocked_writes"] >= 2


# ----------------------------------------------------------- no execution
EXECUTION_PATTERNS = re.compile(r"\b(order_send|order_check|order_calc|positions_get|position_close|OrderSend|"
                                r"TRADE_ACTION_|/v3/accounts/[^\"']*/orders|/trades/[^\"']*/close|withdraw)", re.I)


def test_no_trade_execution_code_anywhere():
    root = Path(__file__).resolve().parents[2]
    offenders = []
    for path in list((root / "backend" / "app").rglob("*.py")) + list((root / "mt5_bridge").rglob("*.py")):
        if EXECUTION_PATTERNS.search(path.read_text(encoding="utf-8")):
            offenders.append(str(path))
    assert offenders == []


def test_throttles_do_not_drop_first_event_shortly_after_boot(monkeypatch, tmp_db):
    """time.monotonic() counts from machine boot; a fresh machine (e.g. a CI runner)
    may report < 60 s. The first snapshot / request must never be throttled."""
    import asyncio
    import time

    monkeypatch.setattr(time, "monotonic", lambda: 10.0)
    fs = FirestoreSync(FakeFirestore(), QuotaGuard(100, 100))
    assert fs.snapshot({"bid": 1})
    assert not fs.snapshot({"bid": 2})  # second one inside the interval is throttled

    from app.news.adapters.base import BaseAdapter

    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    bot = TelegramBot("1:A", [], tmp_db, httpx.AsyncClient())
    asyncio.run(bot._throttle("chat"))
    a = BaseAdapter(httpx.AsyncClient())

    class R:
        status_code = 200

    async def fake_get(url, params=None):
        return R()

    a.client.get = fake_get
    asyncio.run(a.polite_get("https://example.invalid", min_gap=6.0))
    assert slept == []
