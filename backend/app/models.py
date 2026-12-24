"""SQLAlchemy ORM models. The schema is described in docs/database/database-design.md.

Assessments, model results, recommendations and review events are insert-only:
database triggers (see the first migration) reject UPDATE and DELETE on them,
except for flipping ``is_current`` / ``superseded_by`` on an assessment.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app import clock
from app.ids import uuid7

ROLE_ANALYST = "analyst"
ROLE_ADMIN = "administrator"
ROLES = (ROLE_ANALYST, ROLE_ADMIN)

STATUS_SUBMITTED = "SUBMITTED"
STATUS_SCORING_FAILED = "SCORING_FAILED"
STATUS_AWAITING_REVIEW = "AWAITING_REVIEW"
STATUS_IN_REVIEW = "IN_REVIEW"
STATUS_RECOMMENDATION_RECORDED = "RECOMMENDATION_RECORDED"
STATUS_INFORMATION_REQUESTED = "INFORMATION_REQUESTED"
STATUSES = (
    STATUS_SUBMITTED,
    STATUS_SCORING_FAILED,
    STATUS_AWAITING_REVIEW,
    STATUS_IN_REVIEW,
    STATUS_RECOMMENDATION_RECORDED,
    STATUS_INFORMATION_REQUESTED,
)

ROLE_CHAMPION = "champion"
ROLE_CHALLENGER = "challenger"


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)


def _now() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), default=clock.now, server_default=func.now(), nullable=False
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role in ('analyst','administrator')", name="users_role_check"),)

    id: Mapped[uuid.UUID] = _pk()
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _now()


class Applicant(Base):
    """Pseudonymous: a reference only. No names, national IDs, contacts or addresses."""

    __tablename__ = "applicants"

    id: Mapped[uuid.UUID] = _pk()
    external_ref: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="synthetic")
    created_at: Mapped[datetime] = _now()


class LoanApplication(Base):
    __tablename__ = "loan_applications"
    __table_args__ = (
        CheckConstraint(
            "status in ('SUBMITTED','SCORING_FAILED','AWAITING_REVIEW','IN_REVIEW',"
            "'RECOMMENDATION_RECORDED','INFORMATION_REQUESTED')",
            name="loan_applications_status_check",
        ),
        Index("ix_loan_applications_status_submitted", "status", "submitted_at"),
        Index("ix_loan_applications_assigned", "assigned_to"),
    )

    id: Mapped[uuid.UUID] = _pk()
    reference: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    applicant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applicants.id"), nullable=False)
    product: Mapped[str] = mapped_column(String(32), nullable=False, default="CASH_LOAN")
    purpose: Mapped[Optional[str]] = mapped_column(String(48))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    assigned_to: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))
    #: What the analyst entered (the simple form). Shown on screens.
    form: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    #: The complete application record in the model's input contract, as scored.
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    input_schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    completeness: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    applicant: Mapped[Applicant] = relationship()
    history: Mapped[Optional["CreditHistorySnapshot"]] = relationship(
        uselist=False, back_populates="application"
    )


class CreditHistorySnapshot(Base):
    __tablename__ = "credit_history_snapshots"

    id: Mapped[uuid.UUID] = _pk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("loan_applications.id"), unique=True, nullable=False
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: "demo_profile:<key>" or "api"
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregates: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)

    application: Mapped[LoanApplication] = relationship(back_populates="history")


class DemoHistoryProfile(Base):
    """Synthetic credit-history aggregate sets the application form can attach.
    Their values are copied into a snapshot on submission, never referenced."""

    __tablename__ = "demo_history_profiles"

    profile_key: Mapped[str] = mapped_column(String(48), primary_key=True)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    aggregates: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("model_id", "version", name="uq_model_versions_model_version"),
        CheckConstraint("role in ('champion','challenger')", name="model_versions_role_check"),
        Index(
            "uq_model_versions_active_role",
            "role",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(16), nullable=False)
    family: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Trusted digest the loader verifies the bundle against.
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    bundle_path: Mapped[str] = mapped_column(Text, nullable=False)
    contract_version: Mapped[str] = mapped_column(String(16), nullable=False)
    offline_metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    description: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    registered_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class RiskRuleSet(Base):
    __tablename__ = "risk_rule_sets"
    __table_args__ = (
        UniqueConstraint("rule_set_key", "version", name="uq_risk_rule_sets_key_version"),
        Index("uq_risk_rule_sets_active", "rule_set_key", unique=True, postgresql_where=text("active")),
    )

    id: Mapped[uuid.UUID] = _pk()
    rule_set_key: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class CreditAssessment(Base):
    __tablename__ = "credit_assessments"
    __table_args__ = (
        UniqueConstraint(
            "application_id", "input_hash", "model_set_hash", "rule_set_id", name="uq_assessment_identity"
        ),
        Index(
            "one_current_assessment",
            "application_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        Index("ix_credit_assessments_band_created", "risk_band", "created_at"),
        CheckConstraint(
            "system_suggestion in ('APPROVE','REFER','DECLINE')", name="assessments_suggestion_check"
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loan_applications.id"), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    contract_version: Mapped[str] = mapped_column(String(16), nullable=False)
    completeness: Mapped[float] = mapped_column(Float, nullable=False)
    segments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    champion_pd: Mapped[float] = mapped_column(Float, nullable=False)
    credit_score: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("risk_rule_sets.id"), nullable=False)
    risk_band: Mapped[str] = mapped_column(String(2), nullable=False)
    review_flags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    system_suggestion: Mapped[str] = mapped_column(String(8), nullable=False)
    priority_key: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_trace: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    superseded_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("credit_assessments.id"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()

    results: Mapped[list["AssessmentModelResult"]] = relationship(
        back_populates="assessment", order_by="AssessmentModelResult.role"
    )
    application: Mapped[LoanApplication] = relationship()


class AssessmentModelResult(Base):
    __tablename__ = "assessment_model_results"
    __table_args__ = (
        UniqueConstraint("assessment_id", "role", name="uq_model_result_role"),
        Index("ix_model_results_version", "model_version_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("credit_assessments.id"), nullable=False)
    model_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_versions.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    pd: Mapped[float] = mapped_column(Float, nullable=False)
    raw_score: Mapped[float] = mapped_column(Float, nullable=False)
    input_completeness: Mapped[float] = mapped_column(Float, nullable=False)
    out_of_range_features: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reason_codes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    assessment: Mapped[CreditAssessment] = relationship(back_populates="results")
    model_version: Mapped[ModelVersion] = relationship()


class OverrideReason(Base):
    __tablename__ = "override_reasons"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        CheckConstraint(
            "recommendation in ('APPROVE','DECLINE','REQUEST_INFORMATION')", name="recommendation_value_check"
        ),
        CheckConstraint(
            "NOT is_override OR (override_reason_code IS NOT NULL AND justification IS NOT NULL "
            "AND length(trim(justification)) > 0)",
            name="override_needs_reason_and_justification",
        ),
        Index("ix_recommendations_application", "application_id", "recorded_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loan_applications.id"), nullable=False)
    assessment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("credit_assessments.id"), nullable=False)
    analyst_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    recommendation: Mapped[str] = mapped_column(String(24), nullable=False)
    system_suggestion: Mapped[str] = mapped_column(String(8), nullable=False)
    is_override: Mapped[bool] = mapped_column(Boolean, nullable=False)
    override_reason_code: Mapped[Optional[str]] = mapped_column(ForeignKey("override_reasons.code"))
    justification: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=clock.now, server_default=func.now(), nullable=False
    )


class ReviewEvent(Base):
    __tablename__ = "review_events"
    __table_args__ = (Index("ix_review_events_application", "application_id", "occurred_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loan_applications.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id"))
    assessment_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("credit_assessments.id"))
    from_status: Mapped[Optional[str]] = mapped_column(String(32))
    to_status: Mapped[Optional[str]] = mapped_column(String(32))
    note: Mapped[Optional[str]] = mapped_column(Text)
    #: Never holds applicant attribute values.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=clock.now, server_default=func.now(), nullable=False
    )

    actor: Mapped[Optional[User]] = relationship()
