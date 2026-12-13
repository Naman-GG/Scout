"""Build and render a client brief from the evidence already in graph state."""

from datetime import timedelta
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from .analysis import Finding, MarketAnalysis
from .dedup import employer

class SalaryBand(BaseModel):
    low: float
    high: float
    currency: str
    period: Literal["year"] = "year"
    comparable_postings: int


class Recommendations(BaseModel):
    job_title: str
    salary_band: SalaryBand | None
    top_skills: list[str]


class HiringOutlook(BaseModel):
    rating: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str


class Clarification(BaseModel):
    questions: list[str]
    answer: str


class RunNotes(BaseModel):
    original_request: str
    resolved_details: str
    clarifications: list[Clarification]
    postings_screened: int
    postings_analysed: int
    confirmed_postings: int
    search_attempts: int
    lookback_days: int
    target_postings: int
    assumptions: list[str]
    warnings: list[str]


class MarketBrief(BaseModel):
    role: str
    location: str
    summary: list[str] = Field(min_length=2, max_length=3)
    insights: list[Finding]
    evidence_urls: dict[str, str]
    enriched_evidence_urls: dict[str, str]
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes

    def to_markdown(self) -> str:
        notes = self.run_notes
        rec = self.recommendations
        lines = [
            f"# Talent market brief for {self.role} in {self.location}",
            "", "## Summary", "", " ".join(self.summary),
            "", "## Insights", "",
        ]
        for insight in self.insights:
            urls = self.evidence_urls
            if insight.dimension == "skills":
                urls = urls | self.enriched_evidence_urls
            sources = " ".join(
                f"[{key}](<{urls[key]}>)" if urls.get(key)
                else f"`{key}`" for key in insight.posting_ids
            )
            lines.append(
                f"- **{metric_label(insight.metric)}** — {insight.value:,.12g} {insight.unit}"
                f" · **{insight.confidence}** · {insight.supporting_count} supporting postings.\n"
                f"  {insight.rationale}\n  Sources {sources}"
            )
        if not self.insights:
            lines.append("The run produced no supported findings.")
        band = rec.salary_band
        pay = (
            f"{band.currency} {band.low:,.2f}–{band.high:,.2f} per year "
            f"from {band.comparable_postings} comparable postings"
            if band else "Insufficient comparable pay data"
        )
        attempts = "attempt" if notes.search_attempts == 1 else "attempts"
        lines += [
            "", "## Recommendations", "",
            f"- Suggested title — {rec.job_title}",
            f"- Salary band — {pay}",
            f"- Lead skills — {', '.join(rec.top_skills) or 'Insufficient skill evidence'}",
            "", "## Hiring outlook", "",
            f"**{self.hiring_outlook.rating}** — {self.hiring_outlook.reason}",
            "", "## Run notes", "",
            f"- Original request — {notes.original_request}",
            f"- Resolved details — {notes.resolved_details or 'None supplied'}",
            f"- Postings analysed — {notes.postings_analysed} of {notes.postings_screened} screened "
            f"({notes.confirmed_postings} confirmed)",
            f"- Search — {notes.search_attempts} {attempts} over a {notes.lookback_days}-day window, "
            f"targeting {notes.target_postings} postings",
        ]
        for turn in notes.clarifications:
            lines.extend(f"- Question — {question}" for question in turn.questions)
            lines.append(f"- Answer — {turn.answer}")
        if not notes.clarifications:
            lines.append("- Clarification — None required")
        lines.extend(f"- Assumption — {item}" for item in notes.assumptions)
        lines.extend(f"- Limitation — {item}" for item in notes.warnings)
        return "\n".join(lines) + "\n"


def metric_label(metric: str) -> str:
    if metric.startswith("employer:"):
        return metric.removeprefix("employer:")
    if metric.startswith("posted_within_"):
        return f"Posted within {metric.removeprefix('posted_within_').removesuffix('d')} days"
    return {
        "relevant_postings": "Relevant postings",
        "distinct_employers": "Distinct employers",
        "disclosure": "Pay disclosure",
        "median": "Median advertised pay",
        "p25": "25th percentile pay",
        "p75": "75th percentile pay",
    }.get(metric, metric)


