from datetime import datetime, timedelta, timezone

import pytest

from scout.analysis import MarketAnalysis
from scout.brief import hiring_outlook
from scout.demand import analyze_demand

AS_OF = datetime(2026, 12, 14, tzinfo=timezone.utc)


@pytest.mark.parametrize("count, employers, days, rating", [
    (0, 1, 0, "Competitive"),
    (14, 1, 8, "Competitive"),
    (20, 4, 8, "Favourable"),
    (25, 10, 3, "Hard to fill"),
    (25, 1, 3, "Competitive"),
])
def test_outlook_uses_confirmed_recent_demand(count, employers, days, rating):
    rows = [
        dict(
            id=f"us/{i}", title="Engineer", company=f"Employer {i % employers}", location="Austin",
            description="", url="", created=(AS_OF - timedelta(days=days)).isoformat(),
            salary_min=None, salary_max=None, salary_is_predicted=None, relevance="confirmed",
        )
        for i in range(count)
    ]
    analysis = analyze_demand(MarketAnalysis.from_postings(rows), AS_OF)
    assert hiring_outlook(analysis, count, 30).rating == rating


def test_adzuna_evidence_strips_tracking_and_preserves_other_parameters():
    from scout.brief import evidence_url

    original = "https://example.org/job/1?utm_source=app-id&lang=en&utm_medium=api"
    assert evidence_url("us/1", original) == "https://example.org/job/1?lang=en"
    assert evidence_url("us/ashby/employer/1", original) == original
