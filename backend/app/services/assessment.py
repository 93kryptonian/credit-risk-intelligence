"""Assessment use case: score with both models, explain, apply the risk rules,
store an immutable assessment.

Nothing here computes a prediction, a feature or an explanation. It calls
``creditrisk_ml`` (validation, shared feature derivation, scoring, tree SHAP,
scorecard points, reason codes) and stores what comes back.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from creditrisk_ml.explain import Explanation, explain_matrix
from creditrisk_ml.features import derive_features
from creditrisk_ml.reasons import CATALOG_VERSION, ELIGIBILITY_VERSION, select_reason_codes
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.intake import input_hash, information_provided, record_for_scoring, segments_for
from app.models import (
    ROLE_CHALLENGER,
    ROLE_CHAMPION,
    STATUS_AWAITING_REVIEW,
    STATUS_SCORING_FAILED,
    STATUS_SUBMITTED,
    AssessmentModelResult,
    CreditAssessment,
    LoanApplication,
    ModelVersion,
    ReviewEvent,
    RiskRuleSet,
    User,
)
from app.rules import RuleInputs, RuleSetDocument, apply_rules
from app.services.runtime import LoadedModel, ModelRuntime, ModelUnavailable

SCORABLE_STATUSES = {STATUS_SUBMITTED, STATUS_SCORING_FAILED}


@dataclass
class AssessmentOutcome:
    assessment: CreditAssessment
    created: bool
    reactivated: bool = False


def _model_set_hash(models: List[ModelVersion]) -> str:
    parts = sorted(f"{m.role}:{m.model_id}@{m.version}:{m.manifest_sha256}" for m in models)
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def active_models(session: Session) -> List[ModelVersion]:
    rows = list(session.scalars(select(ModelVersion).where(ModelVersion.active).order_by(ModelVersion.role)))
    if not any(r.role == ROLE_CHAMPION for r in rows):
        raise ModelUnavailable("No scoring model is registered. Ask an administrator to register one.")
    return rows


def active_rule_set(session: Session) -> RiskRuleSet:
    row = session.scalars(select(RiskRuleSet).where(RiskRuleSet.active)).first()
    if row is None:
        raise ModelUnavailable("No risk rule set is active. Ask an administrator to activate one.")
    return row


def _frame(record: Dict[str, Any]) -> pd.DataFrame:
    frame = pd.DataFrame([record])
    return frame.astype(object).where(frame.notna(), np.nan)


def _reason_payload(explanation: Explanation, model_label: str, limit: int) -> Dict[str, Any]:
    if explanation.method != "scorecard_points":
        return {
            "catalog_version": CATALOG_VERSION,
            "eligibility_version": ELIGIBILITY_VERSION,
            "source_model": None,
            "codes": [],
        }
    by_feature = {c.feature: c for c in explanation.contributions}
    codes = []
    for r in select_reason_codes(explanation.contributions, limit):
        codes.append(
            {
                "code": r.code,
                "text": r.text,
                "amount": r.amount,
                "sources": [
                    {
                        "feature": s.feature,
                        "label": by_feature[s.feature].label,
                        "value": by_feature[s.feature].value,
                        "value_kind": by_feature[s.feature].value_kind,
                        "amount": s.amount,
                    }
                    for s in r.sources
                ],
            }
        )
    return {
        "catalog_version": CATALOG_VERSION,
        "eligibility_version": ELIGIBILITY_VERSION,
        "source_model": model_label,
        "codes": codes,
    }


def assess_application(
    session: Session,
    runtime: ModelRuntime,
    application: LoanApplication,
    actor: Optional[User],
    reason_limit: int,
) -> AssessmentOutcome:
    """Assess one application. The caller holds a row lock on it and commits.

    Returns the existing assessment when inputs, model versions and rule set
    are unchanged; otherwise stores a new one and supersedes the previous.
    Raises ``ModelUnavailable`` or ``creditrisk_ml.InputValidationError``.
    """
    history = application.history
    record = record_for_scoring(application.attributes, history.aggregates if history else {})
    models = active_models(session)
    rule_row = active_rule_set(session)
    rule_set = RuleSetDocument.model_validate(rule_row.document)
    loaded: Dict[str, LoadedModel] = {m.role: runtime.load(m) for m in models}
    champion = loaded[ROLE_CHAMPION]
    contract_version = champion.bundle.contract.version
    contracts = [m.bundle.contract for m in loaded.values()]
    if any(c.version != contract_version or c.input_names != contracts[0].input_names for c in contracts):
        raise ModelUnavailable("The registered models do not share one input contract.")
    # The contract needs every input present. Inputs the form does not collect are empty.
    for name in contracts[0].input_names:
        record.setdefault(name, None)

    digest = input_hash(record, contract_version)
    set_hash = _model_set_hash(models)
    existing = session.scalars(
        select(CreditAssessment).where(
            CreditAssessment.application_id == application.id,
            CreditAssessment.input_hash == digest,
            CreditAssessment.model_set_hash == set_hash,
            CreditAssessment.rule_set_id == rule_row.id,
        )
    ).first()
    previous = session.scalars(
        select(CreditAssessment).where(
            CreditAssessment.application_id == application.id, CreditAssessment.is_current
        )
    ).first()
    if existing is not None:
        reactivated = False
        if not existing.is_current:
            # Same inputs, models and rules as an earlier assessment: make it current again.
            if previous is not None:
                session.execute(
                    update(CreditAssessment)
                    .where(CreditAssessment.id == previous.id)
                    .values(is_current=False)
                )
            session.execute(
                update(CreditAssessment)
                .where(CreditAssessment.id == existing.id)
                .values(is_current=True, superseded_by=None)
            )
            session.flush()
            session.refresh(existing)
            session.add(
                ReviewEvent(
                    application_id=application.id,
                    event_type="ASSESSMENT_REACTIVATED",
                    actor_id=actor.id if actor else None,
                    assessment_id=existing.id,
                    details={"reason": "inputs, models and rules match an earlier assessment"},
                )
            )
            reactivated = True
        return AssessmentOutcome(existing, created=False, reactivated=reactivated)

    frame = _frame(record)
    results: Dict[str, Dict[str, Any]] = {}
    derived_history_sources = 0
    completeness_models = 0.0
    for role, model in loaded.items():
        contract = model.bundle.contract
        validated = contract.validate(frame)
        matrix = contract.build_model_matrix(validated.frame)
        score = model.scorer.score_matrix(validated, matrix, [str(application.id)])[0]
        explanation = explain_matrix(model.bundle, matrix, now=score.scored_at)[0]
        results[role] = {"score": score, "explanation": explanation, "model": model}
        if role == ROLE_CHAMPION:
            derived = derive_features(validated.frame)
            derived_history_sources = int(derived["HISTORY_SOURCE_COUNT"].iloc[0])
            completeness_models = score.input_completeness

    champ_score = results[ROLE_CHAMPION]["score"]
    challenger_score = results.get(ROLE_CHALLENGER, {}).get("score")
    completeness = information_provided(record)
    outcome = apply_rules(
        rule_set,
        RuleInputs(
            champion_pd=champ_score.pd,
            challenger_pd=challenger_score.pd if challenger_score is not None else None,
            completeness=completeness,
            history_source_count=derived_history_sources,
            submitted_at_epoch=application.submitted_at.timestamp(),
        ),
    )

    if previous is not None:
        session.execute(
            update(CreditAssessment).where(CreditAssessment.id == previous.id).values(is_current=False)
        )
    assessment = CreditAssessment(
        application_id=application.id,
        input_hash=digest,
        model_set_hash=set_hash,
        contract_version=contract_version,
        completeness=completeness,
        segments=segments_for(record, application.purpose, derived_history_sources),
        champion_pd=champ_score.pd,
        credit_score=int(round(champ_score.raw_score)),
        rule_set_id=rule_row.id,
        risk_band=outcome.risk_band,
        review_flags=outcome.review_flags,
        system_suggestion=outcome.system_suggestion,
        priority_key=outcome.priority_key,
        rule_trace={
            **outcome.trace,
            "rule_set_version": rule_row.version,
            "challenger_band": outcome.challenger_band,
        },
        is_current=True,
        created_by=actor.id if actor else None,
    )
    session.add(assessment)
    session.flush()
    for role, item in results.items():
        model: LoadedModel = item["model"]
        score = item["score"]
        explanation: Explanation = item["explanation"]
        label = f"{model.model_id}@{model.version}"
        session.add(
            AssessmentModelResult(
                assessment_id=assessment.id,
                model_version_id=model.row_id,
                role=role,
                pd=score.pd,
                raw_score=score.raw_score,
                input_completeness=score.input_completeness,
                out_of_range_features=list(score.out_of_range_features),
                explanation=explanation.to_dict(),
                reason_codes=_reason_payload(explanation, label, reason_limit)
                if role == ROLE_CHAMPION
                else {},
                scored_at=datetime.fromisoformat(score.scored_at),
            )
        )
    if previous is not None:
        session.execute(
            update(CreditAssessment)
            .where(CreditAssessment.id == previous.id)
            .values(superseded_by=assessment.id)
        )

    from_status = application.status
    if application.status in SCORABLE_STATUSES:
        application.status = STATUS_AWAITING_REVIEW
    application.completeness = completeness
    session.add(
        ReviewEvent(
            application_id=application.id,
            event_type="ASSESSED",
            actor_id=actor.id if actor else None,
            assessment_id=assessment.id,
            from_status=from_status,
            to_status=application.status,
            details={
                "risk_band": outcome.risk_band,
                "suggestion": outcome.system_suggestion,
                "flags": outcome.review_flags,
                "models": {r: f"{i['model'].model_id}@{i['model'].version}" for r, i in results.items()},
                "rule_set_version": rule_row.version,
                "supersedes": str(previous.id) if previous is not None else None,
                "model_input_completeness": round(completeness_models, 4),
            },
        )
    )
    session.flush()
    return AssessmentOutcome(assessment, created=True)


def mark_scoring_failed(
    session: Session, application: LoanApplication, actor: Optional[User], message: str
) -> None:
    """Record that scoring could not run. Keeps the application visible and retryable."""
    previous = application.status
    if previous in SCORABLE_STATUSES:
        application.status = STATUS_SCORING_FAILED
    session.add(
        ReviewEvent(
            application_id=application.id,
            event_type="SCORING_FAILED",
            actor_id=actor.id if actor else None,
            from_status=previous,
            to_status=application.status,
            details={"message": message[:300]},
        )
    )
    session.flush()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
