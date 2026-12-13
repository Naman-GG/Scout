import pytest
from pydantic import ValidationError

from scout.analysis import MarketAnalysis


def posting(**changes):
    row = dict(id="us/1", title="Analyst", company="Acme", location="Austin",
               description="SQL", url="https://example.org/1", created="2026-12-12T20:00:00-06:00",
               salary_min=50000, salary_max=75000, salary_is_predicted=False,
               relevance="probable", duplicates=[{"id": "us/2", "url": "https://example.org/2"}])
    return {**row, **changes}


def test_large_sample_and_empty_input():
    assert MarketAnalysis.from_postings([]).evidence == {}
    rows = [posting(id=f"in/{i}", duplicates=[]) for i in range(201)]
    assert len(MarketAnalysis.from_postings(rows).evidence) == 201


@pytest.mark.parametrize(("fields", "expected"), [
    ({}, "reported"),
    ({"salary_is_predicted": True}, "predicted"),
    ({"salary_is_predicted": None}, "unknown"),
    ({"salary_min": None, "salary_max": None}, "missing"),
    ({"salary_min": 90000}, "invalid"),
    ({"salary_min": -1}, "invalid"),
    ({"salary_max": None}, "reported"),
])
def test_pay_provenance(fields, expected):
    row = posting(created="unknown", **fields)
    evidence = MarketAnalysis.from_postings([row]).evidence["us/1"]
    assert evidence.pay_source == expected
    assert evidence.posted_at is None
    assert evidence.skills is None


def test_round_trip_with_finding():
    analysis = MarketAnalysis.from_postings([posting()])
    evidence = analysis.evidence["us/1"]
    assert evidence.posted_at.isoformat() == "2026-12-13T02:00:00+00:00"
    assert evidence.relevance == "probable"
    assert evidence.duplicates[0].id == "us/2"
    result = MarketAnalysis(evidence=analysis.evidence, findings=[finding(["us/1"])])
    assert result.model_dump()["findings"][0]["supporting_count"] == 1
    assert MarketAnalysis.model_validate_json(result.model_dump_json()) == result


def finding(ids):
    return dict(dimension="demand", metric="relevant_ads", value=1, unit="postings",
                posting_ids=ids, confidence="Low", rationale="One probable match.")


@pytest.mark.parametrize("ids", [[], ["us/2"], ["absent"], ["us/1", "us/1"]])
def test_invalid_support(ids):
    analysis = MarketAnalysis.from_postings([posting()])
    with pytest.raises(ValidationError):
        MarketAnalysis(evidence=analysis.evidence, findings=[finding(ids)])


def test_reject_inflated_count():
    analysis = MarketAnalysis.from_postings([posting()])
    with pytest.raises(ValidationError, match="Posting count"):
        MarketAnalysis(evidence=analysis.evidence, findings=[dict(finding(["us/1"]), value=2)])


@pytest.mark.parametrize("second", [posting(), posting(id="us/2", duplicates=[]), posting(id="us/3")])
def test_reject_reused_sources(second):
    with pytest.raises(ValueError, match="Repeated primary|multiple postings"):
        MarketAnalysis.from_postings([posting(), second])
