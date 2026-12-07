# News, calendar and data sources

Status reflects public documentation checked in **December 2026**. This project's build
environment had no outbound access to these hosts, so no feed was fetched live here. Run
`python -m scripts.verify_sources` on your machine; it fetches every configured adapter
once and prints OK / FAIL with the error. Respect each publisher's terms. Most RSS feeds
are licensed for personal, non-commercial use. Nothing here bypasses paywalls, logins or
anti-bot measures, and full articles are never stored or shown — only the title, a short
excerpt and the original link.

## Access summary

| Tier | Source | Integration | Free? | Notes |
|---|---|---|---|---|
| 1 | Federal Reserve | RSS `feeds/press_all.xml`, `feeds/speeches.xml` | Yes | Feed list at federalreserve.gov/feeds (per-official speech feeds also exist) |
| 1 | FRED | API (`fred/releases/dates`, `series/observations`) | Free key | Official release calendar (dates only; standard times applied and noted), actual values for cross-verification, cross-market series |
| 1 | BLS | RSS `feed/bls_latest.rss`; API v2 | Free key | v2: 500 queries/day, 50 series/query, 50 requests/10 s; keys must be renewed yearly. BLS release `.ics` can be added via `CALENDAR_ICS_URLS` |
| 1 | BEA | RSS `apps.bea.gov/rss/rss.xml` | Yes | verify URL |
| 1 | ECB / BoE / BoJ | RSS (press / news / what's new) | Yes | verify URLs |
| 1 | Treasury, Census, IMF, World Bank, CFTC | link / reference | — | Data reaches the engine via FRED series. A COT adapter (CFTC public reporting API) is a suggested addition |
| 2 | World Gold Council, LBMA, CME, Kitco | link only | — | LBMA Gold Price and CME data are licensed; no free redistribution API |
| 3 | Reuters, Bloomberg, AP, FT, WSJ | link only; headlines discoverable through GDELT metadata | — | Paywalled or licensed feeds; never scraped |
| 3 | CNBC, MarketWatch, Yahoo Finance | RSS | Yes (personal use) | verify URLs |
| 4 | Forex Factory | unofficial JSON `nfs.faireconomy.media/ff_calendar_thisweek.json` | Yes | Terms unclear → **opt-in** (`ENABLE_FOREXFACTORY_CALENDAR`). Provides impact plus forecast/previous |
| 4 | Investing.com | link only | — | No API; scraping prohibited |
| 4 | FXStreet | RSS | personal use | verify |
| 4 | Trading Economics | link (paid API) | No | optional paid adapter not included |
| 4 | DailyFX | not integrated | — | site folded into IG |
| 5 | GDELT DOC 2.0 | API ArtList JSON | Yes | Metadata only; about 1 request per 5 s (429 otherwise); `timespan` parameter |
| 5 | Alpha Vantage NEWS_SENTIMENT | API | Free key | **25 requests/day** shared with market data; polled every 2 h |
| 5 | Finnhub market news | API (`/news?category=general|forex`) | Free key | ~60 calls/min (some sources say 50; the limiter uses 50) |
| 5 | NewsAPI | API | Developer plan | **Development only**, 24 h delay, 100 req/day → enabled only when `ENVIRONMENT=development` |
| 5 | Marketaux | API | Free key | 100 req/day, 3 articles/request |

## Market data providers

| Provider | Live signals? | Free tier | Notes |
|---|---|---|---|
| MetaTrader 5 (broker) | **Yes** | Free with broker demo/live account | Windows-only Python package. Your broker's own bid/ask and spread |
| MT5 bridge | **Yes** | — | Same data via a Windows machine on your LAN |
| OANDA v20 | **Yes** | Free practice account | Pricing at most 4 updates/s per instrument; XAU_USD availability depends on legal entity/region |
| Twelve Data | No (reference) | Basic: 8 credits/min, 800/day, non-commercial | Commodities such as gold are listed under paid plans; `/price` has no bid/ask |
| Alpha Vantage | No (reference) | 25 req/day | CURRENCY_EXCHANGE_RATE XAU→USD; FX intraday not assumed free |
| Finnhub | No (reference) | ~60/min | Forex candles may require a paid plan (403 → marked restricted) |

## Reliability weights

Configured in `backend/app/news/sources.py` (0–1). Tier-1 official sources weigh 1.0. Official
primary sources verify a story on their own; otherwise at least 2 independent originating
organisations (tier ≤ 3) are required. Copies of one Reuters/AP/AFP/Bloomberg wire story count as one.

## Event catalogue

FOMC decision/minutes, Fed speeches/testimony, CPI and Core CPI, PPI, PCE and Core PCE, NFP,
unemployment, jobless claims, GDP, retail sales, ISM manufacturing/services, consumer confidence,
JOLTS, Treasury auctions, ECB/BoE/BoJ decisions. Each has a tier and a prior for gold's typical
reaction to a positive surprise; the historical impact analysis measures the actual reaction. Central-bank
gold purchases, geopolitical conflicts, banking crises and inflation expectations are detected in news
text by the sentiment rules.
