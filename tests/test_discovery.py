from datetime import datetime, timezone

import httpx
import pytest

from scout.dedup import unique
from scout.discovery import discover
from scout.graph import screening_excerpt

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
BODY = " ".join(f"term{i}" for i in range(100))
ASHBY = dict(id="1", title="Lead Data Analyst", isListed=True, jobUrl="https://jobs.example/1",
             descriptionPlain=BODY, publishedAt="2026-12-08T00:00:00Z",
             address={"postalAddress": {"addressLocality": "Bengaluru", "addressCountry": "India"}})
WORKABLE = dict(shortcode="1", title="Data Analyst", city="Bengaluru", country="India",
                description="<p>SQL &amp; Python</p>", url="https://jobs.example/2",
                published_on="2026-12-07")


def search(ashby, workable):
    def respond(request):
        if request.url.host == "api.ashbyhq.com":
            return httpx.Response(200, json={"jobs": ashby})
        assert request.url.host == "apply.workable.com"
        if workable is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json={"jobs": workable})

    return discover(["Data Analyst"], "Bangalore", "in", 30, now=NOW,
                    transport=httpx.MockTransport(respond))


def test_discovery_and_cross_source_repost():
    rows, failures = search([ASHBY], [WORKABLE])
    assert not failures
    assert [p["id"] for p in rows] == ["in/ashby/headout/1", "in/workable/euromonitor/1"]
    assert rows[1]["description"] == "SQL & Python"
    snippet = {**rows[0], "id": "in/1", "location": "Bangalore, Karnataka",
               "url": "https://example.com/1", "description": BODY[:500] + "…"}
    snippet.pop("provider")
    result = unique(rows + [snippet])
    assert len(result) == 2
    assert result[0]["duplicates"] == [{"id": "in/1", "url": snippet["url"]}]
    assert result[0]["description"] == BODY
    assert len(unique(rows + [dict(snippet, company="Another")])) == 3


@pytest.mark.parametrize("change", [
    {"publishedAt": "2025-01-01T00:00:00Z"}, {"publishedAt": "2027-12-01T00:00:00Z"},
    {"title": "Data Analyst (NYC)"}, {"address": None}, {"title": "Data Engineer"},
    {"isListed": False}, {"jobUrl": "javascript:alert(1)"}, {"descriptionPlain": ""},
])
def test_skips_invalid_and_out_of_scope_jobs(change):
    assert search([dict(ASHBY, **change), {}], [dict(WORKABLE, country="United States")]) == ([], [])


def test_board_timeout_preserves_other_sources():
    rows, failures = search([ASHBY], None)
    assert len(rows) == 1
    assert failures == ["workable/euromonitor"]


def test_screen_direct_role_after_boilerplate():
    ad = dict(provider="ashby", description=BODY + "\nABOUT THE ROLE\nBuild APIs.")
    assert "Build APIs" in screening_excerpt(ad)
