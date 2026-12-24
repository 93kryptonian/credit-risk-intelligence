"""Dashboard and portfolio aggregates, computed from stored assessments and recommendations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import (
    STATUS_AWAITING_REVIEW,
    STATUS_INFORMATION_REQUESTED,
    STATUS_IN_REVIEW,
    STATUS_RECOMMENDATION_RECORDED,
    STATUS_SCORING_FAILED,
    CreditAssessment,
    LoanApplication,
    OverrideReason,
    Recommendation,
    RiskRuleSet,
    User,
)
from app.services import presenters

SEGMENT_DIMENSIONS = {
    "history": "Credit history",
    "income_band": "Annual income",
    "age_band": "Applicant age group",
    "loan_size": "Loan size",
    "purpose": "Loan purpose",
    "employment": "Employment",
}
BAND_ORDER = ["A", "B", "C", "D", "E"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _band_info(session: Session) -> List[Dict[str, Any]]:
    rule = session.scalars(select(RiskRuleSet).where(RiskRuleSet.active)).first()
    if rule is None:
        return [{"band": b, "label": b, "pd_max": None} for b in BAND_ORDER]
    return [
        {"band": b["band"], "label": b["label"], "pd_max": b["pd_max"]} for b in rule.document["risk_bands"]
    ]


def _distribution(session: Session) -> List[Dict[str, Any]]:
    rows = {
        band: (count, mean_pd)
        for band, count, mean_pd in session.execute(
            select(CreditAssessment.risk_band, func.count(), func.avg(CreditAssessment.champion_pd))
            .where(CreditAssessment.is_current)
            .group_by(CreditAssessment.risk_band)
        )
    }
    total = sum(c for c, _ in rows.values()) or 1
    return [
        {
            **b,
            "count": rows.get(b["band"], (0, None))[0],
            "share": rows.get(b["band"], (0, None))[0] / total,
            "mean_pd": rows.get(b["band"], (0, None))[1],
        }
        for b in _band_info(session)
    ]


def dashboard(session: Session) -> Dict[str, Any]:
    status_counts = {
        status: count
        for status, count in session.execute(
            select(LoanApplication.status, func.count()).group_by(LoanApplication.status)
        )
    }
    total = sum(status_counts.values())
    assessed = (
        session.scalar(select(func.count()).select_from(CreditAssessment).where(CreditAssessment.is_current))
        or 0
    )
    oldest = session.scalar(
        select(func.min(LoanApplication.submitted_at)).where(LoanApplication.status == STATUS_AWAITING_REVIEW)
    )
    since = _now() - timedelta(days=29)
    day = func.date_trunc("day", LoanApplication.submitted_at)
    by_day = {
        d.date(): c
        for d, c in session.execute(
            select(day, func.count())
            .where(LoanApplication.submitted_at >= since.replace(hour=0, minute=0, second=0, microsecond=0))
            .group_by(day)
        )
    }
    trend = [
        {
            "date": (since + timedelta(days=i)).date().isoformat(),
            "applications": by_day.get((since + timedelta(days=i)).date(), 0),
        }
        for i in range(30)
    ]

    recent_rows = session.scalars(
        select(LoanApplication).order_by(LoanApplication.submitted_at.desc()).limit(8)
    ).all()
    recent = [_list_item(session, a) for a in recent_rows]

    attention: List[Dict[str, Any]] = []
    failed = session.scalars(
        select(LoanApplication).where(LoanApplication.status == STATUS_SCORING_FAILED).limit(5)
    ).all()
    for a in failed:
        attention.append(
            {
                "id": str(a.id),
                "reference": a.reference,
                "kind": "scoring_failed",
                "message": "Scoring did not complete. Retry the assessment.",
                "since": a.updated_at,
            }
        )
    waiting = session.execute(
        select(LoanApplication, CreditAssessment)
        .join(
            CreditAssessment,
            (CreditAssessment.application_id == LoanApplication.id) & CreditAssessment.is_current,
        )
        .where(LoanApplication.status == STATUS_AWAITING_REVIEW)
        .order_by(CreditAssessment.priority_key)
        .limit(6)
    ).all()
    for a, assessment in waiting:
        flags = list(assessment.review_flags)
        message = (
            "Needs a closer look: " + ", ".join(f.replace("_", " ").lower() for f in flags)
            if flags
            else f"Highest priority waiting (risk band {assessment.risk_band})"
        )
        attention.append(
            {
                "id": str(a.id),
                "reference": a.reference,
                "kind": "flagged" if flags else "priority",
                "message": message,
                "since": a.submitted_at,
            }
        )

    return {
        "totals": {
            "applications": total,
            "pending_review": status_counts.get(STATUS_AWAITING_REVIEW, 0),
            "in_review": status_counts.get(STATUS_IN_REVIEW, 0),
            "information_requested": status_counts.get(STATUS_INFORMATION_REQUESTED, 0),
            "completed_reviews": status_counts.get(STATUS_RECOMMENDATION_RECORDED, 0),
            "completed_assessments": assessed,
            "scoring_failed": status_counts.get(STATUS_SCORING_FAILED, 0),
        },
        "oldest_waiting_since": oldest,
        "risk_distribution": _distribution(session),
        "trend": trend,
        "recent_applications": [r.model_dump(mode="json") for r in recent],
        "attention": attention,
    }


def _list_item(session: Session, a: LoanApplication):
    current = session.scalars(
        select(CreditAssessment).where(CreditAssessment.application_id == a.id, CreditAssessment.is_current)
    ).first()
    assigned = session.get(User, a.assigned_to) if a.assigned_to else None
    rec = presenters.latest_recommendation(session, a.id)
    return presenters.list_item(
        session, a, current, assigned.display_name if assigned else None, rec.recommendation if rec else None
    )


def risk_distribution(session: Session) -> Dict[str, Any]:
    return {"bands": _distribution(session)}


def trends(session: Session, weeks: int = 12) -> Dict[str, Any]:
    since = _now() - timedelta(weeks=weeks)
    week = func.date_trunc("week", LoanApplication.submitted_at)
    rows = session.execute(
        select(
            week,
            func.count(),
            func.avg(CreditAssessment.champion_pd),
            func.avg(CreditAssessment.completeness),
        )
        .select_from(LoanApplication)
        .join(
            CreditAssessment,
            (CreditAssessment.application_id == LoanApplication.id) & CreditAssessment.is_current,
            isouter=True,
        )
        .where(LoanApplication.submitted_at >= since)
        .group_by(week)
        .order_by(week)
    ).all()
    return {
        "weeks": [
            {
                "week_start": w.date().isoformat(),
                "applications": c,
                "mean_pd": pd_,
                "information_provided": comp,
            }
            for w, c, pd_, comp in rows
        ]
    }


def segments(session: Session, dimension: str) -> Dict[str, Any]:
    if dimension not in SEGMENT_DIMENSIONS:
        raise KeyError(dimension)
    key = CreditAssessment.segments[dimension].astext
    high = func.sum(case((CreditAssessment.risk_band.in_(["D", "E"]), 1), else_=0))
    rows = session.execute(
        select(key, func.count(), func.avg(CreditAssessment.champion_pd), high)
        .where(CreditAssessment.is_current)
        .group_by(key)
        .order_by(func.count().desc())
    ).all()
    return {
        "dimension": dimension,
        "label": SEGMENT_DIMENSIONS[dimension],
        "available_dimensions": [{"key": k, "label": v} for k, v in SEGMENT_DIMENSIONS.items()],
        "segments": [
            {"segment": s, "applications": c, "mean_pd": m, "elevated_or_high_share": (h or 0) / c}
            for s, c, m, h in rows
        ],
    }


def outcomes(session: Session) -> Dict[str, Any]:
    latest = (
        select(Recommendation.application_id, func.max(Recommendation.recorded_at).label("at"))
        .group_by(Recommendation.application_id)
        .subquery()
    )
    recs = session.scalars(
        select(Recommendation).join(
            latest,
            (latest.c.application_id == Recommendation.application_id)
            & (latest.c.at == Recommendation.recorded_at),
        )
    ).all()
    mix: Dict[str, int] = {"APPROVE": 0, "DECLINE": 0, "REQUEST_INFORMATION": 0}
    agree = overrides = 0
    reasons: Dict[str, int] = {}
    for r in recs:
        mix[r.recommendation] += 1
        if r.is_override:
            overrides += 1
            reasons[r.override_reason_code or "OTHER"] = reasons.get(r.override_reason_code or "OTHER", 0) + 1
        elif (r.system_suggestion, r.recommendation) in {("APPROVE", "APPROVE"), ("DECLINE", "DECLINE")}:
            agree += 1
    labels = {r.code: r.description for r in session.scalars(select(OverrideReason))}
    decided = mix["APPROVE"] + mix["DECLINE"]
    return {
        "recommendations": [{"recommendation": k, "count": v} for k, v in mix.items()],
        "total_recommendations": len(recs),
        "overrides": overrides,
        "override_rate": overrides / len(recs) if recs else None,
        "agreed_with_suggestion": agree,
        "decided": decided,
        "override_reasons": [
            {"code": c, "label": labels.get(c, c), "count": n}
            for c, n in sorted(reasons.items(), key=lambda x: -x[1])
        ],
    }


def indicators(session: Session) -> Dict[str, Any]:
    mean_pd, mean_info, n = session.execute(
        select(
            func.avg(CreditAssessment.champion_pd), func.avg(CreditAssessment.completeness), func.count()
        ).where(CreditAssessment.is_current)
    ).one()
    flagged = (
        session.scalar(
            select(func.count())
            .select_from(CreditAssessment)
            .where(CreditAssessment.is_current, func.jsonb_array_length(CreditAssessment.review_flags) > 0)
        )
        or 0
    )
    high = (
        session.scalar(
            select(func.count())
            .select_from(CreditAssessment)
            .where(CreditAssessment.is_current, CreditAssessment.risk_band.in_(["D", "E"]))
        )
        or 0
    )
    return {
        "assessed_applications": n,
        "mean_estimated_pd": mean_pd,
        "mean_information_provided": mean_info,
        "flagged_share": flagged / n if n else None,
        "elevated_or_high_share": high / n if n else None,
    }
