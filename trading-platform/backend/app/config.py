"""Central configuration.

All secrets come from environment variables (or a secret manager that injects them).
Nothing in this module is ever sent to the frontend; see ``public_settings`` for the
safe subset exposed through the API.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Application -----------------------------------------------------------------
    app_name: str = "VX Trading"
    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./aegis.db"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    # Secret used to sign session tokens. MUST be set in production.
    secret_key: str = Field(default="dev-insecure-change-me-dev-insecure-change-me", min_length=32)
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt stored broker / API credentials.
    credentials_encryption_key: str | None = None
    access_token_minutes: int = 60
    cookie_secure: bool = False
    rate_limit_per_minute: int = 240
    login_rate_limit_per_minute: int = 10

    # --- Market data -----------------------------------------------------------------
    # "binance" = real public Binance market data (no key needed for market data).
    # "simulated" = explicit opt-in synthetic data, labelled SIMULATED everywhere.
    #               It is NEVER used as a fallback when a real provider fails.
    # "mt5" = MetaTrader 5 via the Windows-side bridge (mt5-bridge/aegis_mt5_bridge.py).
    # "twelvedata" / "oanda" = forex & gold (XAUUSD) quotes from a data API: no Windows / MT5 needed
    #               (used by the Linux "signals only" server, see docs/VPS_AR.md).
    market_data_provider: Literal["binance", "mt5", "simulated", "twelvedata", "oanda"] = "binance"
    twelvedata_api_key: str | None = None
    twelvedata_daily_credits: int = 800       # free plan: 800 credits/day, 8/minute
    twelvedata_minute_credits: int = 8
    oanda_api_token: str | None = None
    oanda_environment: Literal["practice", "live"] = "practice"  # data only: this platform never trades on OANDA
    # Twelve Data returns a price without bid/ask, so the spread is a declared ASSUMPTION used for costs.
    # Set it to your broker's typical spread as a percentage of price (0.01 = 0.01 %).
    assumed_spread_pct: float = 0.01
    # Lot conversion for signals when no MT5 terminal is connected (gold: 1 lot = 100 oz on most brokers).
    signal_contract_size_metals: float = 100.0
    signal_contract_size_forex: float = 100000.0
    signal_lot_step: float = 0.01
    # Zero-touch signals server (set by deploy/vps-install.sh after the owner's answers):
    # broker names shown in signals, e.g. "XAUUSD:XAUUSDm"; automatic weekly validation; sell signals.
    broker_symbols: Annotated[list[str], NoDecode] = []
    signals_auto_validate: bool = False
    signals_allow_sell: bool = False
    binance_rest_url: str = "https://api.binance.com"
    binance_futures_url: str = "https://fapi.binance.com"
    binance_ws_url: str = "wss://stream.binance.com:9443"
    watchlist: Annotated[list[str], NoDecode] = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
    primary_timeframe: str = "1h"
    stale_data_seconds: int = 120
    scan_interval_seconds: int = 300

    # --- Intelligence sources (all optional; disconnected state when absent) ----------
    x_bearer_token: str | None = None
    x_api_base: str = "https://api.x.com/2"
    news_rss_feeds: Annotated[list[str], NoDecode] = []
    economic_calendar_url: str | None = None
    fear_greed_url: str = "https://api.alternative.me/fng/"
    fred_api_key: str | None = None
    etherscan_api_key: str | None = None
    whale_alert_api_key: str | None = None

    # --- AI providers (optional) -----------------------------------------------------
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.0-flash"
    local_llm_url: str | None = None  # e.g. http://localhost:11434 (Ollama)
    local_llm_model: str = "llama3.1"
    ai_daily_budget_usd: float = 5.0
    ai_monthly_budget_usd: float = 100.0

    # --- Trading ---------------------------------------------------------------------
    trading_mode: Literal["paper", "live"] = "paper"
    # Live trading needs BOTH this flag and an explicit authorization recorded in the DB.
    live_trading_enabled: bool = False
    paper_starting_balance: float = 1000.0
    # MT5 bridge: seconds without a snapshot before the bridge counts as offline
    mt5_bridge_stale_seconds: int = 60
    # Unique identifier stamped on every MT5 order this platform sends (distinguishes it from manual trades)
    mt5_magic: int = 26112601
    agent_timeout_seconds: float = 20.0
    approval_ttl_seconds: int = 300

    # --- Notifications (optional) ----------------------------------------------------
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    discord_webhook_url: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    notify_email_to: str | None = None

    # --- Bootstrap admin (only used when no users exist) -----------------------------
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    # --- Background worker -----------------------------------------------------------
    run_background_worker: bool = True

    @field_validator("watchlist", "cors_origins", "news_rss_feeds", "broker_symbols", mode="before")
    @classmethod
    def _split_csv(cls, v):  # allow comma separated env vars
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    def validate_for_production(self) -> list[str]:
        problems = []
        if self.environment == "production":
            if self.secret_key.startswith("dev-insecure"):
                problems.append("SECRET_KEY must be set to a strong random value in production")
            if not self.credentials_encryption_key:
                problems.append("CREDENTIALS_ENCRYPTION_KEY must be set in production")
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true in production (HTTPS)")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
