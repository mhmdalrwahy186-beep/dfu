"""Runtime-tunable trading configuration.

Every number here is an *initial experimental default*, deliberately
conservative. They are not optimized values; use the backtesting and
walk-forward tools to evaluate and change them. Changes are validated,
persisted in SQLite and written to the audit log.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.core.db import Database, dumps, loads
from app.core.timeutils import iso, utcnow


class ScoringWeights(BaseModel):
    market_direction: float = 15
    market_structure: float = 15
    liquidity: float = 15
    entry_zone: float = 15
    momentum: float = 10
    news_sentiment: float = 10
    cross_market: float = 10
    risk_reward: float = 10

    @model_validator(mode="after")
    def _sum_100(self):
        total = sum(self.model_dump().values())
        if abs(total - 100) > 1e-6:
            raise ValueError(f"scoring weights must sum to 100 (got {total})")
        return self


class ScoringThresholds(BaseModel):
    very_strong: float = 90
    strong: float = 85  # minimum score to publish a READY signal
    watch: float = 70  # 70..strong -> WAIT for confirmation (not published as trade)
    # fraction of a component's points granted when its data is unavailable but
    # the component is non-critical (cross-market). 0 = maximally conservative.
    unavailable_fraction: float = 0.3

    @model_validator(mode="after")
    def _ordered(self):
        if not (0 <= self.watch < self.strong <= self.very_strong <= 100):
            raise ValueError("thresholds must satisfy 0 <= watch < strong <= very_strong <= 100")
        if not 0 <= self.unavailable_fraction <= 0.5:
            raise ValueError("unavailable_fraction must be within [0, 0.5]")
        return self


class RiskSettings(BaseModel):
    min_rr_tp1: float = Field(1.0, ge=0.5, le=5)
    min_rr_tp2: float = Field(1.3, ge=0.8, le=10)  # NET of costs
    tp_r_multiples: tuple[float, float, float] = (1.0, 2.0, 3.0)
    # fraction of the position closed at TP1/TP2/TP3 (used for outcome accounting)
    tp_close_fractions: tuple[float, float, float] = (0.5, 0.3, 0.2)
    atr_sl_multiplier: float = Field(1.2, ge=0.3, le=5)  # minimum SL distance in ATR(M5)
    sl_buffer_atr: float = Field(0.15, ge=0, le=2)  # buffer beyond structural invalidation
    max_sl_points: float = Field(12.0, gt=0, le=60)  # USD per oz; reject (never widen) beyond
    min_sl_points: float = Field(1.5, gt=0, le=20)
    max_spread_points: float = Field(0.50, gt=0, le=5)  # USD per oz
    max_spread_atr_fraction: float = Field(0.25, gt=0, le=2)
    slippage_points: float = Field(0.10, ge=0, le=5)
    commission_per_lot_round_turn: float = Field(7.0, ge=0, le=100)  # account currency
    contract_size: float = Field(100.0, gt=0)  # oz per lot (verify with broker)
    risk_per_trade_pct: float = Field(0.5, gt=0, le=3)
    max_daily_risk_pct: float = Field(2.0, gt=0, le=10)
    max_signals_per_day: int = Field(6, ge=1, le=50)
    consecutive_loss_cooldown: int = Field(3, ge=1, le=20)
    cooldown_minutes: int = Field(120, ge=5, le=1440)
    duplicate_window_minutes: int = Field(30, ge=1, le=600)
    duplicate_price_atr: float = Field(1.0, ge=0, le=10)
    max_atr_m5_points: float = Field(12.0, gt=0, le=100)  # excessive volatility filter
    min_atr_m5_points: float = Field(0.6, gt=0, le=20)  # low liquidity / dead market filter
    signal_ttl_minutes: int = Field(30, ge=1, le=480)  # time to reach entry
    max_trade_minutes: int = Field(240, ge=5, le=2880)
    max_tick_age_seconds: float = Field(15, gt=0, le=600)
    min_seconds_after_open: int = Field(900, ge=0, le=14400)
    min_seconds_before_close: int = Field(1800, ge=0, le=14400)
    max_open_signals: int = Field(2, ge=1, le=10)

    @model_validator(mode="after")
    def _check(self):
        if abs(sum(self.tp_close_fractions) - 1.0) > 1e-6:
            raise ValueError("tp_close_fractions must sum to 1")
        a, b, c = self.tp_r_multiples
        if not (0 < a < b < c):
            raise ValueError("tp_r_multiples must be increasing")
        if self.min_sl_points >= self.max_sl_points:
            raise ValueError("min_sl_points must be < max_sl_points")
        return self


class NewsSettings(BaseModel):
    # minutes before / after an event by impact level
    blackout_high_before: int = 30
    blackout_high_after: int = 30
    blackout_medium_before: int = 10
    blackout_medium_after: int = 10
    blackout_tier1_before: int = 45  # FOMC/NFP/CPI
    blackout_tier1_after: int = 60
    # extend the post-event blackout while ATR(M1) stays above this multiple of
    # its 60-bar median (volatility-aware blackout end).
    volatility_extension_atr_mult: float = 2.0
    max_volatility_extension_minutes: int = 60
    require_calendar: bool = True  # reject signals if calendar data is unavailable
    calendar_max_age_hours: float = 24
    breaking_news_pause_minutes: int = 20


class SessionSettings(BaseModel):
    asian: bool = False
    london: bool = True
    new_york: bool = True
    overlap: bool = True
    allow_outside_sessions: bool = False


class StrategyToggle(BaseModel):
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)


class StrategySettings(BaseModel):
    liquidity_sweep_reversal: StrategyToggle = StrategyToggle()
    trend_pullback_ote: StrategyToggle = StrategyToggle()
    breakout_retest: StrategyToggle = StrategyToggle()
    mean_reversion: StrategyToggle = StrategyToggle(enabled=False)
    intrabar_confirmation: bool = False  # closed candles only unless explicitly enabled


class MLSettings(BaseModel):
    use_model: bool = False  # rule-based baseline until a model passes validation
    min_probability: float = Field(0.55, ge=0.5, le=0.95)
    model_score_weight: float = Field(0.0, ge=0, le=0.5)  # blend into score once validated


class NotificationSettings(BaseModel):
    production_approved: bool = False
    approved_by: str | None = None
    approved_at: str | None = None
    send_price_approaching: bool = True
    approaching_distance_atr: float = 0.3
    send_news_alerts: bool = True
    daily_report_hour_muscat: int = Field(23, ge=0, le=23)
    weekly_report_weekday: int = Field(5, ge=0, le=6)  # Saturday (Mon=0)


class TradingSettings(BaseModel):
    scoring: ScoringWeights = ScoringWeights()
    thresholds: ScoringThresholds = ScoringThresholds()
    risk: RiskSettings = RiskSettings()
    news: NewsSettings = NewsSettings()
    sessions: SessionSettings = SessionSettings()
    strategies: StrategySettings = StrategySettings()
    ml: MLSettings = MLSettings()
    notifications: NotificationSettings = NotificationSettings()
    kill_switch: bool = False
    kill_switch_reason: str | None = None
    signals_paused: bool = False  # /pause from Telegram (softer than kill switch)


SETTINGS_KEY = "trading_settings"


class SettingsStore:
    def __init__(self, db: Database):
        self.db = db
        self._cache: TradingSettings | None = None

    def get(self) -> TradingSettings:
        if self._cache is None:
            row = self.db.one("SELECT value FROM settings WHERE key=?", (SETTINGS_KEY,))
            data = loads(row["value"], {}) if row else {}
            try:
                self._cache = TradingSettings.model_validate(data)
            except Exception:
                self._cache = TradingSettings()
        return self._cache

    def save(self, settings: TradingSettings, actor: str) -> TradingSettings:
        settings = TradingSettings.model_validate(settings.model_dump())
        self.db.execute(
            "INSERT INTO settings(key,value,updated_at,updated_by) VALUES(?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
            (SETTINGS_KEY, dumps(settings.model_dump()), iso(utcnow()), actor),
        )
        self._cache = settings
        return settings

    def patch(self, patch: dict[str, Any], actor: str) -> TradingSettings:
        merged = _deep_merge(self.get().model_dump(), patch)
        return self.save(TradingSettings.model_validate(merged), actor)


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out
