"""Application intake: the simple form (decision D4) and its mapping onto the
model's input contract.

The analyst fills in what an analyst would know (about two dozen fields). This
module expands that into the model's 104 application inputs. It does **not**
derive any model feature or score anything: ratios, ages in years and the
like are derived by ``creditrisk_ml`` from these raw inputs, with the same code
used in training.

Inputs the form does not collect take the neutral demonstration defaults in
:data:`DEFAULTS` (for example "no address mismatches", "mobile phone
provided"). They are recorded with the application, so a stored record is
exactly what was scored. They influence the models, which is why the model
information area says that demonstration records are simplified.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Literal, Mapping, Optional

from pydantic import BaseModel, Field, model_validator

from app.demo_profiles import HISTORY_FIELDS

PURPOSES = (
    "Home improvement",
    "Vehicle",
    "Education",
    "Medical expenses",
    "Debt consolidation",
    "Small business",
    "Household goods",
    "Other",
)

DAYS_PER_YEAR = 365.25
NOT_EMPLOYED_SENTINEL = 365243  # the dataset's marker for "not in employment"; fixed by creditrisk_ml

#: Neutral defaults for contract inputs the form does not collect. Nullable
#: inputs not listed here (housing characteristics, social-circle counts,
#: bureau enquiries, car age) are left empty.
DEFAULTS: Dict[str, Any] = {
    "REGION_POPULATION_RELATIVE": 0.0188,
    "FLAG_MOBIL": 1,
    "FLAG_CONT_MOBILE": 1,
    "FLAG_WORK_PHONE": 0,
    "FLAG_PHONE": 0,
    "FLAG_EMAIL": 0,
    "HOUR_APPR_PROCESS_START": 12,
    "REG_REGION_NOT_LIVE_REGION": 0,
    "REG_REGION_NOT_WORK_REGION": 0,
    "LIVE_REGION_NOT_WORK_REGION": 0,
    "REG_CITY_NOT_LIVE_CITY": 0,
    "REG_CITY_NOT_WORK_CITY": 0,
    "LIVE_CITY_NOT_WORK_CITY": 0,
    **{f"FLAG_DOCUMENT_{n}": (1 if n == 3 else 0) for n in range(2, 22)},
}

#: Contract application inputs that are nullable and left empty unless given.
OPTIONAL_INPUTS = (
    "AMT_ANNUITY", "AMT_GOODS_PRICE", "OWN_CAR_AGE", "CNT_FAM_MEMBERS", "EXT_SOURCE_1", "EXT_SOURCE_2",
    "EXT_SOURCE_3", "DAYS_LAST_PHONE_CHANGE",
)  # fmt: skip


class ApplicationForm(BaseModel):
    """What the analyst enters. Plain units (years, amounts), no model features."""

    purpose: Literal[PURPOSES] = "Other"  # type: ignore[valid-type]
    credit_amount: float = Field(gt=0, le=10_000_000, description="Loan amount requested")
    annuity: float = Field(gt=0, le=1_000_000, description="Instalment per period")
    goods_price: Optional[float] = Field(default=None, gt=0, le=10_000_000)
    annual_income: float = Field(gt=0, le=500_000_000)
    age_years: int = Field(ge=18, le=80)
    employment: Literal["employed", "not_employed"] = "employed"
    years_employed: Optional[float] = Field(default=None, ge=0, le=60)
    children: int = Field(default=0, ge=0, le=12)
    household_size: int = Field(default=1, ge=1, le=15)
    region_rating: Literal[1, 2, 3] = 2
    years_at_address: float = Field(default=5, ge=0, le=60)
    years_since_id_issued: float = Field(default=5, ge=0, le=30)
    years_since_phone_change: Optional[float] = Field(default=None, ge=0, le=20)
    own_car_age: Optional[float] = Field(default=None, ge=0, le=60)
    external_score_1: Optional[float] = Field(default=None, ge=0, le=1)
    external_score_2: Optional[float] = Field(default=None, ge=0, le=1)
    external_score_3: Optional[float] = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _consistency(self) -> "ApplicationForm":
        if self.employment == "employed" and self.years_employed is None:
            raise ValueError("years_employed: enter how long the applicant has been employed")
        if self.household_size < self.children + 1:
            raise ValueError("household_size: must be at least the number of children plus one adult")
        if (
            self.employment == "employed"
            and self.years_employed is not None
            and self.age_years - self.years_employed < 14
        ):
            raise ValueError("years_employed: cannot be longer than the applicant's working life")
        return self


def _days(years: Optional[float]) -> Optional[int]:
    return None if years is None else -int(round(years * DAYS_PER_YEAR))


def form_to_contract_record(form: ApplicationForm) -> Dict[str, Any]:
    """Expand the form into the model's application inputs (raw units)."""
    employed = form.employment == "employed"
    record: Dict[str, Any] = {name: None for name in OPTIONAL_INPUTS}
    record.update(DEFAULTS)
    record.update(
        {
            "CNT_CHILDREN": form.children,
            "AMT_INCOME_TOTAL": form.annual_income,
            "AMT_CREDIT": form.credit_amount,
            "AMT_ANNUITY": form.annuity,
            "AMT_GOODS_PRICE": form.goods_price,
            "DAYS_BIRTH": _days(form.age_years),
            "DAYS_EMPLOYED": _days(max(form.years_employed or 0.0, 0.1))
            if employed
            else NOT_EMPLOYED_SENTINEL,
            "DAYS_REGISTRATION": _days(form.years_at_address),
            "DAYS_ID_PUBLISH": _days(form.years_since_id_issued),
            "DAYS_LAST_PHONE_CHANGE": _days(form.years_since_phone_change),
            "OWN_CAR_AGE": form.own_car_age,
            "FLAG_EMP_PHONE": 1 if employed else 0,
            "CNT_FAM_MEMBERS": form.household_size,
            "REGION_RATING_CLIENT": form.region_rating,
            "REGION_RATING_CLIENT_W_CITY": form.region_rating,
            "EXT_SOURCE_1": form.external_score_1,
            "EXT_SOURCE_2": form.external_score_2,
            "EXT_SOURCE_3": form.external_score_3,
        }
    )
    return record


