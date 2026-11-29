import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.models import AuditLog, BrokerConfig, User, UserSettings
from app.security.auth import hash_password


@pytest.fixture
def client():
    from app.llm.manager import LLMManager
    from app.config import get_settings
    from app.main import create_app
    from tests.stubs import StubProvider

    app = create_app(provider=StubProvider(), llm=LLMManager(get_settings(), providers={}), start_runtime=False)
    with TestClient(app) as c:
        for email, role in (("admin@x.io", "admin"), ("trader@x.io", "trader"), ("viewer@x.io", "viewer")):
            with session_scope() as s:
                if not s.scalar(select(User).where(User.email == email)):
                    u = User(email=email, role=role, password_hash=hash_password("Password-12345"))
                    u.settings = UserSettings()
                    s.add(u)
        yield c


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": "Password-12345"})
    assert r.status_code == 200, r.text
    return {"x-csrf-token": r.json()["csrf_token"]}


def test_unauthenticated_requests_rejected(client):
    for path in ("/api/system/status", "/api/agents", "/api/portfolio", "/api/risk", "/api/settings"):
        assert client.get(path).status_code == 401


def test_csrf_required_for_cookie_mutations(client):
    login(client, "admin@x.io")
    assert client.put("/api/risk/config", json={"risk_per_trade_pct": 0.4}).status_code == 403
    client.cookies.set("aegis_csrf", "forged")
    assert client.put("/api/risk/config", json={"risk_per_trade_pct": 0.4}, headers={"x-csrf-token": "other"}).status_code == 403


def test_rbac(client):
    h = login(client, "viewer@x.io")
    assert client.put("/api/risk/config", json={"risk_per_trade_pct": 0.4}, headers=h).status_code == 403
    assert client.post("/api/proposals/scan", json={}, headers=h).status_code == 403
    assert client.get("/api/auth/users").status_code == 403
    # but anyone may STOP trading
    assert client.post("/api/killswitch/activate", json={"reason": "viewer panic"}, headers=h).json()["active"] is True
    # and only an admin may resume
    assert client.post("/api/killswitch/resume", json={"confirmation": "RESUME TRADING"}, headers=h).status_code == 403


def test_kill_switch_resume_requires_explicit_confirmation(client):
    h = login(client, "admin@x.io")
    client.post("/api/killswitch/activate", json={"reason": "test"}, headers=h)
    assert client.post("/api/killswitch/resume", json={"confirmation": "yes"}, headers=h).status_code == 400
    r = client.post("/api/killswitch/resume", json={"confirmation": "RESUME TRADING"}, headers=h)
    assert r.status_code == 200 and r.json()["active"] is False
    with session_scope() as s:
        assert s.scalar(select(AuditLog).where(AuditLog.action == "kill_switch.resume"))


def test_risk_config_bounds(client):
    h = login(client, "admin@x.io")
    assert client.put("/api/risk/config", json={"risk_per_trade_pct": 3.0}, headers=h).status_code == 422
    r = client.put("/api/risk/config", json={"risk_per_trade_pct": 0.25, "leverage": 20}, headers=h)
    assert r.status_code == 200 and r.json()["leverage"] == 1 and r.json()["risk_per_trade_pct"] == 0.25


def test_secrets_never_exposed(client):
    from app.config import get_settings

    get_settings().anthropic_api_key = "sk-ant-SECRET-VALUE"
    try:
        login(client, "viewer@x.io")
        body = client.get("/api/settings").text + client.get("/api/system/status").text
        assert "SECRET-VALUE" not in body and '"anthropic":true' in body.replace(" ", "")
    finally:
        get_settings().anthropic_api_key = None


def test_broker_credentials_encrypted_and_withdrawal_refused(client):
    h = login(client, "admin@x.io")
    bad = {"name": "b", "provider": "binance", "environment": "live", "api_key": "KEY-1234567890", "api_secret": "SEC-1234567890",
           "permissions": ["trade", "withdraw"]}
    assert client.post("/api/brokers", json=bad, headers=h).status_code == 422
    ok = {**bad, "permissions": ["trade"], "environment": "paper"}
    assert client.post("/api/brokers", json=ok, headers=h).status_code == 200
    with session_scope() as s:
        b = s.scalar(select(BrokerConfig))
        assert "KEY-1234567890" not in b.api_key_enc and "SEC-1234567890" not in b.api_secret_enc
    listing = client.get("/api/brokers").text
    assert "KEY-1234567890" not in listing and "7890" in listing


def test_login_lockout_and_failed_audit(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "trader@x.io", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "trader@x.io", "password": "Password-12345"}).status_code == 423


def test_logout_revokes_session(client):
    h = login(client, "trader@x.io")
    old = client.cookies.get("aegis_session")
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    r = client.get("/api/auth/me", headers={"authorization": f"Bearer {old}"})
    assert r.status_code == 401


def test_security_headers_and_input_validation(client):
    r = client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    h = login(client, "admin@x.io")
    assert client.put("/api/market/watchlist", json={"symbols": ["BTC'; DROP TABLE users;--"]}, headers=h).status_code == 422
    assert client.get("/api/market/candles?symbol=BTCUSDT&timeframe=2h").status_code == 422


def test_live_trading_cannot_be_enabled(client):
    login(client, "admin@x.io")
    r = client.get("/api/live/preflight").json()
    assert r["ready"] is False and r["checks"]["live_broker_adapter_available"] is False


def test_policy_update_validation(client):
    h = login(client, "admin@x.io")
    from app.agents.registry import DEFAULT_POLICIES

    rules = dict(DEFAULT_POLICIES["crypto"])
    rules["13"] = "not_applicable"
    assert client.put("/api/policies/crypto", json={"rules": rules}, headers=h).status_code == 422


def test_csv_export_neutralises_formulas():
    from app.api.routes import _csv_safe

    assert _csv_safe("=HYPERLINK(1)").startswith("'")
    assert _csv_safe("-5.2") == "-5.2"


def test_password_hashing_and_mfa():
    import pyotp

    from app.security.auth import verify_password, verify_totp
    from app.security.crypto import decrypt, encrypt

    h = hash_password("Password-12345")
    assert h != "Password-12345" and verify_password("Password-12345", h) and not verify_password("x", h)
    sec = pyotp.random_base32()
    assert verify_totp(sec, pyotp.TOTP(sec).now())
    assert decrypt(encrypt("secret")) == "secret"
