"""Request and response models. They define the OpenAPI document the frontend is typed against."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.intake import ApplicationForm

Role = Literal["analyst", "administrator"]
Recommendation = Literal["APPROVE", "DECLINE", "REQUEST_INFORMATION"]


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth and users ------------------------------------------------------------------------


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserOut(Schema):
    id: uuid.UUID
    username: str
    display_name: str
    role: Role
    active: bool


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=256)
    role: Role = "analyst"


# --- applications ------------------------------------------------------------------------------


class HistorySnapshotIn(BaseModel):
    as_of: datetime
    source: str = Field(default="api", max_length=40)
    aggregates: Dict[str, Optional[float]]


class ApplicationSubmit(BaseModel):
    """The form shape: core fields plus a demonstration history profile.
    Integrations may send ``history_snapshot`` and ``attribute_overrides``
    (contract field names) instead."""

    applicant_id: Optional[uuid.UUID] = None
    form: ApplicationForm
    history_profile_key: Optional[str] = Field(default=None, max_length=48)
    history_snapshot: Optional[HistorySnapshotIn] = None
    attribute_overrides: Dict[str, Optional[float]] = Field(default_factory=dict)
    submitted_at: Optional[datetime] = None


class ApplicationDetailsUpdate(BaseModel):
    form: Optional[ApplicationForm] = None
    history_profile_key: Optional[str] = Field(default=None, max_length=48)
    reason: str = Field(min_length=3, max_length=500, description="Why the details are being changed")


class HistoryProfileOut(Schema):
    profile_key: str
    label: str
    description: str


class ApplicantOut(Schema):
    id: uuid.UUID
    external_ref: str
    source: str
    created_at: datetime


class AssessmentSummary(BaseModel):
    id: uuid.UUID
    created_at: datetime
    estimated_pd: float
    credit_score: int
    risk_band: str
    risk_band_label: str
    review_flags: List[str]
    system_suggestion: Literal["APPROVE", "REFER", "DECLINE"]
    second_opinion_pd: Optional[float] = None
    second_opinion_band: Optional[str] = None
    completeness: float
    is_current: bool
    rule_set_version: int
    champion_model: str
    challenger_model: Optional[str] = None


class RecommendationOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    analyst: str
    recommendation: Recommendation
    system_suggestion: str
    is_override: bool
    override_reason_code: Optional[str] = None
    override_reason: Optional[str] = None
    justification: Optional[str] = None
    notes: Optional[str] = None
    recorded_at: datetime


class ApplicationListItem(BaseModel):
    id: uuid.UUID
    reference: str
    applicant_ref: str
    purpose: Optional[str]
    credit_amount: float
    annual_income: float
    submitted_at: datetime
    status: str
    assigned_to: Optional[str] = None
    risk_band: Optional[str] = None
    estimated_pd: Optional[float] = None
    credit_score: Optional[int] = None
    review_flags: List[str] = []
    system_suggestion: Optional[str] = None
    latest_recommendation: Optional[str] = None


class Page(BaseModel):
    items: List[ApplicationListItem]
    total: int
    limit: int
    offset: int


class ApplicationDetail(BaseModel):
    id: uuid.UUID
    reference: str
    status: str
    submitted_at: datetime
    assigned_to: Optional[str]
    assigned_to_id: Optional[uuid.UUID]
    applicant: ApplicantOut
    product: str
    purpose: Optional[str]
    form: Dict[str, Any]
    history_source: Optional[str]
    history_as_of: Optional[datetime]
    history_summary: Dict[str, Any]
    information_provided: float
    missing_information: List[str]
    current_assessment: Optional[AssessmentSummary]
    latest_recommendation: Optional[RecommendationOut]
    synthetic: bool


class SubmitResult(BaseModel):
    application: ApplicationDetail
    scoring: Literal["completed", "failed"]
    scoring_message: Optional[str] = None


class AssessResult(BaseModel):
    assessment: AssessmentSummary
    created: bool
    application_status: str


# --- review ------------------------------------------------------------------------------------


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class RecommendationIn(BaseModel):
    assessment_id: uuid.UUID
    recommendation: Recommendation
    override_reason_code: Optional[str] = Field(default=None, max_length=40)
    justification: Optional[str] = Field(default=None, max_length=2000)
    notes: Optional[str] = Field(default=None, max_length=2000)


class EventOut(BaseModel):
    id: int
    event_type: str
    actor: Optional[str]
    assessment_id: Optional[uuid.UUID]
    from_status: Optional[str]
    to_status: Optional[str]
    note: Optional[str]
    details: Dict[str, Any]
    occurred_at: datetime


class OverrideReasonOut(Schema):
    code: str
    description: str


# --- models and rules --------------------------------------------------------------------------


class ModelOut(BaseModel):
    id: uuid.UUID
    model_id: str
    version: str
    role: str
    display_name: str
    family: str
    active: bool
    manifest_sha256: str
    contract_version: str
    offline_metrics: Dict[str, Any]
    description: Dict[str, Any]
    created_at: datetime


class ModelRegister(BaseModel):
    bundle_path: str = Field(min_length=1, max_length=300)
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    role: Literal["champion", "challenger"]


class RuleSetOut(BaseModel):
    id: uuid.UUID
    rule_set_key: str
    version: int
    active: bool
    document: Dict[str, Any]
    document_sha256: str
    created_at: datetime


class RuleSetCreate(BaseModel):
    document: Dict[str, Any]
