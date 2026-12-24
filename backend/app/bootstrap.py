"""Reference data and demonstration setup: override reasons, demonstration
history profiles, the default rule set, users and (optionally) model
registration. Every function is idempotent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.demo_profiles import profile_rows
from app.model_info import describe, offline_metrics
from app.models import (
    DemoHistoryProfile,
    ModelVersion,
    OverrideReason,
    RiskRuleSet,
    User,
)
from app.rules import DEFAULT_RULE_SET, RuleSetDocument, document_sha256
from app.security import hash_password
from app.services.runtime import ModelRuntime

OVERRIDE_REASONS = [
    ("ADDITIONAL_INFORMATION", "Additional information received"),
    ("DATA_CORRECTION", "Data correction"),
    ("POLICY_EXCEPTION", "Policy exception"),
    ("MODEL_LIMITATION", "Model limitation"),
    ("OTHER", "Other"),
]


def ensure_reference_data(session: Session) -> None:
    for position, (code, description) in enumerate(OVERRIDE_REASONS):
        if session.get(OverrideReason, code) is None:
            session.add(OverrideReason(code=code, description=description, sort_order=position))
    for row in profile_rows():
        existing = session.get(DemoHistoryProfile, row["profile_key"])
        if existing is None:
            session.add(DemoHistoryProfile(**row))
    session.commit()


def ensure_rule_set(session: Session) -> RiskRuleSet:
    active = session.scalars(select(RiskRuleSet).where(RiskRuleSet.active)).first()
    if active is not None:
        return active
    document = RuleSetDocument.model_validate(DEFAULT_RULE_SET).model_dump(mode="json")
    version = 1 + len(
        session.scalars(select(RiskRuleSet).where(RiskRuleSet.rule_set_key == document["rule_set_key"])).all()
    )
    row = RiskRuleSet(
        rule_set_key=document["rule_set_key"],
        version=version,
        document=document,
        document_sha256=document_sha256(document),
        active=True,
    )
    session.add(row)
    session.commit()
    return row


def ensure_user(session: Session, username: str, display_name: str, password: str, role: str) -> User:
    user = session.scalars(select(User).where(User.username == username)).first()
    if user is None:
        user = User(
            username=username, display_name=display_name, password_hash=hash_password(password), role=role
        )
        session.add(user)
        session.commit()
    return user


def register_bundles_from_digests(
    session: Session, runtime: ModelRuntime, digests_file: Path, admin: Optional[User]
) -> list[str]:
    """Register the models listed in a training run's ``bundle_digests.json``.

    The digests file is the output of the trusted training run on this machine;
    the digest in it becomes the trusted digest stored in ``model_versions``.
    The first listed scorecard is the champion and the XGBoost model the challenger.
    """
    digests = json.loads(Path(digests_file).read_text())
    base = Path(digests_file).parent
    registered = []
    for _, entry in digests.items():
        bundle_dir = (base / entry["path"]).resolve()
        try:
            relative = str(bundle_dir.relative_to(runtime.bundle_dir.resolve()))
        except ValueError:
            relative = None
        if relative is None:
            raise ValueError(f"{bundle_dir} is not inside the bundle directory {runtime.bundle_dir}")
        bundle, error = runtime.verify(relative, entry["manifest_sha256"])
        if bundle is None:
            raise ValueError(f"bundle {relative} rejected: {error}")
        role = "champion" if bundle.model_family == "woe_logistic_scorecard" else "challenger"
        exists = session.scalars(
            select(ModelVersion).where(
                ModelVersion.model_id == bundle.model_id, ModelVersion.version == bundle.model_version
            )
        ).first()
        if exists is not None:
            registered.append(f"{bundle.model_id}@{bundle.model_version} (already registered)")
            continue
        session.execute(
            update(ModelVersion).where(ModelVersion.active, ModelVersion.role == role).values(active=False)
        )
        session.add(
            ModelVersion(
                model_id=bundle.model_id,
                version=bundle.model_version,
                family=bundle.model_family,
                role=role,
                manifest_sha256=bundle.manifest_sha256,
                bundle_path=relative,
                contract_version=bundle.contract.version,
                offline_metrics=offline_metrics(bundle),
                description=describe(bundle),
                active=True,
                registered_by=admin.id if admin else None,
            )
        )
        registered.append(f"{bundle.model_id}@{bundle.model_version} as {role}")
    session.commit()
    return registered
