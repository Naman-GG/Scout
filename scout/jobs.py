"""Adzuna transport and normalized postings. Keep API credentials out of graph state."""
import os
import time

import httpx
from langchain.tools import tool
from pydantic import BaseModel, Field, ValidationError


class Posting(BaseModel):
    id: str
    title: str = Field(min_length=1)
    company: str
    location: str
    description: str
    url: str
    created: str | None
    salary_min: float | None
    salary_max: float | None
    salary_is_predicted: bool | None


class SearchError(Exception):
    pass


def normalize(row: dict, country: str) -> Posting:
    return Posting(
        id=f"{country}/{row['id']}",
        title=row["title"].strip(),
        company=(row.get("company") or {}).get("display_name") or "",
        location=(row.get("location") or {}).get("display_name") or "",
        description=row.get("description") or "",
        url=row.get("redirect_url") or "",
        created=row.get("created"),
        salary_min=row.get("salary_min"),
        salary_max=row.get("salary_max"),
        salary_is_predicted=row.get("salary_is_predicted"),
    )


def fetch_page(url: str, params: dict) -> dict:
    for attempt in range(3):
        delay = 2 ** attempt
        try:
            response = httpx.get(url, params=params, timeout=12)
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    return data
                raise SearchError("Unexpected Adzuna response format.")
            status = response.status_code
            if status != 429 and status < 500:
                raise SearchError(f"Adzuna returned HTTP {status}. Check credentials and search region.")
            retry = response.headers.get("Retry-After", "")
            if retry:
                if not retry.isdigit() or int(retry) > 15:
                    raise SearchError("Adzuna requested a longer wait. Try later.")
                delay = max(delay, int(retry))
        except (httpx.RequestError, ValueError):
            pass
        if attempt < 2:
            time.sleep(delay)
    raise SearchError("Adzuna unavailable after three attempts. Try later.")


@tool
def search_jobs(query: str, location: str, country: str, days: int, limit: int = 45) -> list[dict]:
    """Search Adzuna for one title, city/region, lowercase country code and lookback in days."""
    params = {
        "app_id": os.environ["ADZUNA_APP_ID"],
        "app_key": os.environ["ADZUNA_APP_KEY"],
        "what": query,
        "where": location,
        "max_days_old": days,
        "results_per_page": min(limit, 50),
    }
    postings = []
    for page in (1, 2):
        data = fetch_page(f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}", params)
        for row in data["results"]:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            try:
                postings.append(normalize(row, country).model_dump())
            except (ValidationError, KeyError, AttributeError):
                continue
        if len(postings) >= limit or len(data["results"]) < params["results_per_page"]:
            break
    return postings[:limit]
