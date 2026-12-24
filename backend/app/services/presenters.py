"""Turn stored rows into API shapes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from creditrisk_ml.labels import feature_label, value_kind
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.intake import information_provided, missing_information
from app.models import (
    ROLE_CHALLENGER,
    ROLE_CHAMPION,
    CreditAssessment,
    LoanApplication,
    OverrideReason,
    Recommendation,
    ReviewEvent,
    RiskRuleSet,
    User,
)
from app.schemas import (
    ApplicantOut,
    ApplicationDetail,
    ApplicationListItem,
    AssessmentSummary,
    EventOut,
    RecommendationOut,
)

#: History aggregates worth showing an analyst, in display order.
HISTORY_HIGHLIGHTS = (
    "BURO_COUNT", "BURO_ACTIVE_COUNT", "BURO_UTILISATION", "BURO_OVERDUE_COUNT", "PREV_COUNT",
    "PREV_REFUSED_COUNT", "INS_COUNT", "INS_LATE_RATE", "INS_LATE_RATE_12M", "INS_DPD_MAX",
    "CC_UTILISATION_MEAN", "CC_MIN_ONLY_RATE", "POS_DPD_DEF_RATE",
)  # fmt: skip


def band_labels(session: Session, rule_set_id) -> Dict[str, str]:
    row = session.get(RiskRuleSet, rule_set_id)
    if row is None:
        return {}
    return {b["band"]: b["label"] for b in row.document.get("risk_bands", [])}


def assessment_summary(session: Session, a: CreditAssessment) -> AssessmentSummary:
    results = {r.role: r for r in a.results}
    champion = results[ROLE_CHAMPION]
    challenger = results.get(ROLE_CHALLENGER)
    rule_set = session.get(RiskRuleSet, a.rule_set_id)
    labels = band_labels(session, a.rule_set_id)
    return AssessmentSummary(
        id=a.id,
        created_at=a.created_at,
        estimated_pd=a.champion_pd,
        credit_score=a.credit_score,
        risk_band=a.risk_band,
        risk_band_label=labels.get(a.risk_band, a.risk_band),
        review_flags=list(a.review_flags),
        system_suggestion=a.system_suggestion,  # type: ignore[arg-type]
        second_opinion_pd=challenger.pd if challenger else None,
        second_opinion_band=(a.rule_trace or {}).get("challenger_band"),
        completeness=a.completeness,
        is_current=a.is_current,
        rule_set_version=rule_set.version if rule_set else 0,
        champion_model=f"{champion.model_version.model_id} {champion.model_version.version}",
        challenger_model=(
            f"{challenger.model_version.model_id} {challenger.model_version.version}" if challenger else None
        ),
    )


def recommendation_out(session: Session, r: Recommendation) -> RecommendationOut:
    analyst = session.get(User, r.analyst_id)
    reason = session.get(OverrideReason, r.override_reason_code) if r.override_reason_code else None
    return RecommendationOut(
        id=r.id,
        assessment_id=r.assessment_id,
        analyst=analyst.display_name if analyst else "Unknown",
        recommendation=r.recommendation,  # type: ignore[arg-type]
        system_suggestion=r.system_suggestion,
        is_override=r.is_override,
        override_reason_code=r.override_reason_code,
        override_reason=reason.description if reason else None,
        justification=r.justification,
        notes=r.notes,
        recorded_at=r.recorded_at,
    )


def latest_recommendation(session: Session, application_id) -> Optional[Recommendation]:
    return session.scalars(
        select(Recommendation)
        .where(Recommendation.application_id == application_id)
        .order_by(Recommendation.recorded_at.desc())
        .limit(1)
    ).first()


def _history_summary(application: LoanApplication) -> Dict[str, Any]:
    aggregates = application.history.aggregates if application.history else {}
    items: List[Dict[str, Any]] = []
    for name in HISTORY_HIGHLIGHTS:
        value = aggregates.get(name)
        if value is not None:
            items.append({"label": feature_label(name), "value": value, "value_kind": value_kind(name)})
    return {"available": bool(items), "items": items}


def list_item(
    session: Session,
    app: LoanApplication,
    assessment: Optional[CreditAssessment],
    assigned_name: Optional[str],
    rec: Optional[str],
) -> ApplicationListItem:
    return ApplicationListItem(
        id=app.id,
        reference=app.reference,
        applicant_ref=app.applicant.external_ref,
        purpose=app.purpose,
        credit_amount=float(app.attributes.get("AMT_CREDIT") or 0),
        annual_income=float(app.attributes.get("AMT_INCOME_TOTAL") or 0),
        submitted_at=app.submitted_at,
        status=app.status,
        assigned_to=assigned_name,
        risk_band=assessment.risk_band if assessment else None,
        estimated_pd=assessment.champion_pd if assessment else None,
        credit_score=assessment.credit_score if assessment else None,
        review_flags=list(assessment.review_flags) if assessment else [],
        system_suggestion=assessment.system_suggestion if assessment else None,
        latest_recommendation=rec,
    )


def application_detail(session: Session, app: LoanApplication) -> ApplicationDetail:
    current = session.scalars(
        select(CreditAssessment).where(CreditAssessment.application_id == app.id, CreditAssessment.is_current)
    ).first()
    rec = latest_recommendation(session, app.id)
    assigned = session.get(User, app.assigned_to) if app.assigned_to else None
    record = dict(app.attributes)
    if app.history:
        record.update(app.history.aggregates)
    return ApplicationDetail(
        id=app.id,
        reference=app.reference,
        status=app.status,
        submitted_at=app.submitted_at,
        assigned_to=assigned.display_name if assigned else None,
        assigned_to_id=assigned.id if assigned else None,
        applicant=ApplicantOut.model_validate(app.applicant),
        product=app.product,
        purpose=app.purpose,
        form=app.form,
        history_source=app.history.source if app.history else None,
        history_as_of=app.history.as_of if app.history else None,
        history_summary=_history_summary(app),
        information_provided=information_provided(record),
        missing_information=missing_information(record),
        current_assessment=assessment_summary(session, current) if current else None,
        latest_recommendation=recommendation_out(session, rec) if rec else None,
        synthetic=app.applicant.source == "synthetic",
    )


def event_out(e: ReviewEvent) -> EventOut:
    return EventOut(
        id=e.id,
        event_type=e.event_type,
        actor=e.actor.display_name if e.actor else None,
        assessment_id=e.assessment_id,
        from_status=e.from_status,
        to_status=e.to_status,
        note=e.note,
        details=e.details,
        occurred_at=e.occurred_at,
    )