def record_for_scoring(application: Mapping[str, Any], history: Mapping[str, Any]) -> Dict[str, Any]:
    """Application inputs plus the history snapshot, as one contract record."""
    record = dict(application)
    for name in HISTORY_FIELDS:
        record[name] = history.get(name)
    return record


def input_hash(record: Mapping[str, Any], contract_version: str) -> str:
    """SHA-256 of the validated inputs and the contract version."""
    canonical = json.dumps(
        {"contract": contract_version, "record": record}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


HISTORY_SOURCE_PREFIXES = ("BURO_COUNT", "PREV_COUNT", "INS_COUNT", "CC_MONTHS_COUNT", "POS_MONTHS_COUNT")


def information_provided(record: Mapping[str, Any]) -> float:
    """Share of the optional information supplied, from 0 to 1.

    Six items: goods price, the three external scores, how long ago the phone
    number changed, and whether any credit history is attached. It is the
    number analysts see as "information provided". It is separate from the
    models' own input completeness (the share of all 186 inputs that are not
    empty), which is stored with each model result.
    """
    items = [
        record.get("AMT_GOODS_PRICE") is not None,
        record.get("EXT_SOURCE_1") is not None,
        record.get("EXT_SOURCE_2") is not None,
        record.get("EXT_SOURCE_3") is not None,
        record.get("DAYS_LAST_PHONE_CHANGE") is not None,
        any(record.get(name) is not None for name in HISTORY_SOURCE_PREFIXES),
    ]
    return sum(items) / len(items)


def missing_information(record: Mapping[str, Any]) -> List[str]:
    """Plain-language list of what is missing, for the analyst."""
    out: List[str] = []
    if record.get("AMT_GOODS_PRICE") is None:
        out.append("Price of goods financed")
    for n in (1, 2, 3):
        if record.get(f"EXT_SOURCE_{n}") is None:
            out.append(f"External credit score {n}")
    if record.get("DAYS_LAST_PHONE_CHANGE") is None:
        out.append("Time since phone number changed")
    if not any(record.get(name) is not None for name in HISTORY_SOURCE_PREFIXES):
        out.append("Credit history")
    return out


def _band(value: float, edges: List[float], labels: List[str]) -> str:
    for edge, label in zip(edges, labels):
        if value < edge:
            return label
    return labels[-1]


def segments_for(record: Mapping[str, Any], purpose: Optional[str], history_sources: int) -> Dict[str, str]:
    """Descriptive groups for portfolio analytics (not used for scoring)."""
    income = float(record.get("AMT_INCOME_TOTAL") or 0)
    credit = float(record.get("AMT_CREDIT") or 0)
    days_birth = record.get("DAYS_BIRTH")
    age = None if days_birth is None else -float(days_birth) / DAYS_PER_YEAR
    return {
        "income_band": _band(
            income, [90_000, 150_000, 250_000], ["Under 90k", "90k-150k", "150k-250k", "250k and over"]
        ),
        "loan_size": _band(
            credit, [250_000, 500_000, 1_000_000], ["Under 250k", "250k-500k", "500k-1M", "1M and over"]
        ),
        "age_band": "Unknown"
        if age is None
        else _band(age, [30, 40, 50, 60], ["Under 30", "30-39", "40-49", "50-59", "60 and over"]),
        "history": "No history"
        if history_sources == 0
        else "Limited"
        if history_sources <= 2
        else "Established",
        "purpose": purpose or "Other",
        "employment": "Not employed" if record.get("DAYS_EMPLOYED") == NOT_EMPLOYED_SENTINEL else "Employed",
    }
