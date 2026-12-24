from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Float, func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import analyst_only, any_user, get_runtime, get_session, get_settings_dep
from app.errors import ApiError
from app.models import (
    STATUSES,
    Applicant,
    CreditAssessment,
    DemoHistoryProfile,
    LoanApplication,
    OverrideReason,
    ReviewEvent,
    User,
)
from app.schemas import (
    ApplicantOut,
    ApplicationDetail,
    ApplicationDetailsUpdate,
    ApplicationSubmit,
    AssessResult,
    AssessmentSummary,
    EventOut,
    HistoryProfileOut,
    NoteIn,
    OverrideReasonOut,
    Page,
    RecommendationIn,
    RecommendationOut,
    SubmitResult,
)
from app.services import presenters, workflow
from app.services.runtime import ModelRuntime

router = APIRouter(tags=["applications"])

SORTS = {
    "submitted_at": LoanApplication.submitted_at,
    "reference": LoanApplication.reference,
    "status": LoanApplication.status,
    "credit_amount": LoanApplication.attributes["AMT_CREDIT"].astext.cast(Float),
    "estimated_pd": CreditAssessment.champion_pd,
    "risk_band": CreditAssessment.risk_band,
}


@router.get("/demo/history-profiles", response_model=List[HistoryProfileOut])
def history_profiles(_: User = Depends(any_user), session: Session = Depends(get_session)):
    return list(
        session.scalars(
            select(DemoHistoryProfile)
            .where(DemoHistoryProfile.active)
            .order_by(DemoHistoryProfile.sort_order)
        )
    )


@router.get("/override-reasons", response_model=List[OverrideReasonOut])
def override_reasons(_: User = Depends(any_user), session: Session = Depends(get_session)):
    return list(
        session.scalars(
            select(OverrideReason).where(OverrideReason.active).order_by(OverrideReason.sort_order)
        )
    )


@router.post("/applications", response_model=SubmitResult, status_code=201)
def submit(
    body: ApplicationSubmit,
    user: User = Depends(analyst_only),
    session: Session = Depends(get_session),
    runtime: ModelRuntime = Depends(get_runtime),
    settings: Settings = Depends(get_settings_dep),
):
    app, scoring, message = workflow.submit_application(
        session, runtime, body, user, settings.reason_code_limit
    )
    return SubmitResult(
        application=presenters.application_detail(session, app), scoring=scoring, scoring_message=message
    )


@router.get("/applications", response_model=Page)
def list_applications(
    q: Optional[str] = Query(default=None, max_length=60, description="Reference text"),
    status: Optional[List[str]] = Query(default=None),
    risk_band: Optional[List[str]] = Query(default=None),
    flagged: Optional[bool] = None,
    assigned_to_me: bool = False,
    sort: str = "submitted_at",
    direction: str = "desc",
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(any_user),
    session: Session = Depends(get_session),
):
    if sort not in SORTS or direction not in ("asc", "desc"):
        raise ApiError(
            422, "VALIDATION_ERROR", "Unknown sort.", [{"field": "sort", "message": "Unknown sort option."}]
        )
    for s in status or []:
        if s not in STATUSES:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Unknown status.",
                [{"field": "status", "message": f"Unknown status {s}."}],
            )
    base = (
        select(LoanApplication)
        .join(Applicant, Applicant.id == LoanApplication.applicant_id)
        .join(
            CreditAssessment,
            (CreditAssessment.application_id == LoanApplication.id) & CreditAssessment.is_current,
            isouter=True,
        )
    )
    if q:
        like = f"%{q.strip()}%"
        base = base.where(
            or_(
                LoanApplication.reference.ilike(like),
                Applicant.external_ref.ilike(like),
                LoanApplication.purpose.ilike(like),
            )
        )
    if status:
        base = base.where(LoanApplication.status.in_(status))
    if risk_band:
        base = base.where(CreditAssessment.risk_band.in_(risk_band))
    if flagged is True:
        base = base.where(func.jsonb_array_length(CreditAssessment.review_flags) > 0)
    if flagged is False:
        base = base.where(func.jsonb_array_length(CreditAssessment.review_flags) == 0)
    if assigned_to_me:
        base = base.where(LoanApplication.assigned_to == user.id)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = SORTS[sort]
    order = column.desc().nulls_last() if direction == "desc" else column.asc().nulls_last()
    rows = session.scalars(base.order_by(order, LoanApplication.reference).limit(limit).offset(offset)).all()
    items = []
    for a in rows:
        current = session.scalars(
            select(CreditAssessment).where(
                CreditAssessment.application_id == a.id, CreditAssessment.is_current
            )
        ).first()
        assigned = session.get(User, a.assigned_to) if a.assigned_to else None
        rec = presenters.latest_recommendation(session, a.id)
        items.append(
            presenters.list_item(
                session,
                a,
                current,
                assigned.display_name if assigned else None,
                rec.recommendation if rec else None,
            )
        )
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/applications/{application_id}", response_model=ApplicationDetail)
def get_application(
    application_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
):
    app = session.get(LoanApplication, application_id)
    if app is None:
        raise ApiError(404, "NOT_FOUND", "Application not found.")
    return presenters.application_detail(session, app)


