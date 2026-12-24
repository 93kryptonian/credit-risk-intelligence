"""Deterministic risk rules (docs/architecture/risk-rules-and-review.md).

``apply_rules`` is a pure function: no I/O, no clock, no model calls, no
randomness. The caller passes every input. The same rule set and inputs always
give the same outcome.

The rules produce a risk band, review flags, a *suggestion* and a queue
priority. They never approve or decline anything: every application waits for
an analyst. The thresholds in :data:`DEFAULT_RULE_SET` are illustrative
demonstration values, **not validated lending policy**.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

APPROVE = "APPROVE"
REFER = "REFER"
DECLINE = "DECLINE"

FLAG_MODELS_DIFFER = "MODELS_DIFFER"
FLAG_THIN_FILE = "THIN_FILE"
FLAG_LOW_COMPLETENESS = "LOW_COMPLETENESS"
FLAG_NOTES = {
    FLAG_MODELS_DIFFER: "The two models place this application in noticeably different risk bands.",
    FLAG_THIN_FILE: "No credit history is available for this applicant.",
    FLAG_LOW_COMPLETENESS: "Important information about the applicant is missing.",
}
PD_CONTRACT = "calibrated-pd/1"


class RiskBand(BaseModel):
    band: str = Field(min_length=1, max_length=2)
    label: str
    pd_max: float = Field(gt=0, le=1)


class Suggestion(BaseModel):
    approve_pd_max: float = Field(gt=0, lt=1)
    decline_pd_min: float = Field(gt=0, lt=1)


class FlagRules(BaseModel):
    models_differ_bands: int = Field(ge=1, le=4)
    low_completeness_below: float = Field(gt=0, le=1)
    thin_file_history_sources_at_most: int = Field(ge=0, le=6)


class RuleSetDocument(BaseModel):
    """Validated rule-set content, stored as JSONB with its SHA-256."""

    rule_set_key: str
    description: str = ""
    requires: Dict[str, str] = {"pd_contract": PD_CONTRACT}
    risk_bands: List[RiskBand]
    suggestion: Suggestion
    flags: FlagRules

    @field_validator("risk_bands")
    @classmethod
    def _bands(cls, bands: List[RiskBand]) -> List[RiskBand]:
        if len(bands) < 2:
            raise ValueError("at least two risk bands are required")
        cuts = [b.pd_max for b in bands]
        if cuts != sorted(cuts) or len(set(cuts)) != len(cuts):
            raise ValueError("risk band cut points must be strictly increasing")
        if cuts[-1] != 1.0:
            raise ValueError("the last risk band must end at 1.0")
        if len({b.band for b in bands}) != len(bands):
            raise ValueError("risk band codes must be unique")
        return bands

    @model_validator(mode="after")
    def _suggestion_order(self) -> "RuleSetDocument":
        if self.suggestion.approve_pd_max >= self.suggestion.decline_pd_min:
            raise ValueError("approve_pd_max must be below decline_pd_min")
        return self


DEFAULT_RULE_SET: Dict[str, Any] = {
    "rule_set_key": "consumer-cash-loan",
    "description": (
        "Illustrative demonstration thresholds. Not validated lending policy and not a "
        "recommendation for any real portfolio."
    ),
    "requires": {"pd_contract": PD_CONTRACT},
    "risk_bands": [
        {"band": "A", "label": "Very low", "pd_max": 0.03},
        {"band": "B", "label": "Low", "pd_max": 0.06},
        {"band": "C", "label": "Moderate", "pd_max": 0.10},
        {"band": "D", "label": "Elevated", "pd_max": 0.18},
        {"band": "E", "label": "High", "pd_max": 1.0},
    ],
    "suggestion": {"approve_pd_max": 0.06, "decline_pd_min": 0.18},
    "flags": {
        "models_differ_bands": 2,
        "low_completeness_below": 0.75,
        "thin_file_history_sources_at_most": 0,
    },
}


def document_sha256(document: Dict[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class RuleInputs:
    champion_pd: float
    challenger_pd: Optional[float]
    completeness: float
    history_source_count: int
    submitted_at_epoch: float  # for ordering only; the caller supplies it


@dataclass(frozen=True)
class RuleOutcome:
    risk_band: str
    band_label: str
    challenger_band: Optional[str]
    review_flags: List[str]
    system_suggestion: str
    priority_key: str
    trace: Dict[str, Any]


def band_for(document: RuleSetDocument, pd_value: float) -> RiskBand:
    for band in document.risk_bands:
        if pd_value <= band.pd_max:
            return band
    return document.risk_bands[-1]


def apply_rules(document: RuleSetDocument, inputs: RuleInputs) -> RuleOutcome:
    """Band, flags, suggestion and priority for one assessment."""
    bands = [b.band for b in document.risk_bands]
    champion = band_for(document, inputs.champion_pd)
    trace: Dict[str, Any] = {
        "rule_set_key": document.rule_set_key,
        "champion_pd": inputs.champion_pd,
        "band": {"band": champion.band, "pd_max": champion.pd_max},
    }

    challenger_band: Optional[str] = None
    flags: List[str] = []
    flag_trace: List[Dict[str, Any]] = []

    gap: Optional[int] = None
    if inputs.challenger_pd is not None:
        challenger_band = band_for(document, inputs.challenger_pd).band
        gap = abs(bands.index(challenger_band) - bands.index(champion.band))
    raised = gap is not None and gap >= document.flags.models_differ_bands
    flag_trace.append(
        {
            "flag": FLAG_MODELS_DIFFER,
            "band_gap": gap,
            "threshold": document.flags.models_differ_bands,
            "raised": raised,
        }
    )
    if raised:
        flags.append(FLAG_MODELS_DIFFER)

    thin = inputs.history_source_count <= document.flags.thin_file_history_sources_at_most
    flag_trace.append(
        {
            "flag": FLAG_THIN_FILE,
            "history_sources": inputs.history_source_count,
            "threshold": document.flags.thin_file_history_sources_at_most,
            "raised": thin,
        }
    )
    if thin:
        flags.append(FLAG_THIN_FILE)

    low = inputs.completeness < document.flags.low_completeness_below
    flag_trace.append(
        {
            "flag": FLAG_LOW_COMPLETENESS,
            "completeness": round(inputs.completeness, 4),
            "threshold": document.flags.low_completeness_below,
            "raised": low,
        }
    )
    if low:
        flags.append(FLAG_LOW_COMPLETENESS)

    if inputs.champion_pd <= document.suggestion.approve_pd_max:
        suggestion, reason = APPROVE, "champion PD at or below the approve limit"
    elif inputs.champion_pd >= document.suggestion.decline_pd_min:
        suggestion, reason = DECLINE, "champion PD at or above the decline limit"
    else:
        suggestion, reason = REFER, "champion PD between the approve and decline limits"
    if suggestion == APPROVE and flags:
        suggestion, reason = REFER, "a review flag changes approve to refer"
    # A flag never creates a decline, and the challenger never sets the suggestion.
    trace["flags"] = flag_trace
    trace["suggestion"] = {"value": suggestion, "reason": reason}

    # Queue order: flagged first, then higher PD, then older submission.
    # A fixed-width string so it sorts the same way in Python and in SQL.
    flag_part = 0 if flags else 1
    pd_part = 99999999 - int(round(inputs.champion_pd * 1e7))
    when_part = int(inputs.submitted_at_epoch)
    priority_key = f"{flag_part}:{pd_part:08d}:{when_part:012d}"
    trace["priority"] = {"key": priority_key, "order": ["flags_first", "pd_desc", "submitted_at_asc"]}

    return RuleOutcome(
        risk_band=champion.band,
        band_label=champion.label,
        challenger_band=challenger_band,
        review_flags=flags,
        system_suggestion=suggestion,
        priority_key=priority_key,
        trace=trace,
    )


def is_override(suggestion: str, recommendation: str) -> bool:
    """A recommendation that departs from the suggestion in direction.
    Requesting information is never an override; any recommendation against a
    *refer* suggestion is analyst judgement, not an override."""
    return (suggestion, recommendation) in {(APPROVE, "DECLINE"), (DECLINE, "APPROVE")}
