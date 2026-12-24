"""Calibration of model scores into probabilities of default (PD).

Protocol: ``docs/ml/reproducibility/step1b-calibration-protocol.md``.

* Stage A -- choose Platt vs isotonic per model with nested cross-fitting on the
  training rows only (:func:`nested_cross_fit`, :func:`choose_method`).
* Stage B -- fit both calibrators on the training rows' averaged out-of-fold
  scores (:func:`fit_final_calibrators`).
* Stage C -- evaluate once on the frozen holdout. Holdout labels are requested,
  through a callable, only after every calibrator has been fitted.

Calibrators take a *risk input* where larger means riskier: ``logit(p)`` for
XGBoost, ``-points`` for the scorecard's integer score.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

from creditrisk_ml.config import RANDOM_STATE

LOGGER = logging.getLogger("credit_risk")

METHODS = ("platt", "isotonic")
#: Probabilities are kept inside [PD_FLOOR, 1 - PD_FLOOR] so log loss is finite.
PD_FLOOR = 1e-4
#: Seed of the outer partition of the training rows (not a ``cv_splitter`` repeat).
OUTER_SEED = RANDOM_STATE + 1000
#: Prespecified warning thresholds (flags, not gates).
MEAN_PD_FLAG = 0.05
ECE_FLAG = 0.01
#: Isotonic must win this many of the outer folds (on log loss) to be chosen.
ISOTONIC_MIN_FOLD_WINS = 4


def clip_pd(p) -> np.ndarray:
    return np.clip(np.asarray(p, dtype=np.float64), PD_FLOOR, 1.0 - PD_FLOOR)


def logit(p) -> np.ndarray:
    p = clip_pd(p)
    return np.log(p / (1.0 - p))


# --------------------------------------------------------------------------- #
# Calibrators
# --------------------------------------------------------------------------- #


class Calibrator:
    """Monotone map from a risk input to a PD. ``method`` is ``"platt"``
    (logistic regression on the standardised input) or ``"isotonic"``."""

    def __init__(self, method: str) -> None:
        if method not in METHODS:
            raise ValueError(f"unknown calibration method {method!r}")
        self.method = method

    def fit(self, risk, y) -> "Calibrator":
        risk = np.asarray(risk, dtype=np.float64)
        y = np.asarray(y, dtype=np.int64)
        if self.method == "platt":
            self.mean_ = float(risk.mean())
            self.std_ = float(risk.std()) or 1.0
            lr = LogisticRegression(C=np.inf, solver="lbfgs", max_iter=1000)
            lr.fit(((risk - self.mean_) / self.std_).reshape(-1, 1), y)
            self.coef_ = float(lr.coef_[0, 0])
            self.intercept_ = float(lr.intercept_[0])
        else:
            self.iso_ = IsotonicRegression(
                y_min=PD_FLOOR, y_max=1.0 - PD_FLOOR, increasing=True, out_of_bounds="clip"
            ).fit(risk, y)
        return self

    def predict(self, risk) -> np.ndarray:
        risk = np.asarray(risk, dtype=np.float64)
        if self.method == "platt":
            z = self.coef_ * (risk - self.mean_) / self.std_ + self.intercept_
            return clip_pd(1.0 / (1.0 + np.exp(-z)))
        return clip_pd(self.iso_.predict(risk))


def fit_calibrator(method: str, risk, y) -> Calibrator:
    return Calibrator(method).fit(risk, y)


@dataclass
class ModelSpec:
    """How to turn a fitted model into the quantities calibration needs."""

    name: str
    #: fn(fitted, X) -> raw score (probability for XGBoost, integer points for the scorecard)
    scorer: Callable
    #: raw score -> risk input (larger = riskier)
    to_risk: Callable
    #: fn(fitted, X) -> the model's own uncalibrated PD (predict_proba)
    raw_pd: Callable


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #


def brier_score(y, p) -> float:
    y = np.asarray(y, dtype=np.float64)
    return float(np.mean((np.asarray(p, dtype=np.float64) - y) ** 2))


def log_loss_score(y, p) -> float:
    y = np.asarray(y, dtype=np.float64)
    p = clip_pd(p)
    return float(-np.mean(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))


def _equal_count_bins(p, n_bins: int) -> np.ndarray:
    """Bin id (0 = lowest PD) with equal counts, ties broken by position."""
    order = np.argsort(np.asarray(p), kind="stable")
    bins = np.empty(len(order), dtype=np.int64)
    for k, part in enumerate(np.array_split(order, n_bins)):
        bins[part] = k
    return bins


def expected_calibration_error(y, p, n_bins: int = 10) -> float:
    y = np.asarray(y, dtype=np.float64)
    p = np.asarray(p, dtype=np.float64)
    bins = _equal_count_bins(p, n_bins)
    total = 0.0
    for k in range(n_bins):
        mask = bins == k
        if mask.any():
            total += mask.sum() * abs(p[mask].mean() - y[mask].mean())
    return float(total / len(y))


def _fit_logistic_1d(x, y, iterations: int = 30) -> Tuple[float, float]:
    """Intercept and slope of an unpenalised logistic regression of y on x
    (Newton's method; fast enough to run inside a bootstrap)."""
    ybar = min(max(float(np.mean(y)), 1e-9), 1 - 1e-9)
    a, b = float(np.log(ybar / (1 - ybar))), 0.0
    for _ in range(iterations):
        p = 1.0 / (1.0 + np.exp(-np.clip(a + b * x, -50.0, 50.0)))
        w = p * (1.0 - p)
        g = np.array([np.sum(y - p), np.sum((y - p) * x)])
        h = np.array([[w.sum(), (w * x).sum()], [(w * x).sum(), (w * x * x).sum()]])
        step = np.linalg.solve(h + 1e-9 * np.eye(2), g)
        a, b = a + step[0], b + step[1]
        if np.max(np.abs(step)) < 1e-8:
            break
    return a, b


def calibration_intercept_slope(y, p) -> Tuple[float, float]:
    """Logistic recalibration of the observed outcome on logit(PD).
    Perfect calibration is intercept 0 and slope 1; slope < 1 means the PDs are
    too extreme, slope > 1 too compressed."""
    return _fit_logistic_1d(logit(p), np.asarray(y, dtype=np.float64))


def metric_vector(y, p, ece_bins: int = 10) -> Dict[str, float]:
    """All holdout metrics for one set of PDs."""
    y = np.asarray(y)
    p = np.asarray(p, dtype=np.float64)
    observed, predicted = float(y.mean()), float(p.mean())
    intercept, slope = calibration_intercept_slope(y, p)
    return {
        "brier": brier_score(y, p),
        "log_loss": log_loss_score(y, p),
        "ece": expected_calibration_error(y, p, ece_bins),
        "cal_intercept": intercept,
        "cal_slope": slope,
        "mean_pd": predicted,
        "observed_rate": observed,
        # positive = the model underpredicts, negative = it overpredicts
        "obs_minus_pred": observed - predicted,
        "rel_diff": (observed - predicted) / observed if observed else float("nan"),
        "auc": float(roc_auc_score(y, p)),
    }


def holdout_metrics(
    y,
    preds: Dict[str, np.ndarray],
    baseline: str = "raw",
    auc_only: Optional[Dict[str, np.ndarray]] = None,
    n_boot: int = 400,
    seed: int = RANDOM_STATE,
) -> pd.DataFrame:
    """Metrics per variant with paired bootstrap intervals.

    Every variant is scored on the same resampled rows in each replicate, and
    each variant's difference from ``baseline`` gets its own interval. Intervals
    are conditional on the fitted models: they do not capture training-data or
    model-fitting variability. ``auc_only`` holds extra scores (for example the
    scorecard's integer score) for which only AUC is meaningful.
    """
    y = np.asarray(y)
    n = len(y)
    auc_only = auc_only or {}
    variants = list(preds) + list(auc_only)
    point = {v: metric_vector(y, preds[v]) for v in preds}
    point.update({v: {"auc": float(roc_auc_score(y, auc_only[v]))} for v in auc_only})

    rng = np.random.default_rng(seed)
    boot = {v: {m: np.empty(n_boot) for m in point[v]} for v in variants}
    for b in range(n_boot):
        idx = rng.integers(0, n, n)
        yb = y[idx]
        if yb.min() == yb.max():
            for v in variants:
                for m in boot[v]:
                    boot[v][m][b] = np.nan
            continue
        for v in preds:
            for m, value in metric_vector(yb, np.asarray(preds[v])[idx]).items():
                boot[v][m][b] = value
        for v in auc_only:
            boot[v]["auc"][b] = roc_auc_score(yb, np.asarray(auc_only[v])[idx])

    def interval(values):
        return (
            float(np.nanquantile(values, 0.025)),
            float(np.nanquantile(values, 0.975)),
        )

    rows: List[Dict[str, object]] = []
    for v in variants:
        for m, estimate in point[v].items():
            low, high = interval(boot[v][m])
            rows.append(
                {"variant": v, "metric": m, "estimate": estimate, "ci_low": low, "ci_high": high}
            )
    if baseline in point:
        for v in variants:
            if v == baseline:
                continue
            for m in point[v]:
                if m not in point[baseline]:
                    continue
                low, high = interval(boot[v][m] - boot[baseline][m])
                rows.append(
                    {
                        "variant": f"{v} - {baseline}",
                        "metric": m,
                        "estimate": point[v][m] - point[baseline][m],
                        "ci_low": low,
                        "ci_high": high,
                    }
                )
    return pd.DataFrame(rows)


def _gap_interval(y, p, bin_id, n_bins, n_boot, seed):
    """Bootstrap interval of (observed - predicted) per bin, bins held fixed."""
    rng = np.random.default_rng(seed)
    n = len(y)
    gaps = np.full((n_boot, n_bins), np.nan)
    for b in range(n_boot):
        idx = rng.integers(0, n, n)
        count = np.bincount(bin_id[idx], minlength=n_bins).astype(np.float64)
        sy = np.bincount(bin_id[idx], weights=y[idx], minlength=n_bins)
        sp = np.bincount(bin_id[idx], weights=p[idx], minlength=n_bins)
        with np.errstate(invalid="ignore", divide="ignore"):
            gaps[b] = (sy - sp) / count
    return np.nanquantile(gaps, 0.025, axis=0), np.nanquantile(gaps, 0.975, axis=0)


def reliability_table(
    y, p, n_bins: int = 10, n_boot: int = 400, seed: int = RANDOM_STATE
) -> pd.DataFrame:
    """Equal-count PD bins: observed rate vs mean predicted PD, with a bootstrap
    interval for the gap. ``flag`` is True when that interval excludes 0."""
    y = np.asarray(y, dtype=np.float64)
    p = np.asarray(p, dtype=np.float64)
    bin_id = _equal_count_bins(p, n_bins)
    low, high = _gap_interval(y, p, bin_id, n_bins, n_boot, seed)
    rows = []
    for k in range(n_bins):
        mask = bin_id == k
        gap = float(y[mask].mean() - p[mask].mean())
        rows.append(
            {
                "bin": k + 1,
                "n": int(mask.sum()),
                "mean_pred": float(p[mask].mean()),
                "observed": float(y[mask].mean()),
                "gap_obs_minus_pred": gap,
                "gap_ci_low": float(low[k]),
                "gap_ci_high": float(high[k]),
                "flag": bool(low[k] > 0 or high[k] < 0),
            }
        )
    return pd.DataFrame(rows)


def segment_calibration(
    y,
    p,
    segments: Dict[str, pd.Series],
    index: pd.Index,
    min_size: int = 200,
    n_boot: int = 200,
    seed: int = RANDOM_STATE,
) -> pd.DataFrame:
    """Mean predicted PD vs observed rate within each population segment."""
    y = np.asarray(y, dtype=np.float64)
    p = np.asarray(p, dtype=np.float64)
    rows = []
    for name, labels in segments.items():
        labels = labels.reindex(index)
        for group in pd.unique(labels.dropna()):
            mask = (labels == group).to_numpy()
            if mask.sum() < min_size:
                continue
            ys, ps = y[mask], p[mask]
            low, high = _gap_interval(ys, ps, np.zeros(len(ys), dtype=np.int64), 1, n_boot, seed)
            rows.append(
                {
                    "segment": name,
                    "group": str(group),
                    "n": int(mask.sum()),
                    "mean_pred": float(ps.mean()),
                    "observed": float(ys.mean()),
                    "gap_obs_minus_pred": float(ys.mean() - ps.mean()),
                    "gap_ci_low": float(low[0]),
                    "gap_ci_high": float(high[0]),
                    "flag": bool(low[0] > 0 or high[0] < 0),
                }
            )
    columns = ["segment", "group", "n", "mean_pred", "observed", "gap_obs_minus_pred",
               "gap_ci_low", "gap_ci_high", "flag"]
    # No segment may reach ``min_size`` on a small sample; return an empty table, not an error.
    return pd.DataFrame(rows, columns=columns).sort_values(["segment", "group"], ignore_index=True)


# --------------------------------------------------------------------------- #
# Stage A: nested cross-fitting
# --------------------------------------------------------------------------- #


@dataclass
class NestedResult:
    preds: Dict[str, np.ndarray]  # method -> outer-held-out PD for every training row
    fold_id: np.ndarray  # outer fold of every training row
    raw_scores: np.ndarray = field(default=None, repr=False)


def nested_cross_fit(
    spec: ModelSpec,
    estimator,
    X: pd.DataFrame,
    y: pd.Series,
    n_outer: int = 5,
    n_inner: int = 5,
    seed: int = OUTER_SEED,
) -> NestedResult:
    """Predictions for every training row from a base model and calibrators that
    never saw that row's label.

    For each outer fold O_m: inner cross-validation inside T_m = T minus O_m gives
    inner out-of-fold scores for T_m (models that never saw those rows); both
    calibrators are fitted on them; the base model is refitted on all of T_m,
    scores O_m, and the calibrators are applied to those scores.
    """
    y_arr = np.asarray(y)
    preds = {m: np.full(len(y_arr), np.nan) for m in METHODS}
    fold_id = np.full(len(y_arr), -1, dtype=np.int64)
    outer = StratifiedKFold(n_splits=n_outer, shuffle=True, random_state=seed)
    for m, (outer_train, outer_test) in enumerate(outer.split(X, y_arr)):
        started = time.time()
        X_m, y_m = X.iloc[outer_train], y_arr[outer_train]
        inner = StratifiedKFold(n_splits=n_inner, shuffle=True, random_state=seed + 1 + m)
        inner_scores = np.full(len(outer_train), np.nan)
        for inner_train, inner_valid in inner.split(X_m, y_m):
            model = clone(estimator)
            model.fit(X_m.iloc[inner_train], y_m[inner_train])
            inner_scores[inner_valid] = spec.scorer(model, X_m.iloc[inner_valid])
        full = clone(estimator)
        full.fit(X_m, y_m)
        outer_risk = spec.to_risk(spec.scorer(full, X.iloc[outer_test]))
        inner_risk = spec.to_risk(inner_scores)
        for method in METHODS:
            calibrator = fit_calibrator(method, inner_risk, y_m)
            preds[method][outer_test] = calibrator.predict(outer_risk)
        fold_id[outer_test] = m
        LOGGER.info(
            "  nested %s: outer fold %d/%d done in %.0fs", spec.name, m + 1, n_outer, time.time() - started
        )
    return NestedResult(preds=preds, fold_id=fold_id)


def choose_method(y, nested: NestedResult) -> Tuple[str, pd.DataFrame]:
    """Apply the prespecified rule: isotonic only if it has lower log loss than
    Platt in at least ``ISOTONIC_MIN_FOLD_WINS`` outer folds *and* lower pooled
    ECE; otherwise Platt. Returns the choice and the per-fold / pooled table."""
    y = np.asarray(y)
    rows = []
    for fold in sorted(set(nested.fold_id.tolist())):
        mask = nested.fold_id == fold
        for method in METHODS:
            rows.append(
                {
                    "scope": f"outer fold {fold + 1}",
                    "method": method,
                    "n": int(mask.sum()),
                    "log_loss": log_loss_score(y[mask], nested.preds[method][mask]),
                    "brier": brier_score(y[mask], nested.preds[method][mask]),
                    "ece": expected_calibration_error(y[mask], nested.preds[method][mask]),
                }
            )
    for method in METHODS:
        rows.append(
            {
                "scope": "pooled",
                "method": method,
                "n": len(y),
                "log_loss": log_loss_score(y, nested.preds[method]),
                "brier": brier_score(y, nested.preds[method]),
                "ece": expected_calibration_error(y, nested.preds[method]),
            }
        )
    table = pd.DataFrame(rows)
    folds = table[table["scope"] != "pooled"]
    iso = folds[folds["method"] == "isotonic"].set_index("scope")["log_loss"]
    platt = folds[folds["method"] == "platt"].set_index("scope")["log_loss"]
    wins = int((iso < platt).sum())
    pooled = table[table["scope"] == "pooled"].set_index("method")
    isotonic_wins = (
        wins >= ISOTONIC_MIN_FOLD_WINS and pooled.loc["isotonic", "ece"] < pooled.loc["platt", "ece"]
    )
    chosen = "isotonic" if isotonic_wins else "platt"
    table.attrs["isotonic_fold_wins"] = wins
    table.attrs["n_outer_folds"] = len(iso)
    table.attrs["chosen"] = chosen
    return chosen, table


# --------------------------------------------------------------------------- #
# Stage B and C
# --------------------------------------------------------------------------- #


def fit_final_calibrators(spec: ModelSpec, oof_raw: np.ndarray, y_train) -> Dict[str, Calibrator]:
    """Fit both calibrators on the training rows' out-of-fold scores, averaged
    over CV repeats to one score per applicant. No holdout row is used."""
    averaged = np.asarray(oof_raw, dtype=np.float64).mean(axis=0)
    risk = spec.to_risk(averaged)
    return {method: fit_calibrator(method, risk, y_train) for method in METHODS}


@dataclass
class CalibrationResult:
    model: str
    chosen: str
    calibrators: Dict[str, Calibrator]
    selection: pd.DataFrame
    holdout_preds: Dict[str, np.ndarray]
    metrics: pd.DataFrame
    reliability: Dict[str, pd.DataFrame]
    segments: pd.DataFrame
    flags: List[str]
    summary: Dict[str, object]


def calibrate_model(
    spec: ModelSpec,
    estimator,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    oof_raw: np.ndarray,
    fitted,
    X_holdout: pd.DataFrame,
    holdout_labels: Callable[[], pd.Series],
    segments: Optional[Dict[str, pd.Series]] = None,
    n_boot: int = 400,
) -> CalibrationResult:
    """Run stages A, B and C for one model.

    ``holdout_labels`` is called exactly once, after every calibrator has been
    fitted; nothing before that point can see a holdout label.
    """
    LOGGER.info("calibration: %s -- stage A (nested cross-fitting on training rows)", spec.name)
    nested = nested_cross_fit(spec, estimator, X_train, y_train)
    chosen, selection = choose_method(y_train, nested)
    LOGGER.info(
        "calibration: %s -- chose %s (isotonic won %d/%d outer folds on log loss)",
        spec.name,
        chosen,
        selection.attrs["isotonic_fold_wins"],
        selection.attrs["n_outer_folds"],
    )

    LOGGER.info("calibration: %s -- stage B (final calibrators on out-of-fold scores)", spec.name)
    calibrators = fit_final_calibrators(spec, oof_raw, y_train)

    holdout_raw_score = np.asarray(spec.scorer(fitted, X_holdout), dtype=np.float64)
    holdout_risk = spec.to_risk(holdout_raw_score)
    holdout_preds = {"raw": np.asarray(spec.raw_pd(fitted, X_holdout), dtype=np.float64)}
    for method in METHODS:
        holdout_preds[method] = calibrators[method].predict(holdout_risk)

    LOGGER.info("calibration: %s -- stage C (single evaluation on the frozen holdout)", spec.name)
    y_holdout = np.asarray(holdout_labels())  # first and only access to holdout labels

    # holdout_risk is already "larger = riskier" (it is -points for the scorecard), so it
    # is the right orientation for an AUC against the default label as-is.
    auc_only = {"integer_score": holdout_risk} if spec.name == "scorecard" else {}
    metrics = holdout_metrics(y_holdout, holdout_preds, auc_only=auc_only, n_boot=n_boot)
    reliability = {
        variant: reliability_table(y_holdout, holdout_preds[variant], n_boot=n_boot)
        for variant in ("raw", chosen)
    }
    segment_table = pd.DataFrame()
    if segments:
        segment_table = segment_calibration(
            y_holdout, holdout_preds[chosen], segments, X_holdout.index
        )

    chosen_row = metrics[(metrics["variant"] == chosen)].set_index("metric")
    flags: List[str] = []
    rel = float(chosen_row.loc["rel_diff", "estimate"])
    if abs(rel) > MEAN_PD_FLAG:
        flags.append(f"mean PD differs from the observed rate by {rel:+.1%} (relative; threshold 5%)")
    ece = float(chosen_row.loc["ece", "estimate"])
    if ece > ECE_FLAG:
        flags.append(f"ECE {ece:.4f} above 0.01")
    n_bad_bins = int(reliability[chosen]["flag"].sum())
    if n_bad_bins:
        flags.append(f"{n_bad_bins} PD decile(s) with a gap whose interval excludes 0")
    if len(segment_table) and segment_table["flag"].any():
        bad = segment_table[segment_table["flag"]]
        flags.append(
            "segments with a gap whose interval excludes 0: "
            + ", ".join(f"{r.segment}={r.group}" for r in bad.itertuples())
        )

    summary: Dict[str, object] = {
        "chosen": chosen,
        "selection_rule": {
            "isotonic_folds_won": selection.attrs["isotonic_fold_wins"],
            "n_outer_folds": selection.attrs["n_outer_folds"],
            "min_wins_required": ISOTONIC_MIN_FOLD_WINS,
        },
        "flags": flags,
    }
    return CalibrationResult(
        model=spec.name,
        chosen=chosen,
        calibrators=calibrators,
        selection=selection,
        holdout_preds=holdout_preds,
        metrics=metrics,
        reliability=reliability,
        segments=segment_table,
        flags=flags,
        summary=summary,
    )


def plot_reliability(results: Sequence[CalibrationResult], path) -> None:
    """Reliability diagram per model: raw and chosen-calibrated decile points
    against the diagonal, with the bootstrap interval of each decile's gap."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, len(results), figsize=(5.5 * len(results), 5), squeeze=False)
    for ax, result in zip(axes[0], results):
        top = 0.0
        for variant, colour, label in (
            ("raw", "#c0392b", "uncalibrated"),
            (result.chosen, "#1f77b4", f"calibrated ({result.chosen})"),
        ):
            table = result.reliability[variant]
            ax.errorbar(
                table["mean_pred"],
                table["observed"],
                yerr=[
                    (table["gap_obs_minus_pred"] - table["gap_ci_low"]).clip(lower=0),
                    (table["gap_ci_high"] - table["gap_obs_minus_pred"]).clip(lower=0),
                ],
                fmt="o-",
                color=colour,
                label=label,
                capsize=2,
            )
            top = max(top, float(table["mean_pred"].max()), float(table["observed"].max()))
        ax.plot([0, top], [0, top], "k--", linewidth=1, label="perfect calibration")
        ax.set_title(f"{result.model}: holdout reliability by PD decile")
        ax.set_xlabel("mean predicted PD")
        ax.set_ylabel("observed default rate")
        ax.legend()
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