@router.put("/applications/{application_id}/details", response_model=SubmitResult)
def update_details(
    application_id: uuid.UUID,
    body: ApplicationDetailsUpdate,
    user: User = Depends(analyst_only),
    session: Session = Depends(get_session),
    runtime: ModelRuntime = Depends(get_runtime),
    settings: Settings = Depends(get_settings_dep),
):
    app, scoring, message = workflow.update_details(
        session, runtime, application_id, body, user, settings.reason_code_limit
    )
    return SubmitResult(
        application=presenters.application_detail(session, app), scoring=scoring, scoring_message=message
    )


@router.post("/applications/{application_id}/assessments", response_model=AssessResult)
def assess(
    application_id: uuid.UUID,
    response: Response,
    user: User = Depends(analyst_only),
    session: Session = Depends(get_session),
    runtime: ModelRuntime = Depends(get_runtime),
    settings: Settings = Depends(get_settings_dep),
):
    app, outcome = workflow.assess(session, runtime, application_id, user, settings.reason_code_limit)
    response.status_code = 201 if outcome.created else 200
    session.refresh(app)
    return AssessResult(
        assessment=presenters.assessment_summary(session, outcome.assessment),
        created=outcome.created,
        application_status=app.status,
    )


@router.get("/applications/{application_id}/assessments", response_model=List[AssessmentSummary])
def assessment_history(
    application_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
):
    rows = session.scalars(
        select(CreditAssessment)
        .where(CreditAssessment.application_id == application_id)
        .order_by(CreditAssessment.created_at.desc())
    ).all()
    return [presenters.assessment_summary(session, a) for a in rows]


@router.post("/applications/{application_id}/take", response_model=ApplicationDetail)
def take(
    application_id: uuid.UUID, user: User = Depends(analyst_only), session: Session = Depends(get_session)
):
    return presenters.application_detail(session, workflow.take(session, application_id, user))


@router.post("/applications/{application_id}/release", response_model=ApplicationDetail)
def release(
    application_id: uuid.UUID, user: User = Depends(analyst_only), session: Session = Depends(get_session)
):
    return presenters.application_detail(session, workflow.release(session, application_id, user))


@router.post("/applications/{application_id}/notes", response_model=EventOut, status_code=201)
def add_note(
    application_id: uuid.UUID,
    body: NoteIn,
    user: User = Depends(analyst_only),
    session: Session = Depends(get_session),
):
    return presenters.event_out(workflow.add_note(session, application_id, body, user))


@router.post(
    "/applications/{application_id}/recommendations", response_model=RecommendationOut, status_code=201
)
def recommend(
    application_id: uuid.UUID,
    body: RecommendationIn,
    user: User = Depends(analyst_only),
    session: Session = Depends(get_session),
):
    return presenters.recommendation_out(
        session, workflow.record_recommendation(session, application_id, body, user)
    )


@router.get("/applications/{application_id}/history", response_model=List[EventOut])
def history(application_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)):
    if session.get(LoanApplication, application_id) is None:
        raise ApiError(404, "NOT_FOUND", "Application not found.")
    events = session.scalars(
        select(ReviewEvent)
        .where(ReviewEvent.application_id == application_id)
        .order_by(ReviewEvent.id.desc())
    ).all()
    return [presenters.event_out(e) for e in events]


@router.get("/review-queue", response_model=Page)
def review_queue(
    risk_band: Optional[List[str]] = Query(default=None),
    flagged: Optional[bool] = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(any_user),
    session: Session = Depends(get_session),
):
    base = (
        select(LoanApplication, CreditAssessment)
        .join(
            CreditAssessment,
            (CreditAssessment.application_id == LoanApplication.id) & CreditAssessment.is_current,
        )
        .where(LoanApplication.status.in_(["AWAITING_REVIEW"]))
    )
    if risk_band:
        base = base.where(CreditAssessment.risk_band.in_(risk_band))
    if flagged is True:
        base = base.where(func.jsonb_array_length(CreditAssessment.review_flags) > 0)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.execute(base.order_by(CreditAssessment.priority_key).limit(limit).offset(offset)).all()
    items = [presenters.list_item(session, a, assessment, None, None) for a, assessment in rows]
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/applicants/{applicant_id}", response_model=ApplicantOut)
def get_applicant(
    applicant_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
):
    row = session.get(Applicant, applicant_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Applicant not found.")
    return row
