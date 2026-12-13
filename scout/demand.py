"""Compute demand within the deduplicated sample, with traceable source IDs."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .analysis import DemandSummary, Finding, MarketAnalysis, confidence_for
from .dedup import employer


def analyze_demand(analysis: MarketAnalysis, as_of: datetime) -> MarketAnalysis:
    if as_of.utcoffset() is None:
        raise ValueError("Demand analysis requires a timezone-aware timestamp.")
    as_of = as_of.astimezone(timezone.utc)
    evidence = analysis.evidence
    groups = defaultdict(list)
    names = {}
    recent = {days: [] for days in (7, 14, 30)}
    missing_dates, future_dates, missing_employers = [], [], []

    for key, ad in evidence.items():
        company = employer(ad.employer or "")
        if company:
            names.setdefault(company, ad.employer)
            groups[company].append(key)
        else:
            missing_employers.append(key)

        if ad.posted_at is None:
            missing_dates.append(key)
        elif ad.posted_at > as_of:
            future_dates.append(key)
        else:
            age = as_of - ad.posted_at
            for days, ids in recent.items():
                if age <= timedelta(days=days):
                    ids.append(key)

    leaders = sorted(groups, key=lambda name: (-len(groups[name]), name))[:5]
    summary = DemandSummary(
        as_of=as_of,
        relevant_postings=len(evidence),
        distinct_employers=len(groups),
        top_employers={names[name]: len(groups[name]) for name in leaders},
        recent_postings={f"{days}d": len(ids) for days, ids in recent.items()},
        missing_date_ids=missing_dates,
        future_date_ids=future_dates,
        missing_employer_ids=missing_employers,
    )

    # Recomputing a checkpoint replaces demand findings while preserving other dimensions.
    findings = [item for item in analysis.findings if item.dimension != "demand"]

    def record(metric: str, ids: list[str], *, employers: bool = False):
        if not ids:
            return
        confirmed = sum(evidence[key].relevance == "confirmed" for key in ids)
        findings.append(Finding(
            dimension="demand", metric=metric,
            value=len(groups) if employers else len(ids),
            unit="employers" if employers else "postings",
            posting_ids=ids, confidence=confidence_for(evidence, ids),
            rationale=f"{len(ids)} supporting ads in this sample, including "
                      f"{confirmed} confirmed and {len(ids) - confirmed} probable matches.",
        ))

    record("relevant_postings", list(evidence))
    record("distinct_employers", [key for group in groups.values() for key in group], employers=True)
    for days, ids in recent.items():
        record(f"posted_within_{days}d", ids)
    for name in leaders:
        record(f"employer:{names[name]}", groups[name])
    return MarketAnalysis(**{**analysis.model_dump(), "demand": summary, "findings": findings})
