"""Annual advertised pay, using one observation per accepted ad."""
import re
from statistics import median, quantiles

from .analysis import CompensationSummary, Finding, MarketAnalysis, PayObservation, confidence_for

CURRENCIES = {
    "in": "INR", "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD", "nz": "NZD",
    "de": "EUR", "fr": "EUR", "at": "EUR", "be": "EUR", "it": "EUR", "nl": "EUR",
    "es": "EUR", "pl": "PLN", "br": "BRL", "za": "ZAR", "sg": "SGD", "mx": "MXN",
    "ch": "CHF", "uk": "GBP",
}
SYMBOLS = {"₹": "INR", "£": "GBP", "€": "EUR"}
FACTOR = {"hour": 2080, "week": 52, "month": 12, "year": 1}
CURRENCY = r"(?:USD|INR|GBP|EUR|CAD|AUD|NZD|SGD|[$₹£€])"
AMOUNT = r"\d[\d,]*(?:\.\d+)?[kK]?"
PERIOD = (
    r"(?:per\s*|an?\s+|/\s*)?(?:hourly|hours?|hrs?|weekly|weeks?|monthly|months?|"
    r"annual(?:ly)?|annum|yearly|years?|yrs?|LPA)\b"
)
PAY = re.compile(
    rf"(?P<currency>{CURRENCY})\s*(?P<low>{AMOUNT})\s*(?P<code>USD|INR|GBP|EUR|CAD|AUD)?\s*"
    rf"(?P<first>{PERIOD})?"
    rf"(?:\s*(?:-|–|—|to)\s*(?P<other>{CURRENCY})?\s*(?P<high>{AMOUNT})"
    rf"\s*(?P<second_code>USD|INR|GBP|EUR|CAD|AUD)?\s*(?P<second>{PERIOD})?)?", re.I
)


def period_of(text: str) -> str:
    text = text.lower()
    if "hour" in text or "hr" in text:
        return "hour"
    if "week" in text:
        return "week"
    if "month" in text:
        return "month"
    return "year"


def amount(text: str) -> float:
    number = text.lower().replace(",", "")
    return float(number.rstrip("k")) * (1000 if number.endswith("k") else 1)


def observation(ad: dict, source: str, currency: str | None) -> tuple[PayObservation | None, str | None]:
    local = CURRENCIES.get(ad["id"].split("/")[0].lower())
    for match in PAY.finditer(ad["description"]):
        period = match["first"] or match["second"]
        if not period:
            continue
        context = ad["description"][max(0, match.start() - 40):match.start()]
        if re.search(r"\b(?:bonus|budget|revenue|allowance|commission|stipend|benefits?)\b[^.:;]{0,12}:?\s*$",
                     context, re.I):
            continue
        codes = {SYMBOLS.get(token, token.upper()) for token in
                 (match["currency"], match["code"], match["other"], match["second_code"])
                 if token and token != "$"}
        if not codes:
            codes.add(local if local in {"USD", "AUD", "CAD", "NZD", "SGD"} else "USD")
        if not currency or codes != {currency}:
            return None, "different_currency"
        unit = period_of(period)
        if match["second"] and period_of(match["second"]) != unit:
            return None, "mixed_periods"
        factor = FACTOR[unit]
        if period.lower() == "lpa" and currency == "INR":
            factor = 100000
        low = amount(match["low"]) * factor
        high = amount(match["high"] or match["low"]) * factor
        if low <= 0 or high < low:
            return None, "invalid"
        return PayObservation(annual_min=low, annual_max=high, original_period=unit,
                              source="description", quote=match[0].strip()), None

    if source != "reported":
        return None, source
    if not local or local != currency:
        return None, "different_currency"
    low, high = ad["salary_min"], ad["salary_max"]
    if low is None or high is None:
        return None, "one_sided"
    if currency in {"USD", "INR", "GBP", "EUR", "CAD", "AUD"} and low < 1000:
        return None, "ambiguous_period"
    return PayObservation(annual_min=low, annual_max=high, source="reported",
                          original_period="year"), None


def analyze_compensation(analysis: MarketAnalysis, postings: list[dict], country: str,
                         currency: str | None = None) -> MarketAnalysis:
    currency = currency.upper() if currency else CURRENCIES.get(country.lower())
    observations, excluded = {}, {}
    for ad in postings:
        key = ad["id"]
        pay, reason = observation(ad, analysis.evidence[key].pay_source, currency)
        if pay:
            observations[key] = pay
        else:
            excluded[key] = reason

    disclosed = [key for key, item in analysis.evidence.items()
                 if key in observations or item.pay_source == "reported"
                 or excluded.get(key) in {"different_currency", "mixed_periods"}]
    size = len(analysis.evidence)
    midpoints = [(p.annual_min + p.annual_max) / 2 for p in observations.values()]
    p25 = p75 = None
    if len(midpoints) >= 2:
        p25, _, p75 = quantiles(midpoints, n=4, method="inclusive")
    assumptions = [
        "Structured Adzuna bounds are assumed annual in the source country's currency.",
        "Each usable range contributes one midpoint. No exchange rates applied.",
    ]
    for period, factor in FACTOR.items():
        if period != "year" and any(p.original_period == period for p in observations.values()):
            assumptions.append(f"Assumed {factor} {period}s per year.")
    summary = CompensationSummary(
        currency=currency, observations=observations, excluded=excluded,
        disclosed_count=len(disclosed), disclosure_pct=round(100 * len(disclosed) / size, 2) if size else None,
        median=round(median(midpoints), 2) if midpoints else None,
        p25=round(p25, 2) if p25 is not None else None,
        p75=round(p75, 2) if p75 is not None else None, assumptions=assumptions,
    )
    findings = [f for f in analysis.findings if f.dimension != "compensation"]
    if disclosed:
        findings.append(Finding(
            dimension="compensation", metric="disclosure", value=summary.disclosure_pct,
            unit="percent", posting_ids=disclosed, confidence=confidence_for(analysis.evidence, disclosed),
            rationale=f"{len(disclosed)} of {size} ads disclose pay in the available data.",
        ))
    ids = list(observations)
    for metric in ("median", "p25", "p75"):
        value = getattr(summary, metric)
        if value is not None:
            findings.append(Finding(
                dimension="compensation", metric=metric, value=value, unit=f"{currency}/year",
                posting_ids=ids, confidence=confidence_for(analysis.evidence, ids),
                rationale=f"Based on {len(ids)} annualized pay midpoints across {size} accepted postings.",
            ))
    return MarketAnalysis(**{**analysis.model_dump(), "compensation": summary, "findings": findings})
