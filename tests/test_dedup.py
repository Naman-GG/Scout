import pytest

from scout.dedup import unique

AD = {
    "id": "in/1", "url": "https://example.org/1",
    "company": "Example Inc.", "title": "Software Engineer II",
    "location": "Bengaluru, Karnataka",
    "description": (
        "Build data ingestion services and maintain distributed applications. "
        "Collaborate with partner teams to plan deployments, monitor production, "
        "and improve reliability. Develop APIs and automate infrastructure for new clients."
    ),
}


def test_repost_keeps_sources_across_rounds():
    repost = dict(AD, id="in/2", url="https://example.org/2", company="Example",
                  title="Software Engineer 2", location="Bangalore, Karnataka",
                  description=AD["description"].replace("partner", "other"))
    first = unique([AD])
    second = unique(first + [repost, AD])
    assert first[0]["duplicates"] == []
    assert len(second) == 1
    assert second[0]["duplicates"] == [{"id": "in/2", "url": repost["url"]}]
    assert unique(second + [repost]) == second


@pytest.mark.parametrize("change", [
    {"location": "Mysore, Karnataka"},
    {"title": "Software Engineer III"},
    {"company": "Different Employer"},
    {"salary_min": 125000},
    {"description": AD["description"] + " (385.30672)"},
    {"description": AD["description"] + " Job-ID: 9521"},
])
def test_conflicting_evidence_keeps_openings_separate(change):
    first = dict(AD, salary_min=100000)
    second = {**first, "id": "in/2", **change}
    assert len(unique([first, second])) == 2


def test_suburbs_need_explicit_shared_city():
    a = dict(AD, location="Bee Cave, Travis County")
    b = dict(AD, location="Austin, Travis County", id="us/2")
    assert len(unique([a, b])) == 2
    for ad in (a, b):
        ad["description"] = "Location: Austin, TX. " + ad["description"]
    assert len(unique([a, b])) == 1


def test_similar_requisition_numbers_are_distinct():
    a = dict(AD, description=AD["description"] + " (385.37248)")
    b = dict(AD, id="in/2", description=AD["description"] + " (385.31800)")
    assert len(unique([a, b])) == 2
