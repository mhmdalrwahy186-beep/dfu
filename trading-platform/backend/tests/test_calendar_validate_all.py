import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import session_scope
from app.models import EconomicEvent, StrategyVersion, User, UserSettings
from app.security.auth import hash_password

FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


@pytest.fixture
def client():
    from app.config import get_settings
    from app.llm.manager import LLMManager
    from app.main import create_app
    from app.market.simulated import SimulatedProvider

    app = create_app(provider=SimulatedProvider(), llm=LLMManager(get_settings(), providers={}), start_runtime=False)
    with TestClient(app) as c:
        with session_scope() as s:
            u = User(email="a@x.io", role="admin", password_hash=hash_password("Password-12345"))
            u.settings = UserSettings()
            s.add(u)
        csrf = c.post("/api/auth/login", json={"email": "a@x.io", "password": "Password-12345"}).json()["csrf_token"]
        c.headers.update({"x-csrf-token": csrf})
        yield c


def ff_rows():
    soon = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    return [{"title": "CPI m/m", "country": "USD", "date": soon.astimezone().isoformat(), "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
            {"title": "Bank Holiday", "country": "GBP", "date": soon.isoformat(), "impact": "Holiday", "forecast": "", "previous": ""}]


def test_calendar_feed_from_dashboard(client):
    assert client.put("/api/settings/calendar-url", json={"url": "http://insecure.example/feed.json"}).status_code == 422
    with respx.mock() as mock:
        route = mock.get(FEED).mock(return_value=httpx.Response(200, json=ff_rows()))
        r = client.put("/api/settings/calendar-url", json={"url": FEED})
        assert r.status_code == 200 and r.json()["refresh"]["added"] == 2
        # a second refresh within the hour is skipped (polite polling)
        from app.runtime import get_runtime

        import asyncio
        res = asyncio.run(get_runtime().calendar.refresh())
        assert res.get("skipped") and route.call_count == 1
    with session_scope() as s:
        cpi = s.scalar(select(EconomicEvent).where(EconomicEvent.title == "CPI m/m"))
        assert cpi.impact == "high" and cpi.country == "USD"
        assert s.scalar(select(EconomicEvent.impact).where(EconomicEvent.title == "Bank Holiday")) == "low"
    assert client.get("/api/intel/status").json()["calendar"]["feed_url"] == FEED


def test_validate_all_runs_every_strategy(client):
    r = client.post("/api/strategies/validate-all", json={"symbol": "BTCUSDT", "days": 60})
    assert r.status_code == 200, r.text
    job = r.json()["job_id"]
    assert client.post("/api/strategies/validate-all", json={"symbol": "BTCUSDT", "days": 60}).status_code == 409
    for _ in range(240):
        st = client.get(f"/api/strategies/validate-all/{job}").json()
        if st["status"] != "running":
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    from app import strategies

    assert {x["strategy"] for x in st["results"]} == set(strategies.SPECS)
    assert all(x["status"] in ("failed", "awaiting_approval", "error") for x in st["results"])
    assert st["data_source"] == "SIMULATED"
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(StrategyVersion)) >= len(strategies.SPECS) - 1
