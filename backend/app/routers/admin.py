from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import admin_only, any_user, get_runtime, get_session
from app.errors import ApiError
from app.model_info import describe, offline_metrics
from app.models import ModelVersion, RiskRuleSet, User
from app.rules import RuleSetDocument, document_sha256
from app.schemas import ModelOut, ModelRegister, RuleSetCreate, RuleSetOut, UserCreate, UserOut
from app.security import hash_password
from app.services.runtime import ModelRuntime

router = APIRouter(tags=["administration"])


def _model_out(m: ModelVersion) -> ModelOut:
    return ModelOut(
        id=m.id,
        model_id=m.model_id,
        version=m.version,
        role=m.role,
        display_name=m.description.get("display_name", m.model_id),
        family=m.family,
        active=m.active,
        manifest_sha256=m.manifest_sha256,
        contract_version=m.contract_version,
        offline_metrics=m.offline_metrics,
        description=m.description,
        created_at=m.created_at,
    )


@router.get("/models", response_model=List[ModelOut])
def list_models(_: User = Depends(any_user), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(ModelVersion).order_by(
            ModelVersion.active.desc(), ModelVersion.role, ModelVersion.created_at.desc()
        )
    )
    return [_model_out(m) for m in rows]


@router.get("/models/{model_version_id}", response_model=ModelOut)
def get_model(
    model_version_id: uuid.UUID, _: User = Depends(any_user), session: Session = Depends(get_session)
):
    row = session.get(ModelVersion, model_version_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Model not found.")
    return _model_out(row)


@router.post("/models", response_model=ModelOut, status_code=201)
def register_model(
    body: ModelRegister,
    user: User = Depends(admin_only),
    session: Session = Depends(get_session),
    runtime: ModelRuntime = Depends(get_runtime),
):
    """Register a bundle as the active model for a role. The digest you supply is
    the trusted one: the bundle is loaded and verified against it first."""
    bundle, error = runtime.verify(body.bundle_path, body.manifest_sha256)
    if bundle is None:
        raise ApiError(422, "BUNDLE_REJECTED", f"The bundle could not be verified: {error}")
    existing = session.scalars(select(ModelVersion).where(ModelVersion.active)).all()
    others = [m for m in existing if m.role != body.role]
    if others and any(m.contract_version != bundle.contract.version for m in others):
        raise ApiError(
            422, "CONTRACT_MISMATCH", "The bundle's input contract differs from the other active model."
        )
    session.execute(
        update(ModelVersion).where(ModelVersion.active, ModelVersion.role == body.role).values(active=False)
    )
    row = ModelVersion(
        model_id=bundle.model_id,
        version=bundle.model_version,
        family=bundle.model_family,
        role=body.role,
        manifest_sha256=bundle.manifest_sha256,
        bundle_path=body.bundle_path,
        contract_version=bundle.contract.version,
        offline_metrics=offline_metrics(bundle),
        description=describe(bundle),
        active=True,
        registered_by=user.id,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise ApiError(409, "CONFLICT", "That model version is already registered.")
    return _model_out(row)


def _rule_out(r: RiskRuleSet) -> RuleSetOut:
    return RuleSetOut(
        id=r.id,
        rule_set_key=r.rule_set_key,
        version=r.version,
        active=r.active,
        document=r.document,
        document_sha256=r.document_sha256,
        created_at=r.created_at,
    )


@router.get("/rule-sets", response_model=List[RuleSetOut])
def list_rule_sets(_: User = Depends(any_user), session: Session = Depends(get_session)):
    return [
        _rule_out(r)
        for r in session.scalars(
            select(RiskRuleSet).order_by(RiskRuleSet.rule_set_key, RiskRuleSet.version.desc())
        )
    ]


@router.post("/rule-sets", response_model=RuleSetOut, status_code=201)
def create_rule_set(
    body: RuleSetCreate, user: User = Depends(admin_only), session: Session = Depends(get_session)
):
    """A change is a new, inactive version. Activate it separately."""
    try:
        document = RuleSetDocument.model_validate(body.document)
    except ValidationError as exc:
        raise ApiError(
            422,
            "INVALID_RULE_SET",
            "The rule set is not valid.",
            [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()],
        )
    key = document.rule_set_key
    version = (
        session.scalar(select(func.max(RiskRuleSet.version)).where(RiskRuleSet.rule_set_key == key)) or 0
    ) + 1
    payload = document.model_dump(mode="json")
    row = RiskRuleSet(
        rule_set_key=key,
        version=version,
        document=payload,
        document_sha256=document_sha256(payload),
        active=False,
        created_by=user.id,
    )
    session.add(row)
    session.commit()
    return _rule_out(row)


@router.post("/rule-sets/{rule_set_id}/activate", response_model=RuleSetOut)
def activate_rule_set(
    rule_set_id: uuid.UUID, user: User = Depends(admin_only), session: Session = Depends(get_session)
):
    row = session.get(RiskRuleSet, rule_set_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Rule set not found.")
    session.execute(
        update(RiskRuleSet)
        .where(RiskRuleSet.rule_set_key == row.rule_set_key, RiskRuleSet.active)
        .values(active=False)
    )
    session.execute(update(RiskRuleSet).where(RiskRuleSet.id == row.id).values(active=True))
    session.commit()
    session.refresh(row)
    return _rule_out(row)


@router.get("/users", response_model=List[UserOut])
def list_users(_: User = Depends(admin_only), session: Session = Depends(get_session)):
    return list(session.scalars(select(User).order_by(User.username)))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, _: User = Depends(admin_only), session: Session = Depends(get_session)):
    if session.scalars(select(User).where(User.username == body.username)).first():
        raise ApiError(409, "CONFLICT", "That username is taken.")
    row = User(
        username=body.username,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        role=body.role,
    )
    session.add(row)
    session.commit()
    return row
