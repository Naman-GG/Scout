from datetime import datetime, timedelta, timezone

import pytest

from scout.analysis import MarketAnalysis
from scout.demand import analyze_demand

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def ad(index, company="Example", days=0, relevance="confirmed"):
    return dict(id=f"us/{index}", title="Analyst", company=company, location="Austin",
                url="", description="", salary_min=None, salary_max=None,
                salary_is_predicted=None, relevance=relevance,
                created=(NOW - timedelta(days=days)).isoformat())


def analyze(rows):
    return analyze_demand(MarketAnalysis.from_postings(rows), NOW)


def test_rolling_windows_and_date_exclusions():
    rows = [ad(day, days=day) for day in (0, 7, 8, 14, 15, 30, 31, -1)]
    rows.append(dict(ad(99), created="invalid"))
    result = analyze(rows)
    assert result.demand.relevant_postings == 9
    assert result.demand.recent_postings == {"7d": 2, "14d": 4, "30d": 6}
    assert result.demand.future_date_ids == ["us/-1"]
    assert result.demand.missing_date_ids == ["us/99"]
    week = next(f for f in result.findings if f.metric == "posted_within_7d")
    assert week.posting_ids == ["us/0", "us/7"]


def test_employers_ties_and_duplicate_sources():
    rows = [ad(i, name) for i, name in enumerate(
        ["Acme", "ACME, Inc.", "Ford", "Beta", "Delta", "Gamma", "Epsilon", " "])]
    rows[0]["duplicates"] = [{"id": "us/copy", "url": ""}]
    result = analyze(rows)
    assert result.demand.distinct_employers == 6
    assert result.demand.missing_employer_ids == ["us/7"]
    assert list(result.demand.top_employers.items()) == [
        ("Acme", 2), ("Beta", 1), ("Delta", 1), ("Epsilon", 1), ("Ford", 1)]
    assert all("us/copy" not in f.posting_ids for f in result.findings)
    assert next(f for f in result.findings if f.metric == "employer:Acme").posting_ids == ["us/0", "us/1"]


def test_empty_and_repeat_analysis():
    empty = analyze([])
    assert empty.demand.relevant_postings == 0
    assert not empty.findings
    result = analyze([ad(1)])
    assert analyze_demand(result, NOW) == result
    assert MarketAnalysis.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("count,probable,confidence", [
    (14, 0, "Low"), (15, 0, "Medium"), (19, 18, "Low"),
    (50, 1, "Medium"), (201, 0, "High"),
])
def test_volume_confidence(count, probable, confidence):
    result = analyze([ad(i, relevance="probable" if i < probable else "confirmed")
                      for i in range(count)])
    volume = next(f for f in result.findings if f.metric == "relevant_postings")
    assert volume.confidence == confidence
    assert volume.value == volume.supporting_count == count
