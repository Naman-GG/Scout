"""Conservative SmartRecruiters matching for accepted Adzuna ads."""
import html
import re
from collections import Counter
from functools import lru_cache

import httpx

# Explicit mappings avoid guessing a board from a similar company name.
BOARDS = {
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


def section(sections, key):
    raw = sections.get(key, {}).get("text") or ""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def verified_text(ad, sections):
    body = section(sections, "jobDescription")
    qualifications = section(sections, "qualifications")
    # The snippet may end mid-word. Require a long contiguous match.
    words = normalize(ad["description"]).removeprefix("job description ").split()[:-1]
    if len(words) < 30 or " ".join(words) not in normalize(body):
        return None
    if len(body) + len(qualifications) <= len(ad["description"]):
        return None
    return {"description": body, "qualifications": qualifications}


def enrich_postings(postings, *, transport=None):
    """Cache board pages and details within a run. Fail closed on ambiguity."""
    with httpx.Client(timeout=5, transport=transport) as client:
        @lru_cache(maxsize=32)
        def listings(board, city, country):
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
            board = BOARDS.get(ad["company"].strip().casefold())
            if not board:
                return None
            city = city_name(ad["location"].split(",")[0].strip())
            country = ad["id"].split("/")[0]
            if not city or not re.fullmatch("[a-z]{2}", country):
                return None
            candidates = [job for job in listings(board, city, country)
                          if same_role(job, city, country, ad["title"])]
            if len(candidates) != 1:
                return None
            job_id = candidates[0]["id"]
            if not re.fullmatch(r"\d+", job_id):
                return None
            url = f"{API}/{board}/postings/{job_id}"
            job = detail(url)
            if job["id"] != job_id or not same_role(job, city, country, ad["title"]):
                return None
            text = verified_text(ad, job["jobAd"]["sections"])
            return {"url": url, **text} if text else None

        matches = []
        for ad in postings:
            try:
                matches.append(match(ad))
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                matches.append(None)

    counts = Counter(m["url"] for m in matches if m)
    return [{**ad, "enrichment": m} if m and counts[m["url"]] == 1 else ad
            for ad, m in zip(postings, matches)]
