from app.config import Settings


def test_list_settings_accept_comma_separated_env(monkeypatch):
    monkeypatch.setenv("WATCHLIST", "XAUUSD, EURUSD")
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example,https://b.example")
    monkeypatch.setenv("NEWS_RSS_FEEDS", "https://www.federalreserve.gov/feeds/press_all.xml")
    s = Settings()
    assert s.watchlist == ["XAUUSD", "EURUSD"]
    assert s.cors_origins == ["https://a.example", "https://b.example"]
    assert len(s.news_rss_feeds) == 1


def test_list_settings_accept_json_and_single_value(monkeypatch):
    monkeypatch.setenv("WATCHLIST", '["BTCUSDT","ETHUSDT"]')
    assert Settings().watchlist == ["BTCUSDT", "ETHUSDT"]
    monkeypatch.setenv("WATCHLIST", "XAUUSD")
    assert Settings().watchlist == ["XAUUSD"]


def test_env_example_parses(monkeypatch):
    from pathlib import Path

    for line in (Path(__file__).resolve().parents[2] / ".env.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v:
                monkeypatch.setenv(k, v)
    s = Settings(_env_file=None)
    assert s.watchlist and s.trading_mode == "paper" and s.live_trading_enabled is False
