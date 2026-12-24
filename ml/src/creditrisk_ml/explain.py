"""Per-record explanations for both model families, in one structure.

Scorecard (``method = "scorecard_points"``)
    Explains the integer scorecard score. Each factor's amount is its points
    minus the median of this applicant's factor points: the existing
    ``points_vs_median`` method of the scorecard reason codes, kept by owner
    decision. Higher points mean lower risk, so a negative amount raises the
    estimated risk. ``baseline + sum(amounts) == score`` exactly, where
    ``baseline = base score + n_factors * median``.

XGBoost (``method = "tree_shap"``)
    Explains the booster's raw margin, the log-odds of the **uncalibrated**
    probability, with XGBoost's native exact tree SHAP (``pred_contribs``).
    A positive amount raises the estimated risk. ``baseline + sum(amounts)``
    reconstructs the margin up to float32 rounding, reported as
    ``reconstruction_error``.

Calibration is not part of either explanation. The calibrator is a separate
monotone transform, so contributions do not add up to the calibrated PD.

Every model feature is included. A feature barred from reason codes keeps its
contribution here with ``reason_eligible = False``; its influence is never
hidden. Explanations describe the model, not causes in the applicant's life.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from creditrisk_ml.bundle import FAMILY_SCORECARD, FAMILY_XGBOOST, ModelBundle
from creditrisk_ml.exceptions import ScoringError
from creditrisk_ml.labels import feature_label, value_kind
from creditrisk_ml.reasons import ELIGIBILITY_VERSION, eligibility_class, is_reason_eligible

METHOD_VERSION = "1.0.0"
RAISES = "raises_risk"
LOWERS = "lowers_risk"
NEUTRAL = "neutral"

#: Reconstruction tolerance for tree SHAP in log-odds. XGBoost accumulates
#: contributions in float32, so exact equality is not expected.
TREE_SHAP_TOLERANCE = 1e-3


@dataclass(frozen=True)
class Contribution:
    feature: str
    label: str
    value: Optional[float]  # the model-matrix value (after shared feature derivation)
    value_kind: str
    amount: float  # in the explanation's unit
    direction: str  # raises_risk | lowers_risk | neutral
    eligibility: str  # eligible | barred_protected | barred_pending
    reason_eligible: bool
    detail: Dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Explanation:
    model_id: str
    model_version: str
    model_family: str
    feature_contract_version: str
    bundle_manifest_sha256: str
    method: str
    method_version: str
    eligibility_version: str
    output_space: str
    unit: str
    baseline: float
    explained_output: float
    contributions: Tuple[Contribution, ...]  # model feature order
    reconstruction_error: float
    explained_at: str

    def sorted_by_effect(self) -> List[Contribution]:
        """Contributions ordered by absolute size, largest first; ties by name."""
        return sorted(self.contributions, key=lambda c: (-abs(c.amount), c.feature))

    def to_dict(self) -> Dict[str, object]:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "model_family": self.model_family,
            "feature_contract_version": self.feature_contract_version,
            "bundle_manifest_sha256": self.bundle_manifest_sha256,
            "method": self.method,
            "method_version": self.method_version,
            "eligibility_version": self.eligibility_version,
            "output_space": self.output_space,
            "unit": self.unit,
            "baseline": self.baseline,
            "explained_output": self.explained_output,
            "reconstruction_error": self.reconstruction_error,
            "explained_at": self.explained_at,
            "contributions": [
                {
                    "feature": c.feature,
                    "label": c.label,
                    "value": c.value,
                    "value_kind": c.value_kind,
                    "amount": c.amount,
                    "direction": c.direction,
                    "eligibility": c.eligibility,
                    "reason_eligible": c.reason_eligible,
                    **({"detail": c.detail} if c.detail else {}),
                }
                for c in self.contributions
            ],
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _value(v: float) -> Optional[float]:
    v = float(v)
    return None if np.isnan(v) else v


def _direction(amount: float, raises_when_positive: bool) -> str:
    if amount == 0:
        return NEUTRAL
    positive = amount > 0
    return RAISES if positive == raises_when_positive else LOWERS


def _contribution(feature: str, value: float, amount: float, direction: str, detail=None) -> Contribution:
    return Contribution(
        feature=feature,
        label=feature_label(feature),
        value=_value(value),
        value_kind=value_kind(feature),
        amount=float(amount),
        direction=direction,
        eligibility=eligibility_class(feature),
        reason_eligible=is_reason_eligible(feature),
        detail=dict(detail or {}),
    )


def _explain_scorecard(bundle: ModelBundle, matrix: pd.DataFrame, now: str) -> List[Explanation]:
    model = bundle.model
    names = model.feature_names  # type: ignore[attr-defined]
    points, bins = model.feature_points(matrix)  # type: ignore[attr-defined]
    totals = model.points(matrix)  # type: ignore[attr-defined]
    base = float(model.base_score)  # type: ignore[attr-defined]
    labels = {f["name"]: list(f["labels"]) for f in model.features}  # type: ignore[attr-defined]
    out: List[Explanation] = []
    for i in range(len(matrix)):
        row_points = points[i]
        median = float(np.median(row_points))
        amounts = row_points - median
        baseline = base + median * len(names)
        contributions = []
        for j, name in enumerate(names):
            b = int(bins[i, j])
            detail = {
                "points": int(row_points[j]),
                "band": "missing" if b < 0 else str(labels[name][b]),
            }
            contributions.append(
                _contribution(name, matrix.iloc[i][name], amounts[j], _direction(amounts[j], False), detail)
            )
        explained = float(totals[i])
        out.append(
            _build(
                bundle,
                "scorecard_points",
                "integer scorecard score",
                "points",
                baseline,
                explained,
                contributions,
                abs(baseline + float(amounts.sum()) - explained),
                now,
            )
        )
    return out


def _explain_xgboost(bundle: ModelBundle, matrix: pd.DataFrame, now: str) -> List[Explanation]:
    import xgboost as xgb

    booster = bundle.model._booster  # type: ignore[attr-defined]
    names = list(bundle.model.feature_names)  # type: ignore[attr-defined]
    dmatrix = xgb.DMatrix(matrix[names], feature_names=names, missing=np.nan)
    contribs = booster.predict(dmatrix, pred_contribs=True)
    margins = booster.predict(dmatrix, output_margin=True)
    out: List[Explanation] = []
    for i in range(len(matrix)):
        amounts = contribs[i, :-1].astype(np.float64)
        baseline = float(contribs[i, -1])
        explained = float(margins[i])
        contributions = [
            _contribution(name, matrix.iloc[i][name], amounts[j], _direction(amounts[j], True))
            for j, name in enumerate(names)
        ]
        error = abs(baseline + float(amounts.sum()) - explained)
        if error > TREE_SHAP_TOLERANCE:
            raise ScoringError(f"tree SHAP does not reconstruct the model output (error {error:.2e})")
        out.append(
            _build(
                bundle,
                "tree_shap",
                "log-odds of the uncalibrated probability",
                "log-odds",
                baseline,
                explained,
                contributions,
                error,
                now,
            )
        )
    return out


def _build(bundle, method, space, unit, baseline, explained, contributions, error, now) -> Explanation:
    return Explanation(
        model_id=bundle.model_id,
        model_version=bundle.model_version,
        model_family=bundle.model_family,
        feature_contract_version=bundle.contract.version,
        bundle_manifest_sha256=bundle.manifest_sha256,
        method=method,
        method_version=METHOD_VERSION,
        eligibility_version=ELIGIBILITY_VERSION,
        output_space=space,
        unit=unit,
        baseline=float(baseline),
        explained_output=float(explained),
        contributions=tuple(contributions),
        reconstruction_error=float(error),
        explained_at=now,
    )


def explain_matrix(bundle: ModelBundle, matrix: pd.DataFrame, now: Optional[str] = None) -> List[Explanation]:
    """Explain rows of a model matrix (contract order, as built by
    ``FeatureContract.build_model_matrix``). One explanation per row."""
    now = now or _utc_now()
    if bundle.model_family == FAMILY_SCORECARD:
        return _explain_scorecard(bundle, matrix, now)
    if bundle.model_family == FAMILY_XGBOOST:
        return _explain_xgboost(bundle, matrix, now)
    raise ScoringError(f"no explanation method for model family {bundle.model_family!r}")


def explain(bundle: ModelBundle, inputs: pd.DataFrame, now: Optional[str] = None) -> List[Explanation]:
    """Validate raw input against the bundle's contract, derive features with
    the shared training code, and explain every row."""
    validated = bundle.contract.validate(inputs)
    matrix = bundle.contract.build_model_matrix(validated.frame)
    return explain_matrix(bundle, matrix, now)
