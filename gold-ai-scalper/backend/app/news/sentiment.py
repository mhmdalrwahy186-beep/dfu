"""Gold-specific news interpretation.

Generic financial sentiment is NOT gold sentiment: "stocks surge on strong
jobs" is positive for equities but usually negative for gold (stronger dollar,
higher yields, fewer cuts). This module therefore uses explicit, auditable
economic rules that map *causal statements* to the expected gold reaction.
Every classification lists the rules that fired.

Labels: bullish / bearish / neutral / uncertain / high_volatility_risk
An optional FinBERT score (``app.news.finbert``) may be attached as an
auxiliary feature only; it never decides the gold label on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# (pattern, gold effect [-1..1], rule name, volatility flag)
RULES: list[tuple[str, float, str, bool]] = [
    # monetary policy
    (r"\b(rate|rates)\s+cuts?\b|\bcut(s|ting)?\s+(interest\s+)?rates?\b|\beas(e|ing)\s+(monetary\s+)?policy\b", 0.8, "rate_cut_easing", False),
    (r"\bdovish\b|\bpause(s|d)?\s+(rate\s+)?hikes?\b|\bslower\s+pace\s+of\s+(rate\s+)?hikes\b", 0.6, "dovish", False),
    (r"\b(rate|rates)\s+hikes?\b|\braise[sd]?\s+(interest\s+)?rates?\b|\btighten(ing)?\b", -0.8, "rate_hike_tightening", False),
    (r"\bhawkish\b|\bhigher\s+for\s+longer\b|\bfewer\s+(rate\s+)?cuts\b", -0.7, "hawkish", False),
    (r"\bquantitative\s+easing\b|\basset\s+purchases?\s+(resume|restart|increase)", 0.6, "qe", False),
    (r"\bemergency\s+(rate|meeting|cut)\b|\bunscheduled\b|\bsurprise\s+(rate\s+)?(cut|hike|decision)\b", 0.0, "policy_shock", True),
    # dollar & yields
    (r"\b(dollar|greenback|dxy)\s+(rises|rallies|jumps|surges|strengthens|climbs|gains|firms)\b", -0.6, "dollar_up", False),
    (r"\b(dollar|greenback|dxy)\s+(falls|drops|slides|weakens|slumps|declines|retreats|eases)\b", 0.6, "dollar_down", False),
    (r"\b(treasury\s+)?yields?\s+(rise|rises|jump|jumps|surge|surges|climb|climbs|spike|spikes)\b|\byields?\s+(hit|at)\s+(multi-?\w+|\d+-\w+)\s+highs?\b", -0.6, "yields_up", False),
    (r"\b(treasury\s+)?yields?\s+(fall|falls|drop|drops|slide|slides|decline|declines|tumble|tumbles)\b", 0.6, "yields_down", False),
    (r"\breal\s+yields?\s+(rise|rises|climb)", -0.7, "real_yields_up", False),
    (r"\breal\s+yields?\s+(fall|falls|drop)", 0.7, "real_yields_down", False),
    # data surprises (direction of the economic surprise, mapped to gold)
    (r"\b(inflation|cpi|pce|ppi)\b[^.]{0,60}\b(hotter|higher|above|stronger)\s*(-|\s)?than\s*(-|\s)?expected\b|\b(hot|sticky)\s+inflation\b", -0.6, "inflation_hot", True),
    (r"\b(inflation|cpi|pce|ppi)\b[^.]{0,60}\b(cooler|softer|lower|below)\s*(-|\s)?than\s*(-|\s)?expected\b|\binflation\s+(cools|eases|slows)\b", 0.6, "inflation_cool", True),
    (r"\b(payrolls?|jobs?|employment|hiring)\b[^.]{0,60}\b(beats?|stronger|above|surge[sd]?|jump(s|ed)?|blowout)\b", -0.5, "jobs_strong", True),
    (r"\b(payrolls?|jobs?|employment|hiring)\b[^.]{0,60}\b(miss(es|ed)?|weaker|below|slump(s|ed)?|disappoint\w*)\b|\bunemployment\s+(rises|jumps|climbs)\b", 0.5, "jobs_weak", True),
    (r"\b(jobless|unemployment)\s+claims\s+(rise|rises|jump|jumps|climb)", 0.4, "claims_up", False),
    (r"\b(gdp|growth|economy)\b[^.]{0,40}\b(contracts|shrinks|slows sharply|recession)\b", 0.5, "growth_weak", False),
    (r"\brecession\s+(fears?|risks?|worries)\b", 0.5, "recession_fear", True),
    # risk / geopolitics
    (r"\b(war|invasion|military\s+strikes?|missile|air\s*strikes?|attack(s|ed)?|escalat\w+|conflict|hostilities)\b", 0.6, "geopolitical_risk", True),
    (r"\b(sanctions?|tariffs?|trade\s+war)\b", 0.3, "trade_tension", True),
    (r"\b(ceasefire|peace\s+(deal|talks|agreement)|de-?escalat\w+|truce)\b", -0.4, "de_escalation", False),
    (r"\b(bank\s+(run|failure|collapse)|banking\s+crisis|contagion|default(s|ed)?)\b", 0.7, "financial_stress", True),
    (r"\bsafe[-\s]haven\s+(demand|buying|flows?)\b", 0.6, "safe_haven_demand", False),
    (r"\brisk[-\s]on\b|\bstocks?\s+(hit\s+record|rally|surge)\b", -0.2, "risk_on", False),
    (r"\brisk[-\s]off\b|\bstocks?\s+(plunge|tumble|sell-?off)\b|\bmarket\s+turmoil\b", 0.4, "risk_off", True),
    # gold-specific flows
    (r"\bcentral\s+banks?\b[^.]{0,60}\b(buy|bought|purchas\w+|add(ed|s)?|accumulat\w+)\b[^.]{0,30}\bgold\b|\bgold\s+(purchases|buying)\s+by\s+central\s+banks\b", 0.7, "cb_gold_buying", False),
    (r"\bcentral\s+banks?\b[^.]{0,60}\b(sell|sold|sales)\b[^.]{0,30}\bgold\b", -0.6, "cb_gold_selling", False),
    (r"\b(gold\s+)?etf\s+(inflows?|holdings\s+(rise|rose|increase))\b", 0.5, "etf_inflows", False),
    (r"\b(gold\s+)?etf\s+(outflows?|holdings\s+(fall|fell|decline))\b", -0.5, "etf_outflows", False),
    # descriptive price reports (weak evidence: they describe, not cause)
    (r"\bgold\s+(rises|gains|climbs|jumps|rallies|hits\s+record|advances|firms)\b", 0.25, "gold_price_up_report", False),
    (r"\bgold\s+(falls|drops|slides|slips|declines|retreats|tumbles|eases)\b", -0.25, "gold_price_down_report", False),
]
_COMPILED = [(re.compile(p, re.I), w, n, v) for p, w, n, v in RULES]
_NEGATION = re.compile(r"\b(not|no|unlikely|rule[sd]?\s+out|denies|denied|without)\b[^.]{0,25}$", re.I)

RELEVANCE_TERMS = {
    "gold": 3.0, "bullion": 3.0, "xau": 3.0, "precious metal": 2.0, "fed": 1.5, "federal reserve": 2.0, "fomc": 2.5,
    "powell": 2.0, "interest rate": 1.5, "inflation": 1.5, "cpi": 1.5, "pce": 1.5, "payroll": 1.5, "jobs report": 1.5,
    "treasury": 1.0, "yield": 1.0, "dollar": 1.0, "central bank": 1.5, "geopolitic": 1.0, "war": 1.0, "safe haven": 2.0,
    "recession": 1.0, "ecb": 1.0, "boj": 1.0, "bank of england": 1.0, "silver": 1.0, "etf": 0.5, "tariff": 0.7,
}

CATEGORY_TERMS = [
    ("gold_specific", ("gold", "bullion", "xau", "precious metal", "lbma", "comex")),
    ("central_bank", ("federal reserve", "fed ", "fomc", "powell", "ecb", "bank of england", "boj", "central bank",
                      "rate decision", "monetary policy")),
    ("geopolitical", ("war", "missile", "invasion", "military", "conflict", "sanction", "ceasefire", "attack")),
    ("us_economy", ("cpi", "inflation", "payroll", "jobs", "unemployment", "gdp", "retail sales", "pce", "ppi", "ism",
                    "jolts", "jobless", "consumer confidence", "treasury auction")),
]
HIGH_IMPACT_TERMS = ("fomc", "rate decision", "interest rate decision", "nonfarm", "non-farm", "payrolls", "cpi",
                     "emergency", "bank failure", "banking crisis", "invasion", "war", "missile", "powell")


@dataclass
class GoldSentiment:
    label: str
    score: float  # -1..1
    confidence: float  # 0..1
    volatility: bool
    rules: list[str] = field(default_factory=list)


def classify_gold(text: str) -> GoldSentiment:
    hits: list[tuple[str, float, bool]] = []
    for rx, w, name, vol in _COMPILED:
        for m in rx.finditer(text):
            prefix = text[max(0, m.start() - 40):m.start()]
            weight = -w * 0.5 if _NEGATION.search(prefix) else w
            hits.append((name, weight, vol))
            break
    if not hits:
        return GoldSentiment("neutral", 0.0, 0.2, False, [])
    pos = sum(w for _, w, _ in hits if w > 0)
    neg = -sum(w for _, w, _ in hits if w < 0)
    vol = any(v for _, _, v in hits)
    score = max(-1.0, min(1.0, (pos - neg) / max(1.0, pos + neg)))
    names = [n for n, _, _ in hits]
    confidence = min(1.0, 0.35 + 0.15 * len(hits))
    if pos >= 0.5 and neg >= 0.5 and abs(pos - neg) < 0.4 * max(pos, neg):
        label = "uncertain"  # contradictory drivers in the same item
    elif "policy_shock" in names or (vol and abs(score) < 0.25):
        label = "high_volatility_risk"
    elif score >= 0.25:
        label = "bullish"
    elif score <= -0.25:
        label = "bearish"
    else:
        label = "neutral"
    return GoldSentiment(label, round(score, 3), round(confidence, 2), vol, names)


def relevance(text: str) -> float:
    t = text.lower()
    s = sum(w for term, w in RELEVANCE_TERMS.items() if term in t)
    return round(min(1.0, s / 6.0), 3)


def category(text: str, default: str = "other") -> str:
    t = f" {text.lower()} "
    for cat, terms in CATEGORY_TERMS:
        if any(term in t for term in terms):
            return cat
    return default


def impact_level(text: str, tier: int, sentiment: GoldSentiment) -> str:
    t = text.lower()
    if any(term in t for term in HIGH_IMPACT_TERMS) or "financial_stress" in sentiment.rules or "policy_shock" in sentiment.rules:
        return "high"
    if tier == 1 or sentiment.volatility or abs(sentiment.score) >= 0.5:
        return "medium"
    return "low"
