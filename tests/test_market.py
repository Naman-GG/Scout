import json
import pytest

from scout.analysis import MarketAnalysis
from scout.compensation import analyze_compensation
from scout.skills import SkillBatch, analyze_skills, grounded_skills


def posting(i, text="", **fields):
    ad = dict(id=f"us/{i}", title="Developer", location="Austin", company="Acme",
              description=text, url="", created=None, salary_min=None, salary_max=None,
              salary_is_predicted=None, relevance="confirmed")
    return {**ad, **fields}


def pay(rows):
    return analyze_compensation(MarketAnalysis.from_postings(rows), rows, "us").compensation


def test_pay_precedence_and_annualization():
    rows = [
        posting(1, "Salary: $40 USD Hourly - $45 USD Hourly", salary_min=145000,
                salary_max=145000, salary_is_predicted=True),
        posting(2, "Pay: $5,000 per month"),
        posting(3, "Salary $1,000/week"),
        posting(4, "Salary: $100K - $120K per year"),
        posting(5, salary_min=50000, salary_max=60000, salary_is_predicted=True),
    ]
    result = pay(rows)
    assert result.observations["us/1"].annual_min == 83200
    assert result.observations["us/1"].annual_max == 93600
    assert result.disclosure_pct == 80
    assert result.excluded == {"us/5": "predicted"}
    assert (result.p25, result.median, result.p75) == (58000, 74200, 93800)


def test_exclusions_and_one_sided_disclosure():
    result = pay([
        posting(1, "Our funds manage $86 billion"),
        posting(2, "Salary: £60000 yearly"),
        posting(3, salary_min=100000, salary_is_predicted=False),
        posting(4, salary_min=50000, salary_max=30000, salary_is_predicted=False),
        posting(5, salary_min=100000, salary_max=110000),
    ])
    assert result.excluded == {"us/1": "missing", "us/2": "different_currency",
                               "us/3": "one_sided", "us/4": "invalid", "us/5": "unknown"}
    assert result.disclosed_count == 2
    assert result.median is result.p25 is result.p75 is None
    assert pay([]).disclosure_pct is None


def test_one_annual_observation():
    row = posting(1, salary_min=600000, salary_max=900000, salary_is_predicted=False, id="in/1")
    result = analyze_compensation(MarketAnalysis.from_postings([row]), [row], "in")
    assert result.compensation.currency == "INR"
    assert result.compensation.median == 750000
    assert result.compensation.p25 is result.compensation.p75 is None
    assert all(f.posting_ids == ["in/1"] and f.confidence == "Low" for f in result.findings)


def test_skills_aliases_and_grounding():
    text = "Skills: Postgres PostgreSQL JS JavaScript Python scripts, PL/SQL, C++, C#, PowerBI."
    assert grounded_skills(["SQL", "Python", "JS", "Kotlin"], text) == [
        "C#", "C++", "JavaScript", "PL/SQL", "PostgreSQL", "Power BI", "Python"]
    assert grounded_skills(["Data Analytics"], "Join the Data Analytics (DA) team") == []
    assert grounded_skills([], "SQL SQL SQL queries") == ["SQL"]
    assert grounded_skills(["Demo Proxy", "AWS"], "Our AWS platform runs Demo Proxy.") == []


class Extractor:
    def __init__(self):
        self.calls = 0

    def with_structured_output(self, *args, **kwargs):
        return self

    def invoke(self, messages):
        self.calls += 1
        if 2 <= self.calls <= 4:
            raise ValueError("invalid output")
        ads = json.loads(messages[-1][1])["skill_ads"]
        return SkillBatch(rows=[dict(index=ad["index"], skills=["postgres", "invented"]) for ad in ads])


@pytest.mark.parametrize("count", [0, 25, 201])
def test_batched_skill_coverage(count):
    rows = [posting(i, "Experience with Postgres or PostgreSQL") for i in range(count)]
    model = Extractor()
    result = analyze_skills(MarketAnalysis.from_postings(rows), rows, model)
    assert model.calls == (count + 11) // 12 + (2 if count else 0)
    if count:
        assert result.skills.analyzed == count - 12
        assert result.skills.counts == {"PostgreSQL": count - 12}
        assert result.skills.percentages == {"PostgreSQL": 100}
        assert result.evidence["us/12"].skills is None
        assert result.findings[0].confidence == "Low"
    else:
        assert result.skills.counts == {}


@pytest.mark.parametrize("text,expected", [
    ("Salary $40/hr to $45/hr", 88400),
    ("Pay $5,000 a month", 60000),
    ("Salary $60,000 per annum", 60000),
    ("Bonus: $8000 annually", None),
    ("Salary $30 per hour to $60000 per year", None),
    ("Salary $120k to $80k per year", None),
])
def test_description_pay(text, expected):
    assert pay([posting(1, text)]).median == expected


def test_lpa_and_currency_filter():
    rows = [posting(1, "Salary ₹12–18 LPA", id="in/1")]
    base = MarketAnalysis.from_postings(rows)
    result = analyze_compensation(base, rows, "in")
    assert result.compensation.median == 1500000
    assert result.compensation.observations["in/1"].quote == "₹12–18 LPA"
    assert analyze_compensation(result, rows, "in", "USD").compensation.median is None
    assert analyze_compensation(result, rows, "in") == result


def test_hybrid_packs_context_across_local_rows_and_keeps_ids():
    class ContextModel:
        def with_structured_output(self, *args, **kwargs):
            return self

        def invoke(self, messages):
            ads = json.loads(messages[-1][1])["skill_ads"]
            assert [ad["index"] for ad in ads] == [0, 1]
            assert all(len(ad["text"]) <= 300 for ad in ads)
            return SkillBatch(rows=[dict(index=1, skills=["Rust", "invented"]),
                                    dict(index=0, skills=["Kotlin"])])

    rows = [posting(i, "Postgres or PostgreSQL") for i in range(25)]
    rows[2] = posting(2, "Experience with Kotlin")
    rows[24] = posting(24, "SQL " + "Intro " * 60 + "Skills required: Rust")
    result = analyze_skills(MarketAnalysis.from_postings(rows), rows, ContextModel())
    assert result.skills.counts == {"PostgreSQL": 23, "SQL": 1, "kotlin": 1, "rust": 1}
    assert result.evidence["us/24"].skills == ["SQL", "rust"]
    assert result.evidence["us/2"].skills == ["kotlin"]


def test_local_only_requires_no_skill_call():
    rows = [posting(0, "SQL and Postgres"), posting(1, "Join the team")]
    model = Extractor()
    result = analyze_skills(MarketAnalysis.from_postings(rows), rows, model)
    assert not model.calls
    assert result.skills.analyzed == 2 and result.skills.with_skills == 1
