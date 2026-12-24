"""Demonstration data: synthetic applicants, run through the real application
code so every score and explanation is a genuine model output.

* The applicants are **synthetic**. No competition row, and nothing derived from
  one, is used. A fixed random seed makes the set reproducible.
* Applications are submitted, assessed and reviewed through the same service
  functions the API uses, with the clock set to a past time so trends and
  history look like a working portfolio.
* Without a registered model nothing is created: this module never invents a
  prediction.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.intake import PURPOSES, ApplicationForm
from app.models import (
    ROLE_ADMIN,
    ROLE_ANALYST,
    CreditAssessment,
    LoanApplication,
    ModelVersion,
    User,
)
from app.schemas import ApplicationSubmit, NoteIn, RecommendationIn
from app.services import workflow
from app.services.runtime import ModelRuntime

SEED = 20261221
DEFAULT_COUNT = 72

JUSTIFICATIONS = {
    "ADDITIONAL_INFORMATION": "Payslips and an employer letter received since the assessment support a higher income than declared.",
    "DATA_CORRECTION": "Declared income was entered with a typing error and has been corrected against the supporting documents.",
    "POLICY_EXCEPTION": "Long-standing customer relationship; exception agreed with the portfolio lead for this case.",
    "MODEL_LIMITATION": "The estimate relies heavily on missing external scores, so it is not reliable for this applicant.",
    "OTHER": "Reviewed the full file and the circumstances differ materially from what the estimate reflects.",
}
NOTES = [
    "Income documents requested and checked.",
    "Called the applicant to confirm the loan purpose.",
    "Repayment history looks consistent with the declared profile.",
    "Compared the second opinion with the primary assessment; no concerns beyond the flags.",
    "Existing obligations at other lenders reviewed.",
]


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _pick(rng: random.Random, weights: Dict[str, float]) -> str:
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def make_form(rng: random.Random):
    """One synthetic applicant. Returns the form and the chosen history profile."""
    quality = rng.gauss(0, 1)  # latent "creditworthiness"; shapes scores and history
    age = int(_clip(rng.gauss(40, 11), 21, 66))
    employed = not (age >= 58 and rng.random() < 0.55) and rng.random() > 0.06
    years_employed = round(_clip(rng.gammavariate(2.0, 3.2), 0.2, age - 18), 1) if employed else None
    raw_income = math.exp(rng.gauss(math.log(150_000), 0.45)) * (1.1 if quality > 0.8 else 1.0)
    income = float(_clip(round(raw_income / 1000) * 1000, 40_000, 900_000))
    credit = float(round(income * rng.uniform(1.0, 4.2) / 5000) * 5000)
    term = rng.choice([12, 18, 24, 36, 48, 60])
    annuity = float(round(credit / term * rng.uniform(1.05, 1.25) / 100) * 100)
    children = min(rng.choices([0, 1, 2, 3, 4], weights=[40, 28, 22, 7, 3])[0], 4)
    household = children + 1 + (1 if rng.random() < 0.55 else 0)

    def ext(q: float, missing: float):
        if rng.random() < missing:
            return None
        return round(_clip(0.52 + 0.16 * q + rng.gauss(0, 0.1), 0.02, 0.95), 3)

    form = ApplicationForm(
        purpose=rng.choice(PURPOSES),
        credit_amount=credit,
        annuity=annuity,
        goods_price=None
        if rng.random() < 0.15
        else float(round(credit * rng.uniform(0.85, 1.0) / 5000) * 5000),
        annual_income=income,
        age_years=age,
        employment="employed" if employed else "not_employed",
        years_employed=years_employed,
        children=children,
        household_size=household,
        region_rating=rng.choices([1, 2, 3], weights=[12, 62, 26])[0],
        years_at_address=round(_clip(rng.gammavariate(2.0, 3.5), 0.1, age - 16), 1),
        years_since_id_issued=round(rng.uniform(0.3, 15), 1),
        years_since_phone_change=None if rng.random() < 0.08 else round(rng.uniform(0.1, 9), 1),
        own_car_age=None if rng.random() < 0.65 else round(rng.uniform(0, 16), 0),
        external_score_1=ext(quality, 0.3),
        external_score_2=ext(quality, 0.01),
        external_score_3=ext(quality, 0.2),
    )
    if quality > 0.5:
        profile = _pick(
            rng,
            {
                "established_clean": 60,
                "limited_history": 20,
                "thin_file": 14,
                "heavy_credit_use": 4,
                "recent_late_payments": 2,
            },
        )
    elif quality > -0.5:
        profile = _pick(
            rng,
            {
                "established_clean": 35,
                "limited_history": 25,
                "thin_file": 14,
                "heavy_credit_use": 14,
                "recent_late_payments": 12,
            },
        )
    else:
        profile = _pick(
            rng,
            {
                "established_clean": 12,
                "limited_history": 18,
                "thin_file": 12,
                "heavy_credit_use": 26,
                "recent_late_payments": 32,
            },
        )
    return form, profile


def seed_users(session: Session, password: str) -> Dict[str, User]:
    from app.bootstrap import ensure_user

    return {
        "admin": ensure_user(session, "admin", "Morgan Admin", password, ROLE_ADMIN),
        "analyst": ensure_user(session, "analyst", "Riley Analyst", password, ROLE_ANALYST),
        "analyst2": ensure_user(session, "analyst2", "Sam Analyst", password, ROLE_ANALYST),
        "analyst3": ensure_user(session, "analyst3", "Jordan Analyst", password, ROLE_ANALYST),
    }


def seed_applications(
    session: Session,
    runtime: ModelRuntime,
    settings: Settings,
    users: Dict[str, User],
    count: int = DEFAULT_COUNT,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """Create ``count`` synthetic applications. Idempotent: does nothing when
    synthetic applications already exist."""
    if session.scalar(select(func.count()).select_from(LoanApplication)):
        return {"created": 0, "skipped": 1}
    if not session.scalars(select(ModelVersion).where(ModelVersion.active)).first():
        raise RuntimeError(
            "No scoring model is registered, so no demonstration applications were created. "
            "Register a model bundle first (creditrisk-admin register-models)."
        )
    rng = random.Random(SEED)
    now = now or datetime.now(timezone.utc)
    analysts = [users["analyst"], users["analyst2"], users["analyst3"]]
    stats = {"created": 0, "recommended": 0, "overrides": 0, "in_review": 0, "info_requested": 0, "failed": 0}
    forms = [make_form(rng) for _ in range(count)]
    # Oldest first, so references increase with time.
    offsets = sorted((rng.uniform(0.2, 58) for _ in range(count)), reverse=True)

    try:
        for (form, profile), age_days in zip(forms, offsets):
            t = now - timedelta(days=age_days)
            clock.set_clock(lambda t=t: t)
            actor = rng.choice(analysts)
            body = ApplicationSubmit(form=form, history_profile_key=profile, submitted_at=t)
            app, scoring, _msg = workflow.submit_application(
                session, runtime, body, actor, settings.reason_code_limit
            )
            stats["created"] += 1
            if scoring != "completed":
                stats["failed"] += 1
                continue
            # Older applications are more likely to have been worked.
            progress = rng.random() + min(age_days / 60, 1) * 0.55
            if progress < 0.55:
                continue  # still awaiting review
            analyst = rng.choice(analysts)
            taken_at = t + timedelta(hours=rng.uniform(1, 30))
            clock.set_clock(lambda: taken_at)
            workflow.take(session, app.id, analyst)
            if rng.random() < 0.6:
                workflow.add_note(session, app.id, NoteIn(text=rng.choice(NOTES)), analyst)
            if progress < 0.7:
                stats["in_review"] += 1
                continue
            session.refresh(app)
            current = session.scalars(
                select(CreditAssessment).where(
                    CreditAssessment.application_id == app.id, CreditAssessment.is_current
                )
            ).first()
            decided_at = taken_at + timedelta(hours=rng.uniform(1, 50))
            clock.set_clock(lambda: decided_at)
            if rng.random() < 0.1:
                rec = RecommendationIn(
                    assessment_id=current.id,
                    recommendation="REQUEST_INFORMATION",
                    notes="Please provide the last three payslips and a proof of address.",
                )
                stats["info_requested"] += 1
            else:
                suggestion = current.system_suggestion
                follow = {
                    "APPROVE": "APPROVE",
                    "DECLINE": "DECLINE",
                    "REFER": rng.choice(["APPROVE", "DECLINE"]),
                }[suggestion]
                depart = suggestion in ("APPROVE", "DECLINE") and rng.random() < 0.18
                choice = {"APPROVE": "DECLINE", "DECLINE": "APPROVE"}[follow] if depart else follow
                if depart:
                    code = rng.choice(list(JUSTIFICATIONS))
                    rec = RecommendationIn(
                        assessment_id=current.id,
                        recommendation=choice,
                        override_reason_code=code,
                        justification=JUSTIFICATIONS[code],
                        notes="Departed from the system suggestion after review.",
                    )
                    stats["overrides"] += 1
                else:
                    rec = RecommendationIn(
                        assessment_id=current.id,
                        recommendation=choice,
                        notes="Consistent with the assessment and the file.",
                    )
                stats["recommended"] += 1
            workflow.record_recommendation(session, app.id, rec, analyst)
    finally:
        clock.set_clock(None)
    return stats
