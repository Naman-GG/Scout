import httpx
import pytest

from scout.analysis import MarketAnalysis
from scout.enrichment import enrich_postings
from scout.skills import SkillBatch, analyze_skills

INTRO = " ".join(f"word{i}" for i in range(60))
AD = dict(id="in/1", title="Data Analyst", company="Smiths Detection",
          location="Bangalore, Karnataka", description="Job Description " + INTRO + "…",
          relevance="confirmed", url="adzuna", created=None, salary_min=None,
          salary_max=None, salary_is_predicted=None)
JOB = dict(id="123", name="Data analyst", location=dict(city="Bengaluru", country="in"))


def mock_board(jobs, body=INTRO):
    def respond(request):
        if request.url.path.endswith("/postings"):
            return httpx.Response(200, json={"content": jobs, "totalFound": len(jobs)})
        assert request.url.path.endswith("/SmithsGroup2/postings/123")
        sections = {"jobDescription": {"text": f"<p>{body}</p>" + " more" * 600},
                    "qualifications": {"text": "<b>Experience with SQL and Python</b>"}}
        return httpx.Response(200, json={**jobs[0], "jobAd": {"sections": sections}})
    return httpx.MockTransport(respond)


@pytest.mark.parametrize("jobs", [
    [], [JOB, {**JOB, "id": "456"}], [{**JOB, "name": "Senior Data Analyst"}],
    [{**JOB, "location": dict(city="Bengaluru", country="us")}],
    [{**JOB, "location": dict(city="Mumbai", country="in")}],
])
def test_reject_missing_ambiguous_or_wrong_role(jobs):
    assert enrich_postings([AD], transport=mock_board(jobs)) == [AD]


def test_require_excerpt_and_unique_assignment():
    assert enrich_postings([AD], transport=mock_board([JOB], "unrelated")) == [AD]
    rows = [AD, {**AD, "id": "in/2"}]
    assert enrich_postings(rows, transport=mock_board([JOB])) == rows


def test_network_failure_cached_and_unmapped_employer_skipped():
    calls = []

    def timeout(request):
        calls.append(request.url)
        raise httpx.ReadTimeout("timeout")

    rows = [AD, {**AD, "id": "in/2"}, {**AD, "company": "Unknown"}]
    assert enrich_postings(rows, transport=httpx.MockTransport(timeout)) == rows
    assert len(calls) == 1


@pytest.mark.parametrize("fail", [True, False])
def test_qualified_match_preserves_evidence_and_baseline(fail):
    ad = {**AD, "title": "Data Analyst SQL"}
    rows = enrich_postings([ad], transport=mock_board([{**JOB, "name": ad["title"]}]))
    assert rows[0]["description"] == AD["description"]
    assert rows[0]["enrichment"]["qualifications"] == "Experience with SQL and Python"

    class Model:
        def with_structured_output(self, *args, **kwargs):
            return self

        def invoke(self, messages):
            if "Python" in messages[-1][1] and fail:
                raise ValueError("invalid result")
            return SkillBatch(rows=[dict(index=0, skills=["SQL", "Python", "invented"])])

    result = analyze_skills(MarketAnalysis.from_postings(rows), rows, Model())
    assert result.evidence["in/1"].url == "adzuna"
    assert result.evidence["in/1"].enrichment_url.endswith("/123")
    assert result.skills.enriched_ids == ["in/1"]
    assert result.skills.with_skills == 1
    assert result.skills.enrichment_failed_ids == (["in/1"] if fail else [])
    assert result.skills.counts == ({"SQL": 1} if fail else {"SQL": 1, "Python": 1})


@pytest.mark.parametrize("scenario", ["unique", "multiple", "wrong_region", "partial", "changed"])
def test_greenhouse_verifies_board_and_detail(scenario):
    ad = {**AD, "company": "Stripe"}
    job = dict(id=123, title="Data Analyst", location={"name": "Bengaluru"})
    if scenario == "wrong_region":
        job["location"]["name"] = "Bengaluru, US"
    jobs = [job, dict(job, id=456)] if scenario == "multiple" else [job]

    def respond(request):
        assert request.url.host == "boards-api.greenhouse.io"
        if request.url.path.endswith("/stripe/jobs"):
            total = len(jobs) + int(scenario == "partial")
            return httpx.Response(200, json={"jobs": jobs, "meta": {"total": total}})
        assert request.url.path.endswith("/stripe/jobs/123")
        title = "Engineer" if scenario == "changed" else job["title"]
        return httpx.Response(200, json={**job, "title": title,
            "content": f"&lt;p&gt;{INTRO} Required skills include SQL and Excel&lt;/p&gt;"})

    row, = enrich_postings([ad], transport=httpx.MockTransport(respond))
    if scenario == "unique":
        assert row["enrichment"]["provider"] == "greenhouse"
        assert row["enrichment"]["description"] == INTRO + " Required skills include SQL and Excel"
    else:
        assert row == ad


@pytest.mark.parametrize("country", ["IN", "US", None])
def test_lever_paginates_and_requires_country(country):
    ad = {**AD, "company": "Fam", "description": "million " + INTRO}
    job = dict(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", text="Data Analyst",
               country=country, categories={"location": "Bengaluru"},
               descriptionPlain="million+ " + INTRO + " more details",
               lists=[dict(text="Requirements", content="<li>Python</li>")])

    def respond(request):
        assert request.url.host == "api.lever.co"
        assert request.url.path.endswith("/postings/fampay")
        if request.url.params["skip"] == "0":
            return httpx.Response(200, json=[dict(job, text="Developer")] * 100)
        assert request.url.params["skip"] == "100"
        return httpx.Response(200, json=[job])

    row, = enrich_postings([ad], transport=httpx.MockTransport(respond))
    if country == "IN":
        assert row["enrichment"]["provider"] == "lever"
        assert row["enrichment"]["qualifications"] == "Requirements Python"
    else:
        assert row == ad


def test_prioritize_hyphenated_requirements_before_footer():
    from scout.skills import additional_text
    body = "Intro " * 200 + "Must-haves\nPython and SQL " + "Footer " * 500
    text = additional_text(dict(description=body, qualifications=""))
    assert "Python and SQL" in text and len(text) <= 2400
