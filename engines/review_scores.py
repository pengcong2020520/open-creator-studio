"""Shared score and blocking-issue contract for script and final video review."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ReviewScores:
    totals: list[float] = field(default_factory=list)
    total_p0: int = 0
    low_reviewers: list[dict[str, Any]] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    identities: set[str] = field(default_factory=set)


def blocking_issues(source: dict) -> tuple[int, list]:
    count = source.get("p0_count", 0)
    issues = source.get("p0_issues", [])
    if type(count) is not int or count < 0:
        raise ValueError("Invalid P0 count. Expected a nonnegative integer.")
    if not isinstance(issues, list):
        raise ValueError("p0_issues must be a list")
    return max(count, len(issues)), issues


def parse_reviews(payload: dict, threshold: float) -> ReviewScores:
    reviews = payload.get("reviews") if isinstance(payload, dict) else None
    if not isinstance(reviews, list) or not reviews:
        raise ValueError("scores JSON must contain a non-empty 'reviews' list.")
    if not 0 <= threshold <= 100:
        raise ValueError("Review threshold must be in [0, 100]")
    summary = ReviewScores()
    summary.total_p0, top_issues = blocking_issues(payload)
    summary.actions.extend(f"[P0] {item}" for item in top_issues)
    for index, review in enumerate(reviews, 1):
        if not isinstance(review, dict) or type(review.get("total_score")) not in (int, float):
            raise ValueError("Expected numeric reviewer score")
        score = review["total_score"]
        if not 0 <= score <= 100:
            raise ValueError("Reviewer score must be in [0, 100]")
        reviewer = review.get("reviewer")
        if isinstance(reviewer, str) and reviewer.strip():
            summary.identities.add(reviewer.strip().casefold())
        name = str(reviewer or f"reviewer_{index}")
        count, blockers = blocking_issues(review)
        summary.total_p0 += count
        summary.totals.append(float(score))
        if score < threshold or count:
            summary.low_reviewers.append({"reviewer": name, "score": score, "p0_count": count})
            summary.actions.extend(f"[{name}] {item}" for item in review.get("issues") or [])
            summary.actions.extend(f"[{name}][P0] {item}" for item in blockers)
    return summary
