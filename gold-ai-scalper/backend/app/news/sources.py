"""News source registry: tiers, reliability weights, access method, licensing.

``access`` values:
* ``rss``  — official/authorised RSS or Atom feed (configurable URL)
* ``api``  — official API (key may be required)
* ``ics``  — official iCalendar release schedule
* ``link`` — no free, permitted machine access. The source is shown as a
  reference/link only. Articles from it may still be *discovered* through
  GDELT metadata (title + URL only). It is never scraped.

``feed_status``: ``documented`` = URL taken from the publisher's own feed
listing; ``verify`` = URL believed correct but must be checked by the operator
with ``python -m scripts.verify_sources`` (this project's build environment
had no outbound access to these hosts, so nothing here is claimed as tested
live). Every feed is fetched with a descriptive User-Agent and polite
intervals; respect each publisher's terms (most RSS feeds are for personal,
non-commercial use).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    tier: int  # 1 official, 2 gold/commodity, 3 trusted media, 4 calendars, 5 aggregators
    reliability: float  # 0..1 weighting in aggregation
    homepage: str
    access: str
    official: bool = False
    domains: tuple[str, ...] = ()
    feeds: tuple[str, ...] = ()
    feed_status: str = "verify"
    country: str | None = None
    default_category: str = "other"
    licence: str = ""
    enabled: bool = True
    poll_minutes: int = 10
    notes: str = ""


SOURCES: list[Source] = [
    # ---------------------------------------------------------------- tier 1
    Source("fed", "Federal Reserve", 1, 1.0, "https://www.federalreserve.gov", "rss", True, ("federalreserve.gov",),
           ("https://www.federalreserve.gov/feeds/press_all.xml", "https://www.federalreserve.gov/feeds/speeches.xml"),
           "documented", "US", "central_bank", "US government work; public domain", poll_minutes=5),
    Source("fred", "FRED (St. Louis Fed)", 1, 1.0, "https://fred.stlouisfed.org", "api", True, ("stlouisfed.org",),
           (), "documented", "US", "us_economy", "Free API key; see FRED terms of use", poll_minutes=60,
           notes="Release calendar (fred/releases/dates) and actual values (series/observations)."),
    Source("bls", "U.S. Bureau of Labor Statistics", 1, 1.0, "https://www.bls.gov", "api", True, ("bls.gov",),
           ("https://www.bls.gov/feed/bls_latest.rss",), "verify", "US", "us_economy",
           "Public domain; API v2 key free (500 queries/day)", poll_minutes=15),
    Source("bea", "U.S. Bureau of Economic Analysis", 1, 1.0, "https://www.bea.gov", "rss", True, ("bea.gov",),
           ("https://apps.bea.gov/rss/rss.xml",), "verify", "US", "us_economy", "Public domain"),
    Source("treasury", "U.S. Department of the Treasury", 1, 0.95, "https://home.treasury.gov", "link", True,
           ("treasury.gov",), (), "verify", "US", "us_economy", "Public domain",
           notes="Auction results: TreasuryDirect / fiscaldata.treasury.gov API can be added as an adapter."),
    Source("census", "U.S. Census Bureau", 1, 0.95, "https://www.census.gov", "link", True, ("census.gov",), (),
           "verify", "US", "us_economy", "Public domain", notes="Retail sales etc. via FRED series."),
    Source("ecb", "European Central Bank", 1, 1.0, "https://www.ecb.europa.eu", "rss", True, ("ecb.europa.eu",),
           ("https://www.ecb.europa.eu/rss/press.html",), "verify", "EU", "central_bank", "ECB copyright; reuse permitted with attribution"),
    Source("boe", "Bank of England", 1, 1.0, "https://www.bankofengland.co.uk", "rss", True, ("bankofengland.co.uk",),
           ("https://www.bankofengland.co.uk/rss/news",), "verify", "UK", "central_bank", "Open Government Licence"),
    Source("boj", "Bank of Japan", 1, 1.0, "https://www.boj.or.jp", "rss", True, ("boj.or.jp",),
           ("https://www.boj.or.jp/en/rss/whatsnew.xml",), "verify", "JP", "central_bank", "BoJ terms"),
    Source("imf", "International Monetary Fund", 1, 0.9, "https://www.imf.org", "link", True, ("imf.org",), (),
           "verify", None, "central_bank", "IMF terms"),
    Source("worldbank", "World Bank", 1, 0.85, "https://www.worldbank.org", "link", True, ("worldbank.org",), (),
           "verify", None, "us_economy", "CC BY 4.0 for most data"),
    Source("cftc", "CFTC", 1, 0.95, "https://www.cftc.gov", "link", True, ("cftc.gov",), (), "verify", "US",
           "gold_specific", "Public domain", notes="Commitments of Traders (weekly) — gold positioning."),
    # ---------------------------------------------------------------- tier 2
    Source("wgc", "World Gold Council", 2, 0.9, "https://www.gold.org", "link", False, ("gold.org",), (), "verify",
           None, "gold_specific", "Goldhub terms — reference link only"),
    Source("lbma", "LBMA", 2, 0.9, "https://www.lbma.org.uk", "link", False, ("lbma.org.uk",), (), "verify", None,
           "gold_specific", "LBMA Gold Price is licensed (ICE) — not redistributed"),
    Source("cme", "CME Group", 2, 0.85, "https://www.cmegroup.com", "link", False, ("cmegroup.com",), (), "verify",
           "US", "gold_specific", "Market data is licensed — not redistributed"),
    Source("kitco", "Kitco", 2, 0.7, "https://www.kitco.com", "link", False, ("kitco.com",), (), "verify", None,
           "gold_specific", "No public API; link only"),
    # ---------------------------------------------------------------- tier 3
    Source("reuters", "Reuters", 3, 0.95, "https://www.reuters.com", "link", False, ("reuters.com",), (), "verify",
           None, "markets", "Paid licence for feeds; headlines discoverable via GDELT metadata"),
    Source("bloomberg", "Bloomberg", 3, 0.95, "https://www.bloomberg.com", "link", False, ("bloomberg.com",), (),
           "verify", None, "markets", "Paywalled; never bypassed"),
    Source("ap", "Associated Press", 3, 0.9, "https://apnews.com", "link", False, ("apnews.com",), (), "verify",
           None, "markets", "No free official feed; discoverable via GDELT"),
    Source("cnbc", "CNBC", 3, 0.75, "https://www.cnbc.com", "rss", False, ("cnbc.com",),
           ("https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",), "verify", "US",
           "us_economy", "RSS for personal, non-commercial use"),
    Source("ft", "Financial Times", 3, 0.9, "https://www.ft.com", "link", False, ("ft.com",), (), "verify", None,
           "markets", "Paywalled; never bypassed"),
    Source("wsj", "The Wall Street Journal", 3, 0.9, "https://www.wsj.com", "link", False, ("wsj.com",), (),
           "verify", None, "markets", "Paywalled; never bypassed"),
    Source("marketwatch", "MarketWatch", 3, 0.7, "https://www.marketwatch.com", "rss", False, ("marketwatch.com",),
           ("https://feeds.content.dowjones.io/public/rss/mw_topstories",), "verify", "US", "markets",
           "RSS for personal, non-commercial use"),
    Source("yahoo", "Yahoo Finance", 3, 0.6, "https://finance.yahoo.com", "rss", False, ("yahoo.com",),
           ("https://finance.yahoo.com/news/rssindex",), "verify", None, "markets",
           "RSS for personal, non-commercial use"),
    # ---------------------------------------------------------------- tier 4
    Source("forexfactory", "Forex Factory", 4, 0.75, "https://www.forexfactory.com", "api", False,
           ("forexfactory.com", "faireconomy.media"),
           ("https://nfs.faireconomy.media/ff_calendar_thisweek.json",), "verify", None, "us_economy",
           "Unofficial public JSON export; terms unclear -> opt-in (ENABLE_FOREXFACTORY_CALENDAR)", enabled=False,
           poll_minutes=60),
    Source("investing", "Investing.com", 4, 0.6, "https://www.investing.com/economic-calendar", "link", False,
           ("investing.com",), (), "verify", None, "us_economy", "No API; scraping prohibited — link only"),
    Source("fxstreet", "FXStreet", 4, 0.6, "https://www.fxstreet.com", "rss", False, ("fxstreet.com",),
           ("https://www.fxstreet.com/rss/news",), "verify", None, "markets", "RSS personal use"),
    Source("tradingeconomics", "Trading Economics", 4, 0.75, "https://tradingeconomics.com", "link", False,
           ("tradingeconomics.com",), (), "verify", None, "us_economy", "Paid API; optional adapter"),
    Source("dailyfx", "DailyFX", 4, 0.5, "https://www.dailyfx.com", "link", False, ("dailyfx.com",), (), "verify",
           None, "markets", "Site folded into IG; not integrated", enabled=False),
    # ---------------------------------------------------------------- tier 5
    Source("gdelt", "GDELT Project", 5, 0.5, "https://www.gdeltproject.org", "api", False, (), (), "documented",
           None, "markets", "Open; metadata only (title/URL/time); ~1 request per 5s", poll_minutes=15),
    Source("alphavantage_news", "Alpha Vantage News Sentiment", 5, 0.55, "https://www.alphavantage.co", "api", False,
           (), (), "verify", None, "markets", "Free key: 25 requests/day shared with market data", poll_minutes=120),
    Source("finnhub_news", "Finnhub Market News", 5, 0.55, "https://finnhub.io", "api", False, (), (), "verify",
           None, "markets", "Free key; general/forex categories", poll_minutes=15),
    Source("newsapi", "NewsAPI", 5, 0.5, "https://newsapi.org", "api", False, (), (), "documented", None, "markets",
           "Free Developer plan: development only, 24h delay — not for production", enabled=False, poll_minutes=60),
    Source("marketaux", "Marketaux", 5, 0.5, "https://marketaux.com", "api", False, (), (), "verify", None, "markets",
           "Free: 100 requests/day, 3 articles/request", enabled=False, poll_minutes=60),
]

BY_KEY = {s.key: s for s in SOURCES}

# Domain -> source key, used to attribute aggregator results (GDELT etc.) to the original publisher.
DOMAIN_INDEX = {d: s.key for s in SOURCES for d in s.domains}


def source_for_domain(domain: str) -> Source | None:
    domain = domain.lower()
    for d, key in DOMAIN_INDEX.items():
        if domain == d or domain.endswith("." + d):
            return BY_KEY[key]
    return None


def registry() -> list[dict]:
    return [s.__dict__ | {"feeds": list(s.feeds), "domains": list(s.domains)} for s in SOURCES]
