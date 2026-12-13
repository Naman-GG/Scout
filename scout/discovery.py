"""Small configured employer registry for independent, full-text job discovery."""
import re
from datetime import datetime, timedelta, timezone

import httpx

from .boards import plain
from .dedup import words
from .enrichment import city_name
from .jobs import Posting

# Scope network calls to employers operating in the requested market.
MARKETS = {
    "us": ("United States", [
        ("ashby", "base-power", "Base Power Company"),
        ("ashby", "etude", "Etude"),
        ("workable", "shift-robotics", "Shift Robotics"),
    ]),
    "in": ("India", [
        ("ashby", "headout", "Headout"),
        ("workable", "euromonitor", "Euromonitor"),
    ]),
    "gb": ("United Kingdom", [
        ("workable", "suade", "Suade"),
        ("workable", "starling-bank", "Starling"),
        ("workable", "euromonitor", "Euromonitor"),
    ]),
}


def normalize_job(job, provider, board, company, country, country_name, city, titles, now, days):
    title = job["title"].strip()
    if not any(f" {term} " in f" {words(title)} " for term in titles if term):
        return None
    # Some boards publish one office address for openings in other cities.
    for label in re.findall(r"\(([^)]+)\)", title):
        named = {"nyc": "new york", "sf": "san francisco"}.get(label.lower(), city_name(label))
        if named in {"new york", "san francisco", "austin", "london", "bengaluru"} and named != city:
            return None
    if provider == "ashby":
        if job.get("isListed") is not True:
            return None
        address = job["address"]["postalAddress"]
        locality, nation = address["addressLocality"], address["addressCountry"]
        created = datetime.fromisoformat(job["publishedAt"])
        key, url, body = job["id"], job["jobUrl"], job["descriptionPlain"]
    else:
        locality, nation = job["city"], job["country"]
        created = datetime.fromisoformat(job["published_on"]).replace(tzinfo=timezone.utc)
        key, url, body = job["shortcode"], job["url"], plain(job["description"])
    if nation != country_name or city_name(locality.strip()) != city:
        return None
    if created.tzinfo is None or not now - timedelta(days=days) <= created <= now:
        return None
    if not key or not body.strip() or not url.startswith("https://"):
        return None
    return Posting(
        id=f"{country}/{provider}/{board}/{key}", title=title, company=company,
        location=f"{locality}, {nation}", created=created.isoformat(),
        description=body.strip(), url=url, salary_min=None, salary_max=None,
        salary_is_predicted=None,
    ).model_dump() | {"provider": provider}


def discover(titles, location, country, days, *, now=None, transport=None):
    """Fetch each board once per search. Isolate malformed rows and failed boards."""
    country_name, boards = MARKETS.get(country, ("", []))
    now = now or datetime.now(timezone.utc)
    city = city_name(location.split(",")[0].strip())
    terms = {words(t) for t in titles}
    rows, failures = [], []
    with httpx.Client(timeout=6, transport=transport) as client:
        for provider, board, company in boards:
            url = (f"https://api.ashbyhq.com/posting-api/job-board/{board}"
                   if provider == "ashby" else
                   f"https://apply.workable.com/api/v1/widget/accounts/{board}?details=true")
            try:
                jobs = client.get(url).raise_for_status().json()["jobs"]
                if not isinstance(jobs, list):
                    raise ValueError("Missing job list")
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                failures.append(f"{provider}/{board}")
                continue
            for job in jobs:
                try:
                    row = normalize_job(job, provider, board, company, country, country_name,
                                        city, terms, now, days)
                except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                    continue
                if row:
                    rows.append(row)
    return rows, failures
