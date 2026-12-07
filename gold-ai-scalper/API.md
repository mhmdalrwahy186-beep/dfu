# API reference

Base: `http://127.0.0.1:8000`. Interactive OpenAPI docs: `/api/docs` (disabled in production).
Every endpoint except `/api/health` needs `Authorization: Bearer <token>` (Firebase ID token or
local token). **A** = admin only. Times are ISO-8601 UTC.

## Core & market
| Method | Path | |
|---|---|---|
| GET | `/api/health` | public liveness |
| GET | `/api/auth/me` | identity and role |
| WS | `/ws` | send `{"token": "..."}` first; receives `tick`, `decision`, `signal`, `signal_update`, `health` |
| GET | `/api/market/status` | data quality, last tick, providers, spread stats, market hours/session, validation reports |
| GET | `/api/market/candles?tf=M5&limit=300` | closed candles from the active provider, with `data_class` label |
| GET | `/api/market/sessions?day=YYYY-MM-DD` | session and kill-zone windows (UTC), enabled sessions |
| GET | `/api/market/providers` | provider capabilities and health, stored datasets |
| POST A | `/api/market/providers/reconnect` | reconnect providers |
| POST A | `/api/market/import` | multipart CSV import (`file`, `name`, `timeframe`, `server_utc_offset_hours`, `point`) |
| GET | `/api/analysis/latest` | latest multi-timeframe analysis and engine decision (gates, candidates) |
| POST A | `/api/analysis/run` | run analysis now |
| GET | `/api/analysis/candidates?limit=50` | recent scored setups including rejected ones |
| GET | `/api/crossmarket` | relationships, regimes, BUY/SELL views |

## Signals, news, calendar, risk
| Method | Path | |
|---|---|---|
| GET | `/api/signals?limit&offset&status&direction&strategy&start&end` | paginated history (`status=open` for all open) |
| GET | `/api/signals/active` | open signals |
| GET | `/api/signals/export.csv` | CSV export |
| GET | `/api/signals/{id}` | signal with timeline |
| POST A | `/api/signals/{id}/cancel` | `{"reason": "..."}` |
| GET | `/api/news?limit&offset&impact&category&sentiment&official&verified` | news center |
| GET | `/api/news/sources` | source registry and adapter status |
| GET | `/api/news/sentiment` | 24 h distribution, BUY/SELL views, timeline |
| GET | `/api/news/impact?days=30` | historical news-impact analysis |
| GET | `/api/calendar?days_back&days_ahead` | events, calendar availability, active blackout |
| POST A | `/api/calendar/events` | add a manual event (source URL required) |
| GET | `/api/performance?days=30` | engine-signal metrics with breakdowns |
| POST | `/api/risk/calculate` | position size, net R:R |

## Research
| Method | Path | |
|---|---|---|
| GET | `/api/datasets` | stored candle datasets |
| POST A | `/api/backtests` | `{provider,start,end,spread,latency_seconds,eval_timeframe,news_mode,initial_balance}` → job id |
| GET | `/api/backtests` · `/api/backtests/{id}` | jobs, full result (metrics, trades, Monte Carlo, assumptions) |
| POST A | `/api/backtests/walk-forward` | same body plus `folds` |
| GET | `/api/paper/account` · `/api/paper/trades` · `/api/paper/performance` | paper trading |
| POST A | `/api/paper/trades/{id}/notes` · `/api/paper/reset` | journal note; reset (`confirm:"RESET"`) |
| GET | `/api/ml/models` · `/api/ml/drift` | registry, validation, importance, drift |
| POST A | `/api/ml/train` · `/api/ml/models/{v}/promote` · `/api/ml/rollback` | lifecycle (forced promotion needs `confirm:"FORCE"`) |
| GET | `/api/reports?kind=` · `/api/reports/{id}.csv` · `/api/reports/{id}.pdf` | reports |
| POST A | `/api/reports/generate` | `{kind, send_telegram}` |

## Administration
| Method | Path | |
|---|---|---|
| GET | `/api/settings` | runtime trading settings |
| PATCH A | `/api/settings` | partial update (validated, audited) |
| POST A | `/api/admin/kill-switch` | `{on, reason}` |
| GET A | `/api/admin/validation-summary` | evidence before approval |
| POST A | `/api/admin/approve-notifications` | `{approve, confirm:"I HAVE VALIDATED THE SYSTEM"}` |
| GET | `/api/system/health` | components, resources, availability |
| GET A | `/api/system/logs` · `/api/system/audit` · `/api/system/notifications` | logs |
| GET A | `/api/admin/config` | configured integrations (booleans) and free-tier warnings |

Errors: `401` unauthenticated, `403` role, `404`, `409` state conflict (e.g. a model that failed
its validation gates), `422` validation, `429` rate limited, `500` internal (details in server logs only).
