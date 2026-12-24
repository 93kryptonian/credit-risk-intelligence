from __future__ import annotations

import uuid
from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.deps import any_user, get_session
from app.errors import ApiError
from app.models import CreditAssessment, User
from app.services import presenters

router = APIRouter(tags=["assessments"])


def _get(session: Session, assessment_id: uuid.UUID) -> CreditAssessment:
    row = session.get(CreditAssessment, assessment_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Assessment not found.")
    return row


@router.get("/assessments/{assessment_id}")
def get_assessment(
    assessment_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
) -> Dict[str, Any]:
    a = _get(session, assessment_id)
    summary = presenters.assessment_summary(session, a).model_dump(mode="json")
    return {
        **summary,
        "application_id": str(a.application_id),
        "feature_contract_version": a.contract_version,
        "segments": a.segments,
        "rule_trace": a.rule_trace,
        "model_results": [
            {
                "role": r.role,
                "model_id": r.model_version.model_id,
                "model_version": r.model_version.version,
                "manifest_sha256": r.model_version.manifest_sha256,
                "pd": r.pd,
                "raw_score": r.raw_score,
                "input_completeness": r.input_completeness,
                "out_of_range_features": r.out_of_range_features,
                "scored_at": r.scored_at.isoformat(),
            }
            for r in a.results
        ],
    }


@router.get("/assessments/{assessment_id}/explanation")
def get_explanation(
    assessment_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
) -> Dict[str, Any]:
    """Stored explanations and reason codes, exactly as computed at assessment time.

    Every model factor is present. Factors barred from reason codes carry
    ``reason_eligible: false`` and remain visible. Amounts are in the unit
    named by each explanation (scorecard points or log-odds); they are not
    percentages, and they do not add up to the calibrated probability.
    """
    a = _get(session, assessment_id)
    out: Dict[str, Any] = {"assessment_id": str(a.id), "application_id": str(a.application_id), "models": {}}
    for r in a.results:
        out["models"][r.role] = {
            "model": f"{r.model_version.model_id} {r.model_version.version}",
            "estimated_pd": r.pd,
            "explanation": r.explanation,
            "reason_codes": r.reason_codes or None,
        }
    return out
