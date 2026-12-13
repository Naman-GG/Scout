"""Traceable inputs and findings for a single market analysis run."""
from datetime import datetime, timezone
from math import isfinite
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, computed_field, model_validator

from .jobs import Posting


class Source(BaseModel):
    id: str = Field(min_length=1)
    url: str


class Enrichment(BaseModel):
    provider: Literal["greenhouse", "lever", "smartrecruiters"] = "smartrecruiters"
    url: str
    description: str
    qualifications: str


class ScreenedPosting(Posting):
    enrichment: Enrichment | None = None
    id: str = Field(min_length=1)
    relevance: Literal["confirmed", "probable"]
    duplicates: list[Source] = Field(default_factory=list)


PaySource = Literal["missing", "invalid", "predicted", "reported", "unknown"]


class Evidence(BaseModel):
    """The map key links to the original ad, including its raw pay and text."""

    url: str
    duplicates: list[Source]
    relevance: Literal["confirmed", "probable"]
    employer: str | None
    posted_at: datetime | None
    enrichment_url: str | None = None
    pay_source: PaySource
    # None means extraction has not run. An empty list means no skills were found.
    skills: list[str] | None = None

    @classmethod
    def from_posting(cls, ad: ScreenedPosting) -> Self:
        posted_at = None
        if ad.created:
            try:
                date = datetime.fromisoformat(ad.created)
                if date.tzinfo is not None:
                    posted_at = date.astimezone(timezone.utc)
            except (ValueError, OverflowError):
                pass
        return cls(
            url=ad.url, duplicates=ad.duplicates, relevance=ad.relevance,
            employer=ad.company.strip() or None, posted_at=posted_at,
            pay_source=pay_source(ad),
            enrichment_url=ad.enrichment.url if ad.enrichment else None,
        )


def pay_source(ad: Posting) -> PaySource:
    bounds = [value for value in (ad.salary_min, ad.salary_max) if value is not None]
    if not bounds:
        return "missing"
    if any(not isfinite(value) or value <= 0 for value in bounds) or bounds[0] > bounds[-1]:
        return "invalid"
    if ad.salary_is_predicted is None:
        return "unknown"
    return "predicted" if ad.salary_is_predicted else "reported"


class Finding(BaseModel):
    """One metric with an explicit set of supporting primary postings."""

    model_config = ConfigDict(allow_inf_nan=False)
    dimension: Literal["demand", "compensation", "skills"]
    metric: str = Field(min_length=1)
    value: float
    unit: str = Field(min_length=1)
    posting_ids: list[str] = Field(min_length=1)
    confidence: Literal["High", "Medium", "Low"]
    rationale: str = Field(min_length=1)

    @computed_field
    @property
    def supporting_count(self) -> int:
        return len(self.posting_ids)

    @model_validator(mode="after")
    def validate_support(self) -> Self:
        if len(set(self.posting_ids)) != len(self.posting_ids):
            raise ValueError("A posting can support a finding only once.")
        if self.unit == "postings" and self.value != len(self.posting_ids):
            raise ValueError("Posting count must match the supporting IDs.")
        return self


class DemandSummary(BaseModel):
    as_of: AwareDatetime
    relevant_postings: int
    distinct_employers: int
    top_employers: dict[str, int]
    recent_postings: dict[str, int]
    missing_date_ids: list[str]
    future_date_ids: list[str]
    missing_employer_ids: list[str]


class SkillSummary(BaseModel):
    enriched_ids: list[str] = Field(default_factory=list)
    enrichment_failed_ids: list[str] = Field(default_factory=list)
    with_skills: int = 0
    analyzed: int
    counts: dict[str, int]
    percentages: dict[str, float]
    failed_ids: list[str]


class PayObservation(BaseModel):
    annual_min: float = Field(gt=0, allow_inf_nan=False)
    annual_max: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["description", "reported"]
    original_period: Literal["hour", "week", "month", "year"]
    quote: str | None = None


class CompensationSummary(BaseModel):
    currency: str | None
    period: Literal["year"] = "year"
    observations: dict[str, PayObservation]
    excluded: dict[str, str]
    disclosed_count: int
    disclosure_pct: float | None
    median: float | None
    p25: float | None
    p75: float | None
    assumptions: list[str]


class MarketAnalysis(BaseModel):
    evidence: dict[str, Evidence]
    demand: DemandSummary | None = None
    skills: SkillSummary | None = None
    compensation: CompensationSummary | None = None
    findings: list[Finding] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        seen = set(self.evidence)
        if self.compensation:
            used = set(self.compensation.observations)
            excluded = set(self.compensation.excluded)
            if used & excluded or used | excluded != seen:
                raise ValueError("Each posting needs exactly one pay outcome.")
        if self.skills:
            failed = {key for key, ad in self.evidence.items() if ad.skills is None}
            if set(self.skills.failed_ids) != failed or self.skills.analyzed != len(seen) - len(failed):
                raise ValueError("Skill coverage must match the evidence.")
        if self.demand:
            if self.demand.relevant_postings != len(self.evidence):
                raise ValueError("Demand volume must equal the accepted sample size.")
            for ids in (self.demand.missing_date_ids, self.demand.future_date_ids,
                        self.demand.missing_employer_ids):
                if not set(ids).issubset(self.evidence):
                    raise ValueError("Demand exclusions must reference accepted postings.")
        for primary, evidence in self.evidence.items():
            if not primary.strip():
                raise ValueError("A primary posting needs a source ID.")
            for duplicate in evidence.duplicates:
                if duplicate.id in seen:
                    raise ValueError("A source ID cannot appear in multiple postings.")
                seen.add(duplicate.id)
        for finding in self.findings:
            if not set(finding.posting_ids).issubset(self.evidence):
                raise ValueError("Findings must cite accepted primary postings.")
        return self

    @classmethod
    def from_postings(cls, rows: list[dict]) -> Self:
        evidence = {}
        for row in rows:
            ad = ScreenedPosting.model_validate(row)
            if ad.id in evidence:
                raise ValueError("Repeated primary posting ID.")
            evidence[ad.id] = Evidence.from_posting(ad)
        return cls(evidence=evidence)


def confidence_for(evidence: dict[str, Evidence], ids: list[str]) -> Literal["High", "Medium", "Low"]:
    confirmed = sum(evidence[key].relevance == "confirmed" for key in ids)
    if len(ids) < 15 or confirmed * 2 < len(ids):
        return "Low"
    if len(ids) >= 50 and all(ad.relevance == "confirmed" for ad in evidence.values()):
        return "High"
    return "Medium"