def hiring_outlook(analysis: MarketAnalysis, confirmed: int, lookback_days: int) -> HiringOutlook:
    demand = analysis.demand
    if not demand or confirmed < 15:
        return HiringOutlook(
            rating="Competitive",
            reason="The confirmed sample is too small to estimate hiring difficulty, so use this as a provisional planning assumption.",
        )
    if lookback_days < 7:
        return HiringOutlook(
            rating="Competitive",
            reason="The lookback covers fewer than seven days, so the competition estimate is provisional.",
        )
    # Compare confirmed recent employer activity within the observed sample.
    known = [ad for ad in analysis.evidence.values()
             if ad.relevance == "confirmed" and ad.employer and ad.posted_at
             and ad.posted_at <= demand.as_of]
    if len(known) < 15 or len(known) * 5 < len(analysis.evidence) * 4:
        return HiringOutlook(
            rating="Competitive",
            reason="Mixed relevance or missing employer and posting dates limit the competition estimate.",
        )
    fresh = [ad for ad in known if demand.as_of - ad.posted_at <= timedelta(days=7)]
    recent_employers = len({employer(ad.employer) for ad in fresh})
    if len(fresh) >= 25 and recent_employers >= 10:
        return HiringOutlook(
            rating="Hard to fill",
            reason=f"{len(fresh)} confirmed ads from {recent_employers} employers in seven days "
                   "suggest high competition in the sample.",
        )
    if recent_employers <= 2 and len(fresh) <= 3:
        return HiringOutlook(
            rating="Favourable",
            reason=f"{len(fresh)} confirmed ads from {recent_employers} employers in seven days "
                   "suggest limited recent advertising competition in the sample.",
        )
    return HiringOutlook(
        rating="Competitive",
        reason=f"{len(fresh)} confirmed ads from {recent_employers} employers in seven days "
               "give a directional signal of competition.",
    )


def evidence_url(key: str, url: str) -> str:
    if key.count("/") != 1 or not url:
        return url
    # Adzuna tracking parameters can contain the application's ID.
    parts = urlsplit(url)
    query = urlencode([(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True)
                       if not name.lower().startswith("utm_")])
    return urlunsplit(parts._replace(query=query))


def build_brief(analysis: MarketAnalysis, role: str, location: str, notes: RunNotes) -> MarketBrief:
    demand, pay, skills = analysis.demand, analysis.compensation, analysis.skills
    summary = [f"Scout analysed {notes.postings_analysed} relevant postings for {role} in {location}, "
               f"of which {notes.confirmed_postings} matched all requested constraints."]
    if demand and notes.postings_analysed:
        summary.append(f"The sample represents {demand.distinct_employers} named employers, "
                       f"with {demand.recent_postings['7d']} postings dated within the last seven days.")
    else:
        summary.append("The search yielded too little evidence for a demand estimate.")
    band = None
    if pay and pay.median is not None:
        summary.append(f"Median advertised pay was {pay.currency} {pay.median:,.2f} per year "
                       f"across {len(pay.observations)} comparable postings.")
        if pay.currency and pay.p25 is not None and pay.p75 is not None:
            band = SalaryBand(low=pay.p25, high=pay.p75, currency=pay.currency,
                              comparable_postings=len(pay.observations))
    elif pay and notes.postings_analysed:
        summary.append(f"{pay.disclosed_count} postings disclosed pay, with zero comparable salary observations.")
    # The detailed analysis retains the full list. Keep the client brief short.
    skill_findings = [item for item in analysis.findings if item.dimension == "skills"][:5]
    findings = [item for item in analysis.findings if item.dimension != "skills"] + skill_findings
    source_ids = dict.fromkeys(key for item in findings for key in item.posting_ids)
    return MarketBrief(
        role=role, location=location, summary=summary, insights=findings,
        evidence_urls={key: evidence_url(key, analysis.evidence[key].url) for key in source_ids},
        enriched_evidence_urls={key: ad.enrichment_url for key, ad in analysis.evidence.items()
                                if key in source_ids and ad.enrichment_url},
        recommendations=Recommendations(job_title=role, salary_band=band,
                                        top_skills=list(skills.counts)[:3] if skills else []),
        hiring_outlook=hiring_outlook(analysis, notes.confirmed_postings, notes.lookback_days),
        run_notes=notes,
    )
