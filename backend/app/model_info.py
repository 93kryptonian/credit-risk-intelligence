"""What the model information area shows, built from a verified bundle's own
metadata plus fixed methodology and limitation text. No metric is invented:
every number is copied from the bundle's metadata, recorded when it was trained."""

from __future__ import annotations

from typing import Any, Dict, List

from creditrisk_ml.bundle import FAMILY_SCORECARD, ModelBundle
from creditrisk_ml.reasons import BARRED_PENDING, BARRED_PROTECTED, eligibility_class

DISPLAY = {
    FAMILY_SCORECARD: "Scorecard",
}
GENERAL_LIMITATIONS = [
    "Trained on a public competition dataset (Home Credit Default Risk). It has not been validated on any "
    "real lending portfolio and is not validated for real lending decisions.",
    "No out-of-time validation, fairness audit or regulatory review has been carried out.",
    "The estimate reflects how loans in that dataset behaved. It says nothing about causes in an applicant's life.",
    "Demonstration applications use a short form. Inputs the form does not collect take neutral default values, "
    "and credit history comes from synthetic demonstration profiles, so scores for them are illustrative.",
    "Factor amounts are in the model's own units (scorecard points or log-odds), not percentages, and they do not "
    "add up to the estimated probability of default.",
]


def _features(bundle: ModelBundle) -> List[str]:
    model = bundle.model
    if bundle.model_family == FAMILY_SCORECARD:
        return list(model.feature_names)  # type: ignore[attr-defined]
    return bundle.contract.model_feature_names


def describe(bundle: ModelBundle) -> Dict[str, Any]:
    meta = bundle.metadata
    scorecard = bundle.model_family == FAMILY_SCORECARD
    used = _features(bundle)
    protected = [f for f in used if eligibility_class(f) == BARRED_PROTECTED]
    pending = [f for f in used if eligibility_class(f) == BARRED_PENDING]
    training = meta.get("training_data", {})
    limitations = list(GENERAL_LIMITATIONS)
    if protected:
        limitations.insert(
            1,
            f"The model uses {len(protected)} input(s) that are barred from reason codes because they are age "
            "or computed from age. They are not offered as reasons, but they still influence the estimate, and "
            "excluding them from reason codes does not remove that influence.",
        )
    flags = (meta.get("metrics", {}) or {}).get("calibration_flags") or []
    for flag in flags:
        limitations.append(f"Calibration check on the holdout: {flag}.")
    return {
        "display_name": "Scorecard (primary assessment)"
        if scorecard
        else "Gradient boosting (second opinion)",
        "purpose": (
            "Produces the estimated probability of default and the credit score that set the risk band."
            if scorecard
            else "Produces an independent estimate. It never sets the risk band or the suggestion; it only raises a "
            "review flag when it places an application in a noticeably different band."
        ),
        "methodology": (
            "Weight-of-evidence binning of 30 selected inputs with logistic regression. Each bin earns whole "
            "points (20 points double the odds of default; 600 points correspond to odds of 20 to 1). The "
            "raw score is converted to a probability with a Platt calibration fitted on out-of-fold training scores."
            if scorecard
            else "400 gradient-boosted decision trees over 218 inputs (XGBoost). The raw probability is converted "
            "to the estimate with a Platt calibration fitted on out-of-fold training scores."
        ),
        "explanation_method": (
            "Points breakdown. Each factor's points are compared with the median factor of the same applicant, "
            "so the contributions plus a baseline equal the score exactly. Higher points mean lower risk."
            if scorecard
            else "Exact tree SHAP computed by XGBoost, in log-odds of the model's raw output. Contributions plus a "
            "baseline reconstruct that raw output; the calibration is applied afterwards."
        ),
        "training_data": {
            "dataset": training.get("dataset"),
            "applicants": training.get("n_applicants"),
            "training_rows": training.get("n_train"),
            "holdout_rows": training.get("n_holdout"),
            "default_rate_holdout": training.get("positive_rate_holdout"),
        },
        "input_count": len(used),
        "sensitive_features": {
            "barred_protected": protected,
            "barred_pending": pending,
            "note": (
                "Barred features are excluded from reason codes only. Their contribution stays visible in the "
                "complete explanation, marked as not used as a reason. They are not removed from the model."
            ),
        },
        "limitations": limitations,
        "library_versions": (meta.get("environment") or {}).get("libraries", {}),
        "trained_at": meta.get("created_at"),
    }


def offline_metrics(bundle: ModelBundle) -> Dict[str, Any]:
    """Offline holdout evaluation, copied from the bundle metadata."""
    m = bundle.metadata.get("metrics", {}) or {}
    return {
        "label": "Measured offline on a held-out sample of the historical dataset. Not live performance.",
        "evaluation_set": m.get("evaluation_set"),
        "discrimination": m.get("discrimination_raw_model"),
        "calibrated_probability_quality": m.get("calibrated_probability_quality"),
        "calibration_flags": m.get("calibration_flags"),
        "ranking_at_review_capacity": m.get("ranking_at_review_capacity"),
    }
