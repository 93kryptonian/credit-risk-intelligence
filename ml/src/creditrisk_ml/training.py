"""Training workflow for the scorecard and XGBoost models.

The methodology is that of the run of record
(docs/ml/reproducibility/step1a-protocol.md, step1b-calibration-protocol.md):
frozen stratified holdout (split seed 20261017), 5x2 repeated stratified CV
with fold-local IV selection, Platt / isotonic choice by nested cross-fitting
on training rows only, one evaluation of the frozen holdout.

On top of that, a run exports one verified bundle per model and checks that
scoring through the bundle reproduces the training path on every holdout row.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from creditrisk_ml.bundle import (
    FAMILY_SCORECARD,
    FAMILY_XGBOOST,
    SCORECARD_TABLE_FILE,
    CalibratorRuntime,
    ExportedBundle,
    ScorecardRuntime,
    _json_safe,
    export_bundle,
    load_bundle,
    scorecard_table_csv,
)
from creditrisk_ml.calibration import CalibrationResult, ModelSpec, calibrate_model, logit, plot_reliability
from creditrisk_ml.config import BOOSTING_MODEL_ID, SCORECARD_MODEL_ID, PipelineConfig
from creditrisk_ml.contract import FeatureContract, contract_from_training, serving_inputs_from_training_frame
from creditrisk_ml.data import (
    FEATURE_DEFINITIONS_VERSION,
    build_feature_matrix,
    data_fingerprint,
    point_in_time_report,
)
from creditrisk_ml.evaluation import (
    BusinessAssumptions,
    business_impact_simulation,
    capacity_analysis,
    compare_model_agreement,
    format_impact_simulation,
    process_comparison,
    segment_performance,
    threshold_economics,
)
from creditrisk_ml.features import build_segments, prepare_model_inputs
from creditrisk_ml.inference import PDScorer
from creditrisk_ml.models import (
    EvaluationResult,
    build_boosting_model,
    build_scorecard_model,
    evaluate_model,
    shap_explain,
)
from creditrisk_ml.woe import (
    SCORECARD_BASE_ODDS,
    SCORECARD_BASE_POINTS,
    SCORECARD_PDO,
    scorecard_applicant_points,
    scorecard_points,
    scorecard_total_points,
)

LOGGER = logging.getLogger("credit_risk")

#: Version of the feature contract shipped in bundles from this code.
CONTRACT_VERSION = "1.0.0"

#: Serving PD must equal the training-path PD within this absolute tolerance.
#: Both paths run the same float64 arithmetic on the same values and the model
#: files round-trip exactly, so the expected difference is 0; the tolerance
#: only absorbs platform summation-order effects.
PARITY_PD_TOLERANCE = 1e-9

#: Quantiles of the holdout PD stored in each bundle as the monitoring reference.
REFERENCE_QUANTILES = (0.0, 0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0)


def write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(_json_safe(payload), indent=2, sort_keys=True, default=str) + "\n")


#: Files a complete run leaves in the output directory (``results.json`` is
#: written last and checked separately). A stage that fails non-fatally -- SHAP,
#: the parquet cache -- must not let the run look fully successful.
EXPECTED_ARTIFACTS = (
    "scorecard_points.csv",
    "boosting_importance.csv",
    "shap_importance.csv",
    "segment_performance_scorecard.csv",
    "segment_performance_boosting.csv",
    "threshold_economics.csv",
    "process_before_after.csv",
    "impact_simulation.txt",
    "calibration_holdout_metrics.csv",
    "calibration_selection_scorecard.csv",
    "calibration_selection_boosting.csv",
    "calibration_reliability_scorecard.csv",
    "calibration_reliability_boosting.csv",
    "calibration_segments_scorecard.csv",
    "calibration_segments_boosting.csv",
    "calibration_reliability.png",
    "calibrators.joblib",
    "bundle_digests.json",
    "serving_parity.json",
)


def missing_artifacts(output_dir: Path, cache_path: Optional[Path] = None) -> List[str]:
    """Names of expected artifacts that are absent from ``output_dir``
    (plus the feature cache, if ``cache_path`` is given)."""
    missing = [name for name in EXPECTED_ARTIFACTS if not (output_dir / name).exists()]
    if cache_path is not None and not cache_path.exists():
        missing.append(cache_path.name)
    return missing


def _spec_scorecard() -> ModelSpec:
    # The scorecard's calibrator input is the official integer score; riskier = lower.
    return ModelSpec(
        name="scorecard",
        scorer=lambda model, X: scorecard_total_points(model, X),
        to_risk=lambda raw: -np.asarray(raw, dtype=np.float64),
        raw_pd=lambda model, X: model.predict_proba(X)[:, 1],
    )


def _spec_boosting() -> ModelSpec:
    return ModelSpec(
        name="boosting",
        scorer=lambda model, X: model.predict_proba(X)[:, 1],
        to_risk=logit,
        raw_pd=lambda model, X: model.predict_proba(X)[:, 1],
    )


def scorecard_parity(fitted, table: pd.DataFrame, X: pd.DataFrame, n_rows: int = 300) -> Dict[str, object]:
    """Compare ``scorecard_total_points`` with base score + the per-feature
    points of ``scorecard_applicant_points`` on the first ``n_rows`` rows."""
    vectorised = scorecard_total_points(fitted, X.iloc[:n_rows])
    base = int(table.attrs.get("base_score", 0))
    reference = []
    for position in range(min(n_rows, len(X))):
        contributions = scorecard_applicant_points(fitted, table, X, position)
        reference.append(base + int(contributions["points"].sum()) if len(contributions) else base)
    diff = np.abs(vectorised - np.asarray(reference, dtype=np.float64))
    return {
        "rows_compared": int(len(reference)),
        "max_abs_diff": float(diff.max()),
        "rows_differing": int((diff > 0).sum()),
    }


def write_calibration_artifacts(output_dir: Path, outcomes: Dict[str, object]) -> Dict[str, object]:
    """Write calibration tables, plot and fitted calibrators; return the JSON summary."""
    import joblib

    summary: Dict[str, object] = {}
    metric_frames = []
    for name, result in outcomes.items():
        result.selection.to_csv(output_dir / f"calibration_selection_{name}.csv", index=False)
        reliability = pd.concat(
            [table.assign(variant=variant) for variant, table in result.reliability.items()],
            ignore_index=True,
        )
        reliability.to_csv(output_dir / f"calibration_reliability_{name}.csv", index=False)
        result.segments.to_csv(output_dir / f"calibration_segments_{name}.csv", index=False)
        metric_frames.append(result.metrics.assign(model=name))
        compact: Dict[str, object] = dict(result.summary)
        compact["holdout_metrics"] = {
            variant: {
                row.metric: {
                    "estimate": row.estimate,
                    "ci_low": row.ci_low,
                    "ci_high": row.ci_high,
                }
                for row in group.itertuples()
            }
            for variant, group in result.metrics.groupby("variant", sort=False)
        }
        summary[name] = compact
    pd.concat(metric_frames, ignore_index=True).to_csv(
        output_dir / "calibration_holdout_metrics.csv", index=False
    )
    plot_reliability(list(outcomes.values()), output_dir / "calibration_reliability.png")
    joblib.dump(
        {name: {"chosen": r.chosen, "calibrators": r.calibrators} for name, r in outcomes.items()},
        output_dir / "calibrators.joblib",
    )
    return summary


# Reason codes: deterministic, from scorecard point contributions.


def deterministic_reason_codes(contributions: pd.DataFrame, top_n: int) -> List[str]:
    """Build reason-code strings directly from the ``top_n`` lowest-scoring
    point contributions, no LLM involved."""
    worst = contributions.nsmallest(top_n, "points_vs_median")
    reasons = []
    for _, row in worst.iterrows():
        reasons.append(
            f"{row['feature']}: value {row['value']!r} falls in band {row['bin']} "
            f"(observed default rate {row['bin_default_rate']:.1%}), "
            f"costing {abs(int(row['points_vs_median']))} points versus a typical applicant."
        )
    return reasons


def generate_reason_codes(contributions: pd.DataFrame, top_n: int = 4) -> Dict[str, object]:
    """Turn scorecard point contributions into adverse-action reason strings
    with ``deterministic_reason_codes``."""
    if contributions.empty:
        return {"reasons": [], "source": "deterministic", "narrative": ""}
    return {
        "reasons": deterministic_reason_codes(contributions, top_n),
        "narrative": "",
        "source": "deterministic",
    }


# Orchestration


def run_training(config: PipelineConfig) -> Dict[str, object]:
    """Run the training workflow: build features, fit and evaluate both models,
    calibrate, write evaluation artifacts, export one bundle per model and
    verify training-serving parity on the frozen holdout."""
    overall_start = time.time()
    config.output_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        model_id: config.bundle_dir / model_id / config.model_version
        for model_id in (SCORECARD_MODEL_ID, BOOSTING_MODEL_ID)
    }
    existing = [str(p) for p in targets.values() if p.exists()]
    if existing:
        raise FileExistsError(
            f"bundles already exist (bundles are immutable; use a new output dir or version): {existing}"
        )

    fingerprint = data_fingerprint(config.data_dir)
    point_in_time: Optional[Dict[str, object]] = None
    if config.check_point_in_time:
        point_in_time = point_in_time_report(
            config.data_dir, max_violation_rate=config.max_point_in_time_violation_rate
        )
        write_json(config.output_dir / "point_in_time.json", point_in_time)
    frame = build_feature_matrix(config, fingerprint=fingerprint)
    features, target, dropped = prepare_model_inputs(frame, config.keep_gender)

    X_train, X_valid, y_train, y_valid = train_test_split(
        features,
        target,
        test_size=config.test_size,
        stratify=target,
        random_state=config.split_seed,
    )
    LOGGER.info(
        "split: train %s / valid %s (positive rate %.4f / %.4f)",
        f"{len(X_train):,}",
        f"{len(X_valid):,}",
        y_train.mean(),
        y_valid.mean(),
    )

    results: Dict[str, object] = {
        "config": {
            "sample": config.sample,
            "test_size": config.test_size,
            "cv": f"{config.cv_splits}x{config.cv_repeats}",
            "keep_gender": config.keep_gender,
            "split_seed": config.split_seed,
            "random_state": config.random_state,
            "n_applicants": int(len(features)),
            "n_train": int(len(X_train)),
            "n_holdout": int(len(X_valid)),
            "n_features_total": int(features.shape[1]),
            "positive_rate": float(target.mean()),
            "positive_rate_train": float(y_train.mean()),
            "positive_rate_holdout": float(y_valid.mean()),
        },
        "dropped_columns": dropped[:50],
        "data_fingerprint_sha256": fingerprint["sha256"],
    }
    if point_in_time is not None:
        results["point_in_time"] = point_in_time["tables"]

    # --- Model 1: Scorecard Logistic Regression ------ #
    # IV selection is the first pipeline step, so every CV fold selects its own
    # features from that fold's training rows; the final fit selects from all of
    # X_train and never sees the holdout.
    scorecard_pipeline = build_scorecard_model(
        n_bins=config.n_woe_bins,
        min_bin_fraction=config.min_bin_fraction,
        iv_selection=config.iv_selection,
    )
    sc_result, sc_fitted, sc_proba = evaluate_model(
        "Scorecard Logistic Regression",
        scorecard_pipeline,
        X_train,
        y_train,
        X_valid,
        y_valid,
        config.cv_splits,
        config.cv_repeats,
        extra_scorers={"points": lambda model, X: scorecard_total_points(model, X)},
    )
    selector = sc_fitted.named_steps["select"]
    scorecard_features = list(selector.selected_)
    iv_table = selector.iv_table_
    sc_result.n_features = len(scorecard_features)
    LOGGER.info(
        "IV selection (final fit) kept %d of %d features for the scorecard",
        len(scorecard_features),
        X_train.shape[1],
    )
    results["scorecard"] = sc_result.to_dict()
    results["iv_top25"] = iv_table.head(25).to_dict("records")
    # Flag unusually high IV for provenance review; do not remove automatically.
    results["high_iv_features"] = iv_table[iv_table["iv"] > config.iv_selection["max_iv"]]["feature"].tolist()
    results["config"]["n_features_scorecard"] = len(scorecard_features)

    scorecard_table = scorecard_points(sc_fitted)
    scorecard_table.to_csv(config.output_dir / "scorecard_points.csv", index=False)
    results["scorecard_features"] = scorecard_features
    results["scorecard_top_spread"] = (
        scorecard_table.drop_duplicates("feature").head(15)[["feature", "points_spread"]].to_dict("records")
    )

    # --- Model 2: Gradient Boosting ------------ #
    scale_pos_weight = float((y_train == 0).sum() / max((y_train == 1).sum(), 1))
    boosting = build_boosting_model(scale_pos_weight)
    bo_result, bo_fitted, bo_proba = evaluate_model(
        "Gradient Boosting",
        boosting,
        X_train,
        y_train,
        X_valid,
        y_valid,
        config.cv_splits,
        config.cv_repeats,
    )
    results["boosting"] = bo_result.to_dict()

    importance = pd.DataFrame(
        {
            "feature": X_train.columns,
            "importance": getattr(bo_fitted, "feature_importances_", np.zeros(X_train.shape[1])),
        }
    ).sort_values("importance", ascending=False, ignore_index=True)
    importance.to_csv(config.output_dir / "boosting_importance.csv", index=False)
    results["boosting_top20"] = importance.head(20).to_dict("records")

    # --- Calibration (protocol: docs/ml/reproducibility/step1b-calibration-protocol.md) --- #
    segments = build_segments(frame.loc[X_valid.index])
    parity = scorecard_parity(sc_fitted, scorecard_table, X_valid)
    LOGGER.info("scorecard points parity: %s", parity)
    outcomes = {}
    for spec, estimator, result, fitted, oof_key in (
        (_spec_scorecard(), scorecard_pipeline, sc_result, sc_fitted, "points"),
        (_spec_boosting(), boosting, bo_result, bo_fitted, "proba"),
    ):
        outcomes[spec.name] = calibrate_model(
            spec,
            estimator,
            X_train,
            y_train,
            result.oof_scores[oof_key],
            fitted,
            X_valid,
            holdout_labels=lambda: y_valid,
            segments=segments,
        )
    results["calibration"] = write_calibration_artifacts(config.output_dir, outcomes)
    results["calibration"]["scorecard_points_parity"] = parity
    # Raw (uncalibrated) models stay the comparison point; PDs below use rank only.

    # --- Stability: per-segment performance ------------------ #
    for label, proba in (("scorecard", sc_proba), ("boosting", bo_proba)):
        table = segment_performance(X_valid, y_valid, proba, segments)
        table.to_csv(config.output_dir / f"segment_performance_{label}.csv", index=False)
        results[f"segments_{label}"] = table.to_dict("records")

    # --- Operating point economics ------- #
    thresholds = threshold_economics(y_valid, bo_proba)
    thresholds.to_csv(config.output_dir / "threshold_economics.csv", index=False)
    best = thresholds.loc[thresholds["total_cost"].idxmin()]
    results["cost_optimal_threshold"] = best.to_dict()
    results["capacity_analysis"] = capacity_analysis(y_valid, bo_proba).to_dict("records")
    results["capacity_analysis_scorecard"] = capacity_analysis(y_valid, sc_proba).to_dict("records")

    # --- Champion / challenger ------ #
    results["agreement"] = compare_model_agreement(sc_proba, bo_proba, y_valid)

    # --- SHAP interpretability ------ #
    # SHAP previously OOM-killed the process here; guarded so it stays optional.
    try:
        shap_output = shap_explain(bo_fitted, X_train)
        if shap_output.get("available"):
            shap_table = shap_output["importance"]
            shap_table.to_csv(config.output_dir / "shap_importance.csv", index=False)
            results["shap_top20"] = shap_table.head(20).to_dict("records")
    except Exception as exc:  # includes MemoryError; KeyboardInterrupt still stops the run
        LOGGER.warning("SHAP stage failed (%s) -- continuing without it", exc)
        results["shap_error"] = str(exc)

    # --- Business impact: before vs after ------- #
    # bo_proba drives ranking here; sc_fitted/scorecard produce the reason codes below.
    assumptions = BusinessAssumptions()
    simulation = business_impact_simulation(y_valid, bo_proba, assumptions)
    results["impact_simulation"] = simulation
    results["process_comparison"] = process_comparison().to_dict("records")
    process_comparison().to_csv(config.output_dir / "process_before_after.csv", index=False)
    with open(config.output_dir / "impact_simulation.txt", "w") as handle:
        handle.write(format_impact_simulation(simulation))

    # --- Worked adverse-action explanation ------- #
    # Highest predicted-risk applicant in the validation set. Guarded so a
    # failure here cannot fail the run.
    try:
        worst_position = int(np.argmax(sc_proba))
        contributions = scorecard_applicant_points(
            sc_fitted, scorecard_table, X_valid[scorecard_features], worst_position
        )
        if not contributions.empty:
            base = int(scorecard_table.attrs.get("base_score", 0))
            feature_points = int(contributions["points"].sum())
            total_points = base + feature_points
            reasons = generate_reason_codes(contributions)
            results["example_explanation"] = {
                "scorecard_base_score": base,
                "scorecard_feature_points": feature_points,
                "scorecard_total_points": total_points,
                "risk_score_uncalibrated": float(sc_proba[worst_position]),
                "actual_target": int(y_valid.iloc[worst_position]),
                "contributions": contributions.head(10).to_dict("records"),
                "reason_codes": reasons,
            }
    except Exception as exc:
        LOGGER.warning("explanation stage failed (%s) -- continuing", exc)
        results["explanation_error"] = str(exc)

    # --- Model bundles and training-serving parity ------- #
    contract = contract_from_training(frame, list(X_train.columns), version=CONTRACT_VERSION)
    training_data = {
        "dataset": "Home Credit Default Risk (Kaggle competition): application_train and history tables",
        "data_fingerprint": fingerprint,
        "feature_definitions_version": FEATURE_DEFINITIONS_VERSION,
        "n_applicants": int(len(features)),
        "n_train": int(len(X_train)),
        "n_holdout": int(len(X_valid)),
        "positive_rate_train": float(y_train.mean()),
        "positive_rate_holdout": float(y_valid.mean()),
        "split": {
            "method": "stratified train_test_split",
            "test_size": config.test_size,
            "split_seed": config.split_seed,
        },
        "sample": config.sample,
    }
    exports = export_model_bundles(
        config,
        targets,
        contract,
        training_data,
        scorecard=(sc_result, sc_fitted, outcomes["scorecard"], scorecard_table),
        boosting=(bo_result, bo_fitted, outcomes["boosting"]),
        y_valid=y_valid,
    )
    digests = {
        e.model_id: {
            "model_version": e.model_version,
            "path": e.path.relative_to(config.output_dir).as_posix(),
            "manifest_sha256": e.manifest_sha256,
        }
        for e in exports.values()
    }
    write_json(config.output_dir / "bundle_digests.json", digests)
    results["bundles"] = digests

    serving_inputs = serving_inputs_from_training_frame(frame.loc[X_valid.index], contract)
    parity = {
        "scorecard": check_serving_parity(
            PDScorer(load_bundle(exports["scorecard"].path, exports["scorecard"].manifest_sha256)),
            serving_inputs,
            expected_matrix=X_valid,
            expected_raw=scorecard_total_points(sc_fitted, X_valid),
            expected_pd=outcomes["scorecard"].holdout_preds[outcomes["scorecard"].chosen],
            raw_tolerance=0.0,
        ),
        "boosting": check_serving_parity(
            PDScorer(load_bundle(exports["boosting"].path, exports["boosting"].manifest_sha256)),
            serving_inputs,
            expected_matrix=X_valid,
            expected_raw=bo_fitted.predict_proba(X_valid)[:, 1],
            expected_pd=outcomes["boosting"].holdout_preds[outcomes["boosting"].chosen],
            raw_tolerance=PARITY_PD_TOLERANCE,
        ),
    }
    write_json(config.output_dir / "serving_parity.json", parity)
    results["serving_parity"] = parity
    for name, report in parity.items():
        level = logging.INFO if report["passed"] else logging.ERROR
        LOGGER.log(
            level,
            "serving parity %s: passed=%s rows=%s max_abs_pd_diff=%s",
            name,
            report["passed"],
            report["rows"],
            report["max_abs_pd_diff"],
        )

    results["runtime_seconds"] = round(time.time() - overall_start, 1)

    results["missing_artifacts"] = missing_artifacts(config.output_dir, config.cache_path)
    if results["missing_artifacts"]:
        LOGGER.warning("INCOMPLETE RUN -- missing artifacts: %s", results["missing_artifacts"])

    output_path = config.output_dir / "results.json"
    with open(output_path, "w") as handle:
        json.dump(results, handle, indent=2, default=str)
    LOGGER.info("wrote %s", output_path)
    return results


def print_summary(results: Dict[str, object]) -> None:
    """Print a human-readable summary of a completed run."""
    sc = results.get("scorecard", {})
    bo = results.get("boosting", {})

    print("\n" + "=" * 74)
    print("HOME CREDIT DEFAULT RISK -- TWO-MODEL RESULT SUMMARY")
    print("=" * 74)
    config = results.get("config", {})
    print(
        f"applicants {config.get('n_applicants'):,} | "
        f"features {config.get('n_features_total')} | "
        f"positive rate {config.get('positive_rate', 0):.4f}"
    )
    print("-" * 74)
    header = f"{'model':<32}{'CV AUC':>16}{'valid AUC':>12}{'gap':>9}"
    print(header)
    for label, block in (("Scorecard LR", sc), ("Gradient Boosting", bo)):
        if not block:
            continue
        print(
            f"{label:<32}"
            f"{block.get('cv_auc_mean', float('nan')):.5f} "
            f"+/- {block.get('cv_auc_std', float('nan')):.5f}"
            f"{block.get('valid_auc', float('nan')):>12.5f}"
            f"{block.get('train_valid_gap', float('nan')):>+9.4f}"
        )
    print("-" * 74)
    agreement = results.get("agreement", {})
    if agreement:
        print(
            f"model agreement {agreement.get('agreement_rate', 0):.1%} | "
            f"rank corr {agreement.get('rank_correlation', float('nan')):.3f} | "
            f"disagreement {agreement.get('disagreement_share', 0):.1%}"
        )
    print(f"runtime {results.get('runtime_seconds')}s")
    if results.get("missing_artifacts"):
        print(f"INCOMPLETE RUN -- missing artifacts: {', '.join(results['missing_artifacts'])}")
    print("=" * 74 + "\n")

    simulation = results.get("impact_simulation")
    if simulation:
        print(format_impact_simulation(simulation))


# Bundle export and serving parity


def code_version() -> Dict[str, object]:
    """Git commit of the package source, if it is inside a git checkout."""
    here = Path(__file__).resolve().parent
    try:
        commit = subprocess.run(
            ["git", "-C", str(here), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(here), "status", "--porcelain", "--", "."],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return {"git_commit": None, "uncommitted_changes": None}
    return {"git_commit": commit, "uncommitted_changes": bool(dirty)}


def _metric_block(result: CalibrationResult, variant: str) -> Dict[str, object]:
    rows = result.metrics[result.metrics["variant"] == variant]
    return {
        row.metric: {"estimate": row.estimate, "ci_low": row.ci_low, "ci_high": row.ci_high}
        for row in rows.itertuples()
    }


def _model_metrics(
    evaluation: EvaluationResult, calibration: CalibrationResult, y_valid: pd.Series
) -> Dict[str, object]:
    """Metrics stored in a bundle, kept apart by what they measure."""
    calibrated = calibration.holdout_preds[calibration.chosen]
    quantiles = np.quantile(calibrated, REFERENCE_QUANTILES)
    return {
        "evaluation_set": "frozen holdout",
        "discrimination_raw_model": {
            "cv_auc_mean": evaluation.cv_auc_mean,
            "cv_auc_std": evaluation.cv_auc_std,
            "cv_repeat_means": evaluation.cv_repeat_means,
            "train_auc": evaluation.train_auc,
            "holdout_auc": evaluation.valid_auc,
            "holdout_auc_ci": list(evaluation.auc_ci),
            "holdout_pr_auc": evaluation.valid_pr_auc,
        },
        "calibrated_probability_quality": _metric_block(calibration, calibration.chosen),
        "uncalibrated_probability_quality": _metric_block(calibration, "raw"),
        "calibration_flags": list(calibration.flags),
        "ranking_at_review_capacity": capacity_analysis(y_valid, calibrated).to_dict("records"),
        "reference": {
            "source": "calibrated PD on the frozen holdout",
            "pd_quantiles": {f"{q:g}": float(v) for q, v in zip(REFERENCE_QUANTILES, quantiles)},
        },
    }


def _estimator_params(estimator) -> Dict[str, object]:
    if hasattr(estimator, "named_steps"):
        return {name: step.get_params(deep=False) for name, step in estimator.named_steps.items()}
    return estimator.get_params(deep=False)


def export_model_bundles(
    config: PipelineConfig,
    targets: Mapping[str, Path],
    contract: FeatureContract,
    training_data: Mapping[str, object],
    *,
    scorecard: Tuple[EvaluationResult, object, CalibrationResult, pd.DataFrame],
    boosting: Tuple[EvaluationResult, object, CalibrationResult],
    y_valid: pd.Series,
) -> Dict[str, ExportedBundle]:
    """Export the scorecard and XGBoost bundles of a finished run."""
    common_config = {
        "random_state": config.random_state,
        "cv": f"{config.cv_splits}x{config.cv_repeats} repeated stratified",
        "keep_gender": config.keep_gender,
    }
    version = code_version()
    exports: Dict[str, ExportedBundle] = {}

    sc_result, sc_fitted, sc_cal, sc_table = scorecard
    sc_runtime = ScorecardRuntime.from_pipeline(
        sc_fitted, SCORECARD_BASE_POINTS, SCORECARD_BASE_ODDS, SCORECARD_PDO
    )
    exports["scorecard"] = export_bundle(
        targets[SCORECARD_MODEL_ID],
        model_id=SCORECARD_MODEL_ID,
        model_version=config.model_version,
        model_family=FAMILY_SCORECARD,
        model_payload=(
            json.dumps(_json_safe(sc_runtime.to_dict()), indent=2, sort_keys=True) + "\n"
        ).encode(),
        calibrator=CalibratorRuntime.from_calibrator(
            sc_cal.calibrators[sc_cal.chosen], "negative_scorecard_points"
        ),
        contract=contract,
        training_data=training_data,
        training_config={
            **common_config,
            "n_woe_bins": config.n_woe_bins,
            "min_bin_fraction": config.min_bin_fraction,
            "iv_selection": dict(config.iv_selection),
            "scorecard_scaling": {
                "base_points": SCORECARD_BASE_POINTS,
                "base_odds": SCORECARD_BASE_ODDS,
                "pdo": SCORECARD_PDO,
            },
            "selected_features": sc_runtime.feature_names,
            "estimator": _estimator_params(sc_fitted),
        },
        metrics=_model_metrics(sc_result, sc_cal, y_valid),
        calibration={
            "method": sc_cal.chosen,
            "selection": sc_cal.summary["selection_rule"],
            "risk_input": "negative integer scorecard points",
            "fitted_on": "out-of-fold training scores averaged over CV repeats; no holdout rows",
        },
        extra_files={SCORECARD_TABLE_FILE: scorecard_table_csv(sc_table)},
        code_version=version,
    )

    bo_result, bo_fitted, bo_cal = boosting
    exports["boosting"] = export_bundle(
        targets[BOOSTING_MODEL_ID],
        model_id=BOOSTING_MODEL_ID,
        model_version=config.model_version,
        model_family=FAMILY_XGBOOST,
        model_payload=bytes(bo_fitted.get_booster().save_raw(raw_format="json")),
        calibrator=CalibratorRuntime.from_calibrator(bo_cal.calibrators[bo_cal.chosen], "logit_probability"),
        contract=contract,
        training_data=training_data,
        training_config={**common_config, "estimator": _estimator_params(bo_fitted)},
        metrics=_model_metrics(bo_result, bo_cal, y_valid),
        calibration={
            "method": bo_cal.chosen,
            "selection": bo_cal.summary["selection_rule"],
            "risk_input": "logit of the uncalibrated XGBoost probability",
            "fitted_on": "out-of-fold training scores averaged over CV repeats; no holdout rows",
        },
        code_version=version,
    )
    for name, export in exports.items():
        LOGGER.info("bundle %s -> %s (manifest sha256 %s)", name, export.path, export.manifest_sha256)
    return exports


def _frames_identical(a: pd.DataFrame, b: pd.DataFrame) -> List[str]:
    """Columns whose dtype or values differ (NaN equals NaN)."""
    if list(a.columns) != list(b.columns):
        return ["<column order or names differ>"]
    differing = []
    for column in a.columns:
        left, right = a[column], b[column]
        if left.dtype != right.dtype:
            differing.append(f"{column} (dtype {left.dtype} vs {right.dtype})")
            continue
        lv, rv = left.to_numpy(), right.to_numpy()
        same = (lv == rv) | (pd.isna(lv) & pd.isna(rv))
        if not bool(np.all(same)):
            differing.append(str(column))
    return differing


def check_serving_parity(
    scorer: PDScorer,
    serving_inputs: pd.DataFrame,
    *,
    expected_matrix: pd.DataFrame,
    expected_raw: np.ndarray,
    expected_pd: np.ndarray,
    pd_tolerance: float = PARITY_PD_TOLERANCE,
    raw_tolerance: float = 0.0,
) -> Dict[str, object]:
    """Score raw holdout inputs through the bundle (validation, shared feature
    derivation, model, calibrator) and compare row by row with the training
    path: the model matrix, the raw model output and the calibrated PD."""
    validated = scorer.contract.validate(serving_inputs)
    matrix = scorer.contract.build_model_matrix(validated.frame)
    differing = _frames_identical(matrix.reset_index(drop=True), expected_matrix.reset_index(drop=True))
    results = scorer.score(serving_inputs)
    served_pd = np.array([r.pd for r in results])
    served_raw = np.array([r.raw_score for r in results])
    pd_diff = np.abs(served_pd - np.asarray(expected_pd, dtype=np.float64))
    raw_diff = np.abs(served_raw - np.asarray(expected_raw, dtype=np.float64))
    report = {
        "rows": int(len(results)),
        "model_id": scorer.bundle.model_id,
        "model_version": scorer.bundle.model_version,
        "feature_matrix_identical": not differing,
        "differing_columns": differing[:20],
        "pd_tolerance": pd_tolerance,
        "max_abs_pd_diff": float(pd_diff.max()) if len(pd_diff) else 0.0,
        "rows_pd_beyond_tolerance": int((pd_diff > pd_tolerance).sum()),
        "raw_tolerance": raw_tolerance,
        "max_abs_raw_diff": float(raw_diff.max()) if len(raw_diff) else 0.0,
        "rows_raw_beyond_tolerance": int((raw_diff > raw_tolerance).sum()),
        "pd_min": float(served_pd.min()) if len(served_pd) else None,
        "pd_max": float(served_pd.max()) if len(served_pd) else None,
    }
    report["passed"] = bool(
        report["rows"] > 0
        and not differing
        and report["rows_pd_beyond_tolerance"] == 0
        and report["rows_raw_beyond_tolerance"] == 0
    )
    return report
