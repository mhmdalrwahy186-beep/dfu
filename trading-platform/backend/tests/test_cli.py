import hashlib

import pytest

from app import cli
from app.config import get_settings
from app.services import state


def test_create_admin_from_env_and_weak_password(monkeypatch, capsys):
    monkeypatch.setenv("PW", "Gold-Trader-2026")
    with pytest.raises(SystemExit) as e:
        cli.main(["create-admin", "Me@Example.com", "--password-env", "PW"])
    assert e.value.code == 0 and "created" in capsys.readouterr().out
    monkeypatch.setenv("PW", "short")
    with pytest.raises(SystemExit) as e:
        cli.main(["create-admin", "x@example.com", "--password-env", "PW"])
    assert e.value.code == 1


def test_bridge_token_is_stored_hashed(capsys):
    with pytest.raises(SystemExit):
        cli.main(["bridge-token"])
    token = capsys.readouterr().out.strip().splitlines()[-1]
    assert token.startswith("aegis_")
    assert state.get_state("mt5_bridge_token")["hash"] == hashlib.sha256(token.encode()).hexdigest()


def test_set_execution(monkeypatch):
    monkeypatch.setattr(get_settings(), "market_data_provider", "mt5")
    with pytest.raises(SystemExit) as e:
        cli.main(["set-execution", "--venue", "mt5", "--mode", "manual"])
    assert e.value.code == 0 and state.get_state("execution") == {"venue": "mt5", "mode": "manual"}
