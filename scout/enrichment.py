"""Conservative employer board matching for accepted Adzuna ads."""
import re
from collections import Counter
from functools import lru_cache

import httpx

from .boards import (
    GREENHOUSE_BOARDS, LEVER_BOARDS, greenhouse_detail, greenhouse_jobs,
    lever_detail, lever_jobs, plain,
)

# Explicit mappings avoid guessing a board from a similar company name.
SMARTRECRUITERS = {
    "eurofins": "Eurofins",
    "eurofins gsc it dc": "Eurofins",
    "smiths group": "SmithsGroup2",
    "smiths detection": "SmithsGroup2",
}
API = "https://api.smartrecruiters.com/v1/companies"


def normalize(text: str) -> str:
    return " ".join(re.findall(r"[\w+#]+", text.casefold()))


def city_name(city: str) -> str:
    return "bengaluru" if city.casefold() == "bangalore" else city.casefold()


def same_role(job, city, country, title):
    location = job["location"]
    return (city_name(location["city"]) == city and location["country"].lower() == country
            and normalize(job["name"]) == normalize(title))


def excerpt_words(text):
    # Adzuna strips some trailing plus signs (e.g. "million+"). Preserve C++.
    return re.findall(r"\w+(?:\+\+|#)?", text.casefold())


def verified_text(ad, body, qualifications):
    words = excerpt_words(ad["description"])
    if words[:2] == ["job", "description"]:
        words = words[2:]
    words = words[:-1]  # The snippet may end mid-word.
    if len(words) < 30 or f" {' '.join(words)} " not in f" {' '.join(excerpt_words(body))} ":
        return None
    if len(body) + len(qualifications) <= len(ad["description"]):
        return None
    return {"description": body, "qualifications": qualifications}


def enrich_postings(postings, *, transport=None):
    """Cache board pages and details within a run. Fail closed on ambiguity."""
    with httpx.Client(timeout=5, transport=transport) as client:
        @lru_cache(maxsize=32)
        def listings(provider, board, city="", country=""):
            try:
                if provider == "greenhouse":
                    return greenhouse_jobs(client, board)
                if provider == "lever":
                    return lever_jobs(client, board)
                return fetch_pages(board, city, country)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                return []

        def fetch_pages(board, city, country):
            jobs = []
            for _ in range(5):
                params = dict(city=city.title(), country=country, limit=100, offset=len(jobs))
                page = client.get(f"{API}/{board}/postings", params=params).raise_for_status().json()
                jobs.extend(page["content"])
                if len(jobs) >= page["totalFound"]:
                    return jobs
            return []  # Incomplete board, cannot establish uniqueness.

        @lru_cache(maxsize=64)
        def detail(url):
            return client.get(url).raise_for_status().json()

        def match(ad):
            company = ad["company"].strip().casefold()
            city = city_name(ad["location"].split(",")[0].strip())
            country = ad["id"].split("/")[0]
            if not city or not re.fullmatch("[a-z]{2}", country):
                return None
            if company in GREENHOUSE_BOARDS:
                provider, board = "greenhouse", GREENHOUSE_BOARDS[company]
            elif company in LEVER_BOARDS:
                provider, board = "lever", LEVER_BOARDS[company]
            elif company in SMARTRECRUITERS:
                provider, board = "smartrecruiters", SMARTRECRUITERS[company]
            else:
                return None
            jobs = (listings(provider, board, city, country) if provider == "smartrecruiters"
                    else listings(provider, board))
            candidates = [job for job in jobs
                          if same_role(job, city, country, ad["title"])]
            if len(candidates) != 1:
                return None
            job_id = candidates[0]["id"]
            if provider == "greenhouse":
                job = greenhouse_detail(detail, board, job_id)
            elif provider == "lever":
                job = lever_detail(board, candidates[0])
            else:
                job = smart_detail(board, job_id)
            if not job or not same_role(job, city, country, ad["title"]):
                return None
            text = verified_text(ad, job["description"], job["qualifications"])
            return {"url": job["url"], "provider": provider, **text} if text else None

        def smart_detail(board, job_id):
            if not re.fullmatch(r"\d+", job_id):
                return None
            url = f"{API}/{board}/postings/{job_id}"
            job = detail(url)
            if job["id"] != job_id:
                return None
            sections = job["jobAd"]["sections"]
            return dict(url=url, name=job["name"], location=job["location"],
                        description=plain(sections["jobDescription"]["text"]),
                        qualifications=plain(sections.get("qualifications", {}).get("text") or ""))

        matches = []
        for ad in postings:
            try:
                matches.append(match(ad))
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                matches.append(None)

    counts = Counter(m["url"] for m in matches if m)
    return [{**ad, "enrichment": m} if m and counts[m["url"]] == 1 else ad
            for ad, m in zip(postings, matches)]
