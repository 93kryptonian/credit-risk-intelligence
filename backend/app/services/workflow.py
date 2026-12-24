"""Application and review workflow: submit, correct details, take, release,
note, recommend. Every state change writes an append-only review event in the
same transaction."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from creditrisk_ml.exceptions import InputValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.errors import ApiError
from app.intake import form_to_contract_record
from app.models import (
    STATUS_AWAITING_REVIEW,
    STATUS_IN_REVIEW,
    STATUS_INFORMATION_REQUESTED,
    STATUS_RECOMMENDATION_RECORDED,
    STATUS_SCORING_FAILED,
    STATUS_SUBMITTED,
    Applicant,
    CreditAssessment,
    CreditHistorySnapshot,
    DemoHistoryProfile,
    LoanApplication,
    OverrideReason,
    Recommendation,
    ReviewEvent,
    User,
)
from app.rules import is_override
from app.schemas import ApplicationDetailsUpdate, ApplicationSubmit, NoteIn, RecommendationIn
from app.services.assessment import AssessmentOutcome, assess_application, mark_scoring_failed
from app.services.runtime import ModelRuntime, ModelUnavailable

LOGGER = logging.getLogger("cri.workflow")
MIN_JUSTIFICATION = 10
EDITABLE = {
    STATUS_SUBMITTED,
    STATUS_SCORING_FAILED,
    STATUS_AWAITING_REVIEW,
    STATUS_INFORMATION_REQUESTED,
    STATUS_IN_REVIEW,
}


def _now() -> datetime:
    return clock.now()


def contract_errors(exc: InputValidationError) -> List[Dict[str, Any]]:
    return [{"field": e.get("field", "*"), "message": e.get("message", "invalid")} for e in exc.errors]


def get_locked(session: Session, application_id) -> LoanApplication:
    app = session.scalars(
        select(LoanApplication).where(LoanApplication.id == application_id).with_for_update()
    ).first()
    if app is None:
        raise ApiError(404, "NOT_FOUND", "Application not found.")
    return app


def _next_reference(session: Session, sequence: str, prefix: str) -> str:
    value = session.execute(select(func.nextval(sequence))).scalar_one()
    return f"{prefix}-{int(value):06d}"


def _history(session: Session, profile_key: Optional[str], snapshot, submitted_at: datetime):
    """(source, as_of, aggregates, schema_version) from a profile key or an explicit snapshot."""
    if (profile_key is None) == (snapshot is None):
        raise ApiError(
            422,
            "HISTORY_REQUIRED",
            "Choose a credit-history profile (or supply a history snapshot).",
            [{"field": "history_profile_key", "message": "Choose exactly one credit-history option."}],
        )
    if profile_key is not None:
        profile = session.get(DemoHistoryProfile, profile_key)
        if profile is None or not profile.active:
            raise ApiError(
                422,
                "UNKNOWN_HISTORY_PROFILE",
                "That credit-history profile does not exist.",
                [{"field": "history_profile_key", "message": "Unknown profile."}],
            )
        return (
            f"demo_profile:{profile.profile_key}",
            submitted_at,
            dict(profile.aggregates),
            profile.schema_version,
        )
    if snapshot.as_of > submitted_at:
        raise ApiError(
            422,
            "SNAPSHOT_AFTER_SUBMISSION",
            "The credit history is dated after the application was submitted.",
            [{"field": "history_snapshot.as_of", "message": "Must not be later than the submission time."}],
        )
    return snapshot.source, snapshot.as_of, dict(snapshot.aggregates), "1.0.0"


def submit_application(
    session: Session, runtime: ModelRuntime, body: ApplicationSubmit, actor: User, reason_limit: int
) -> tuple[LoanApplication, str, Optional[str]]:
    """Create an application and try to assess it. Returns the application,
    ``completed`` or ``failed`` and a message. Submission is committed before
    scoring starts, so a scoring problem never loses the application."""
    submitted_at = body.submitted_at or _now()
    if body.submitted_at and body.submitted_at > _now():
        raise ApiError(
            422,
            "SUBMITTED_IN_FUTURE",
            "The submission time is in the future.",
            [{"field": "submitted_at", "message": "Must not be in the future."}],
        )
    source, as_of, aggregates, schema_version = _history(
        session, body.history_profile_key, body.history_snapshot, submitted_at
    )

    if body.applicant_id is not None:
        applicant = session.get(Applicant, body.applicant_id)
        if applicant is None:
            raise ApiError(404, "NOT_FOUND", "Applicant not found.")
    else:
        applicant = Applicant(
            external_ref=_next_reference(session, "applicant_ref_seq", "APL"), source="synthetic"
        )
        session.add(applicant)
        session.flush()

    record = form_to_contract_record(body.form)
    record.update(body.attribute_overrides)
    app = LoanApplication(
        reference=_next_reference(session, "application_ref_seq", "APP"),
        applicant_id=applicant.id,
        product="CASH_LOAN",
        purpose=body.form.purpose,
        submitted_at=submitted_at,
        status=STATUS_SUBMITTED,
        form=body.form.model_dump(mode="json"),
        attributes=record,
        input_schema_version=schema_version,
        created_by=actor.id,
    )
    session.add(app)
    session.flush()
    session.add(
        CreditHistorySnapshot(
            application_id=app.id,
            as_of=as_of,
            source=source,
            aggregates=aggregates,
            schema_version=schema_version,
        )
    )
    session.add(
        ReviewEvent(
            application_id=app.id,
            event_type="SUBMITTED",
            actor_id=actor.id,
            to_status=STATUS_SUBMITTED,
            details={"history_source": source},
        )
    )
    session.commit()

    return _assess_after_change(session, runtime, app.id, actor, reason_limit, first=True)


def _assess_after_change(session, runtime, application_id, actor, reason_limit, first=False):
    app = get_locked(session, application_id)
    try:
        assess_application(session, runtime, app, actor, reason_limit)
        session.commit()
        session.refresh(app)
        return app, "completed", None
    except ModelUnavailable as exc:
        session.rollback()
        app = get_locked(session, application_id)
        mark_scoring_failed(session, app, actor, str(exc))
        session.commit()
        return app, "failed", str(exc)
    except InputValidationError as exc:
        session.rollback()
        app = get_locked(session, application_id)
        errors = contract_errors(exc)
        mark_scoring_failed(
            session,
            app,
            actor,
            "Input did not match the model's contract: "
            + "; ".join(f"{e['field']}: {e['message']}" for e in errors[:5]),
        )
        session.commit()
        return app, "failed", "The application data did not match what the model accepts."


def update_details(
    session: Session,
    runtime: ModelRuntime,
    application_id,
    body: ApplicationDetailsUpdate,
    actor: User,
    reason_limit: int,
):
    app = get_locked(session, application_id)
    if app.status not in EDITABLE:
        raise ApiError(
            409,
            "INVALID_STATUS_TRANSITION",
            "A recorded recommendation closes the application; it can no longer be edited.",
        )
    if app.status == STATUS_IN_REVIEW and app.assigned_to != actor.id:
        raise ApiError(409, "APPLICATION_ALREADY_TAKEN", "Another analyst is working on this application.")
    changed: List[str] = []
    if body.form is not None:
        old = app.form
        new = body.form.model_dump(mode="json")
        changed = sorted(k for k in new if old.get(k) != new[k])
        record = form_to_contract_record(body.form)
        extra = {k: v for k, v in app.attributes.items() if k not in record and k not in old}
        record.update(extra)
        app.form, app.attributes, app.purpose = new, record, body.form.purpose
    if body.history_profile_key is not None:
        source, as_of, aggregates, version = _history(
            session, body.history_profile_key, None, app.submitted_at
        )
        if app.history is None or app.history.source != source:
            changed.append("credit history")
        if app.history is None:
            session.add(
                CreditHistorySnapshot(
                    application_id=app.id,
                    as_of=as_of,
                    source=source,
                    aggregates=aggregates,
                    schema_version=version,
                )
            )
        else:
            app.history.source, app.history.as_of, app.history.aggregates = source, as_of, aggregates
    if not changed:
        raise ApiError(422, "NO_CHANGES", "Nothing was changed.")
    session.add(
        ReviewEvent(
            application_id=app.id,
            event_type="DETAILS_UPDATED",
            actor_id=actor.id,
            note=body.reason,
            details={"changed_fields": changed},
        )
    )
    session.commit()
    app, scoring, message = _assess_after_change(session, runtime, application_id, actor, reason_limit)
    if scoring == "completed" and app.status == STATUS_INFORMATION_REQUESTED:
        app = get_locked(session, application_id)
        app.status = STATUS_AWAITING_REVIEW
        session.add(
            ReviewEvent(
                application_id=app.id,
                event_type="INFORMATION_RECEIVED",
                actor_id=actor.id,
                from_status=STATUS_INFORMATION_REQUESTED,
                to_status=STATUS_AWAITING_REVIEW,
            )
        )
        session.commit()
    return app, scoring, message


def assess(
    session: Session, runtime: ModelRuntime, application_id, actor: User, reason_limit: int
) -> tuple[LoanApplication, AssessmentOutcome]:
    app = get_locked(session, application_id)
    try:
        outcome = assess_application(session, runtime, app, actor, reason_limit)
        session.commit()
        return app, outcome
    except ModelUnavailable as exc:
        session.rollback()
        app = get_locked(session, application_id)
        mark_scoring_failed(session, app, actor, str(exc))
        session.commit()
        raise ApiError(503, "MODEL_UNAVAILABLE", str(exc)) from exc
    except InputValidationError as exc:
        session.rollback()
        raise ApiError(
            422,
            "CONTRACT_VIOLATION",
            "The application data does not match what the model accepts.",
            contract_errors(exc),
        ) from exc


def take(session: Session, application_id, actor: User) -> LoanApplication:
    app = get_locked(session, application_id)
    if app.status == STATUS_IN_REVIEW:
        if app.assigned_to == actor.id:
            return app
        raise ApiError(
            409, "APPLICATION_ALREADY_TAKEN", "Another analyst is already working on this application."
        )
    if app.status != STATUS_AWAITING_REVIEW:
        raise ApiError(409, "INVALID_STATUS_TRANSITION", "This application is not waiting for review.")
    app.status, app.assigned_to = STATUS_IN_REVIEW, actor.id
    session.add(
        ReviewEvent(
            application_id=app.id,
            event_type="TAKEN",
            actor_id=actor.id,
            from_status=STATUS_AWAITING_REVIEW,
            to_status=STATUS_IN_REVIEW,
        )
    )
    session.commit()
    return app


def release(session: Session, application_id, actor: User) -> LoanApplication:
    app = get_locked(session, application_id)
    if app.status != STATUS_IN_REVIEW:
        raise ApiError(409, "INVALID_STATUS_TRANSITION", "This application is not in review.")
    if app.assigned_to != actor.id:
        raise ApiError(
            409, "APPLICATION_ALREADY_TAKEN", "Only the analyst who took the application can release it."
        )
    app.status, app.assigned_to = STATUS_AWAITING_REVIEW, None
    session.add(
        ReviewEvent(
            application_id=app.id,
            event_type="RELEASED",
            actor_id=actor.id,
            from_status=STATUS_IN_REVIEW,
            to_status=STATUS_AWAITING_REVIEW,
        )
    )
    session.commit()
    return app


def add_note(session: Session, application_id, body: NoteIn, actor: User) -> ReviewEvent:
    app = get_locked(session, application_id)
    event = ReviewEvent(
        application_id=app.id, event_type="NOTE_ADDED", actor_id=actor.id, note=body.text.strip()
    )
    if not event.note:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "A note cannot be empty.",
            [{"field": "text", "message": "Enter a note."}],
        )
    session.add(event)
    session.commit()
    return event


def record_recommendation(
    session: Session, application_id, body: RecommendationIn, actor: User
) -> Recommendation:
    app = get_locked(session, application_id)
    if app.status != STATUS_IN_REVIEW:
        raise ApiError(
            409, "INVALID_STATUS_TRANSITION", "Take the application before recording a recommendation."
        )
    if app.assigned_to != actor.id:
        raise ApiError(409, "APPLICATION_ALREADY_TAKEN", "Another analyst is working on this application.")
    current = session.scalars(
        select(CreditAssessment).where(CreditAssessment.application_id == app.id, CreditAssessment.is_current)
    ).first()
    if current is None:
        raise ApiError(409, "INVALID_STATUS_TRANSITION", "The application has no assessment yet.")
    if current.id != body.assessment_id:
        raise ApiError(
            409,
            "ASSESSMENT_SUPERSEDED",
            "A newer assessment exists. Review it before recording a recommendation.",
        )
    override = is_override(current.system_suggestion, body.recommendation)
    justification = (body.justification or "").strip() or None
    reason_code = body.override_reason_code
    if override:
        problems = []
        reason = session.get(OverrideReason, reason_code) if reason_code else None
        if reason is None or not reason.active:
            problems.append(
                {
                    "field": "override_reason_code",
                    "message": "Choose a reason for departing from the suggestion.",
                }
            )
        if justification is None or len(justification) < MIN_JUSTIFICATION:
            problems.append(
                {
                    "field": "justification",
                    "message": f"Explain the decision in writing (at least {MIN_JUSTIFICATION} characters).",
                }
            )
        if problems:
            raise ApiError(
                422,
                "OVERRIDE_JUSTIFICATION_REQUIRED",
                "This recommendation departs from the system's suggestion and needs a reason and a written justification.",
                problems,
            )
    notes = (body.notes or "").strip() or None
    if body.recommendation == "REQUEST_INFORMATION" and notes is None:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Say what information is needed.",
            [{"field": "notes", "message": "Describe the information that is needed."}],
        )
    rec = Recommendation(
        application_id=app.id,
        assessment_id=current.id,
        analyst_id=actor.id,
        recommendation=body.recommendation,
        system_suggestion=current.system_suggestion,
        is_override=override,
        override_reason_code=reason_code if override else None,
        justification=justification,
        notes=notes,
    )
    session.add(rec)
    to_status = (
        STATUS_INFORMATION_REQUESTED
        if body.recommendation == "REQUEST_INFORMATION"
        else STATUS_RECOMMENDATION_RECORDED
    )
    from_status = app.status
    app.status, app.assigned_to = to_status, None
    session.flush()
    session.add(
        ReviewEvent(
            application_id=app.id,
            event_type="RECOMMENDATION_RECORDED",
            actor_id=actor.id,
            assessment_id=current.id,
            from_status=from_status,
            to_status=to_status,
            note=notes,
            details={
                "recommendation": body.recommendation,
                "system_suggestion": current.system_suggestion,
                "is_override": override,
                "override_reason_code": rec.override_reason_code,
            },
        )
    )
    session.commit()
    session.refresh(rec)
    return rec
