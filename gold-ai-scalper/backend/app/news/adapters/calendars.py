"""Economic calendar adapters.

* :class:`FredReleaseCalendar` — official release dates from FRED
  (``fred/releases/dates``) for the catalogue's events. Times are not provided
  by FRED; standard release times (08:30 ET for BLS/BEA data, 10:00 ET for ISM/
  JOLTS/consumer confidence, 14:00 ET for FOMC) are applied and marked in notes.
* :class:`FredActuals` — official actual values for CPI / NFP / unemployment /
  claims from FRED series, used to *cross-verify* calendar actuals.
* :class:`ICSCalendar` — official iCalendar schedules (e.g. BLS) by URL.
* :class:`ForexFactoryCalendar` — opt-in, unofficial weekly JSON with impact
  and forecast/previous values (consensus forecasts are not published by
  official sources).
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.timeutils import NEW_YORK, UTC, ensure_utc, parse_iso, utcnow
from app.news.adapters.base import BaseAdapter
from app.news.events import enrich_event, match_event
from app.news.models import EconomicEvent
from app.news.sanitize import clean_text

IMPACT_MAP = {"high": "high", "medium": "medium", "low": "low", "holiday": "holiday", "non-economic": "low"}
COUNTRY_MAP = {"USD": "US", "EUR": "EU", "GBP": "UK", "JPY": "JP", "CNY": "CN", "AUD": "AU", "CAD": "CA",
               "CHF": "CH", "NZD": "NZ", "ALL": "ALL"}


class ForexFactoryCalendar(BaseAdapter):
    key = "forexfactory"
    kind = "calendar"
    min_interval_s = 3600
    URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

    async def fetch(self) -> list[EconomicEvent]:
        r = await self.polite_get(self.URL, min_gap=5)
        r.raise_for_status()
        out = []
        for e in r.json():
            t = parse_iso(e.get("date"))
            ev = EconomicEvent(
                name=clean_text(e.get("title"), 120), country=COUNTRY_MAP.get(e.get("country", ""), e.get("country", "")),
                scheduled_at=t, impact=IMPACT_MAP.get(str(e.get("impact", "")).lower(), "low"), source="forexfactory",
                source_url="https://www.forexfactory.com/calendar", previous=e.get("previous") or None,
                forecast=e.get("forecast") or None, actual=e.get("actual") or None, source_reliability=0.75,
                verification="calendar")
            out.append(enrich_event(ev))
        return out


FRED_RELEASE_TIMES = {  # standard publication times, New York
    "cpi": time(8, 30), "cpi_core": time(8, 30), "nfp": time(8, 30), "unemployment": time(8, 30), "ppi": time(8, 30),
    "pce": time(8, 30), "pce_core": time(8, 30), "gdp": time(8, 30), "retail_sales": time(8, 30),
    "jobless_claims": time(8, 30), "jolts": time(10, 0), "ism_manufacturing": time(10, 0), "ism_services": time(10, 0),
    "consumer_confidence": time(10, 0), "fomc_decision": time(14, 0),
}
FRED_RELEASE_NAMES = {  # FRED release name fragments -> catalogue key
    "Consumer Price Index": "cpi", "Employment Situation": "nfp", "Producer Price Index": "ppi",
    "Personal Income and Outlays": "pce", "Gross Domestic Product": "gdp", "Advance Monthly Sales for Retail": "retail_sales",
    "Unemployment Insurance Weekly Claims": "jobless_claims", "Job Openings and Labor Turnover Survey": "jolts",
    "FOMC Press Release": "fomc_decision",
}


class FredReleaseCalendar(BaseAdapter):
    key = "fred"
    kind = "calendar"
    min_interval_s = 6 * 3600
    URL = "https://api.stlouisfed.org/fred/releases/dates"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[EconomicEvent]:
        today = utcnow().date()
        r = await self.polite_get(self.URL, {"api_key": self.api_key, "file_type": "json",
                                             "realtime_start": (today - timedelta(days=7)).isoformat(),
                                             "realtime_end": (today + timedelta(days=45)).isoformat(),
                                             "include_release_dates_with_no_data": "true", "limit": "1000",
                                             "sort_order": "asc"}, min_gap=1)
        r.raise_for_status()
        out = []
        for rd in r.json().get("release_dates", []):
            name = rd.get("release_name", "")
            key = next((k for frag, k in FRED_RELEASE_NAMES.items() if frag.lower() in name.lower()), None)
            if not key:
                continue
            d = date.fromisoformat(rd["date"])
            t = FRED_RELEASE_TIMES.get(key, time(8, 30))
            when = datetime.combine(d, t, NEW_YORK).astimezone(UTC)
            ev = EconomicEvent(name=name, country="US", scheduled_at=when, impact="high", source="fred",
                               source_url=f"https://fred.stlouisfed.org/releases/{rd.get('release_id')}",
                               source_reliability=1.0, verification="official",
                               notes=["release time is the standard schedule time (FRED gives dates only)"])
            ev.event_key = key
            out.append(enrich_event(ev))
        return out


FRED_SERIES = {  # key -> (series id, transform)
    "cpi": ("CPIAUCSL", "pct_mom"), "cpi_core": ("CPILFESL", "pct_mom"), "nfp": ("PAYEMS", "diff_k"),
    "unemployment": ("UNRATE", "level"), "jobless_claims": ("ICSA", "level_k"),
}


class FredActuals(BaseAdapter):
    """Official latest values used to cross-verify calendar 'actual' prints."""

    key = "fred_actuals"
    kind = "actuals"
    min_interval_s = 3 * 3600
    URL = "https://api.stlouisfed.org/fred/series/observations"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""
        self.latest: dict[str, dict] = {}

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[dict]:
        out = []
        for key, (sid, tr) in FRED_SERIES.items():
            r = await self.polite_get(self.URL, {"series_id": sid, "api_key": self.api_key, "file_type": "json",
                                                 "sort_order": "desc", "limit": "3"}, min_gap=1)
            r.raise_for_status()
            obs = [o for o in r.json().get("observations", []) if o.get("value") not in (".", None)]
            if len(obs) < 2:
                continue
            v0, v1 = float(obs[0]["value"]), float(obs[1]["value"])
            if tr == "pct_mom":
                val = round(100 * (v0 / v1 - 1), 1)
            elif tr == "diff_k":
                val = round(v0 - v1, 0) * 1000  # PAYEMS is in thousands
            elif tr == "level_k":
                val = v0
            else:
                val = v0
            rec = {"key": key, "series": sid, "date": obs[0]["date"], "value": val}
            self.latest[key] = rec
            out.append(rec)
        return out


_ICS_LINE = re.compile(r"^([A-Z-]+)((?:;[^:]+)*):(.*)$")


def parse_ics(text: str, source: str, source_url: str) -> list[EconomicEvent]:
    text = re.sub(r"\r?\n[ \t]", "", text)  # unfold
    events, cur = [], None
    for line in text.splitlines():
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            summary = clean_text(cur.get("SUMMARY", ""), 160)
            dt = cur.get("DTSTART")
            if summary and dt:
                spec = match_event(summary)
                ev = EconomicEvent(name=summary, country="US", scheduled_at=dt,
                                   impact="high" if spec and spec.tier <= 2 else "medium", source=source,
                                   source_url=source_url, source_reliability=1.0, verification="official")
                events.append(enrich_event(ev))
            cur = None
        elif cur is not None:
            m = _ICS_LINE.match(line)
            if not m:
                continue
            name, params, value = m.groups()
            if name == "DTSTART":
                cur["DTSTART"] = _parse_ics_dt(value, params)
            elif name == "SUMMARY":
                cur["SUMMARY"] = value.replace("\\,", ",").replace("\\;", ";")
    return events


def _parse_ics_dt(value: str, params: str) -> datetime | None:
    tz = UTC
    m = re.search(r"TZID=([^;:]+)", params or "")
    if m:
        try:
            tz = ZoneInfo(m.group(1))
        except Exception:
            tz = NEW_YORK
    try:
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if "T" in value:
            return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz).astimezone(UTC)
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=tz).astimezone(UTC)
    except ValueError:
        return None


class ICSCalendar(BaseAdapter):
    kind = "calendar"
    min_interval_s = 12 * 3600

    def __init__(self, url: str, key: str = "ics", client=None):
        super().__init__(client)
        self.url = url
        self.key = key

    async def fetch(self) -> list[EconomicEvent]:
        r = await self.polite_get(self.url, min_gap=2)
        r.raise_for_status()
        return parse_ics(r.text, self.key, self.url)
