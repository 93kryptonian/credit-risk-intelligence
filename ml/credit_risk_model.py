"""End-to-end pipeline for the Home Credit default-risk analysis.

The pipeline trains two complementary models:
- WOE + Logistic Regression for an interpretable scorecard.
- Gradient Boosting as a nonlinear ranking challenger.

Feature engineering, modeling and evaluation are implemented in ``src/``,
re-exported here so ``import credit_risk_model as crm`` keeps working for
notebook use. This module handles configuration, orchestration, CLI
execution and writing output artifacts.

Reason codes are generated deterministically from scorecard point
contributions. No LLM is involved in scoring, decisions or explanations.

Usage
-----
    python credit_risk_model.py --sample 30000
    python credit_risk_model.py --output-dir artifacts
    python credit_risk_model.py --use-cache
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from sklearn.model_selection import train_test_split

import numpy as np
import pandas as pd

# Re-exported explicitly rather than by wildcard, so ``crm.<name>`` in the
# notebook keeps working while every name's origin stays traceable.
from src.data import (
    DAYS_EMPLOYED_SENTINEL,
    DEFAULT_SPLIT_SEED,
    RANDOM_STATE,
    PipelineConfig,
    build_feature_matrix,
    fix_days_employed,
    read_table,
    safe_divide,
)
from src.features import (
    EXCLUDED_FEATURES,
    FEATURE_GLOSSARY,
    build_business_features,
    build_segments,
    prepare_model_inputs,
)
from src.woe import (
    SCORECARD_BASE_ODDS,
    SCORECARD_BASE_POINTS,
    SCORECARD_PDO,
    IVSelector,
    WOETransformer,
    scorecard_applicant_points,
    scorecard_base_score,
    scorecard_points,
    scorecard_total_points,
    select_by_iv,
)
from src.models import (
    EvaluationResult,
    boosting_contributions,
    build_boosting_model,
    build_scorecard_model,
    evaluate_model,
    repeated_cv_auc,
    shap_explain,
    shap_explain_applicant,
)
from src.calibration import (
    ModelSpec,
    calibrate_model,
    logit,
    plot_reliability,
)
from src.evaluation import (
    BusinessAssumptions,
    bootstrap_auc_ci,
    business_impact_simulation,
    capacity_analysis,
    compare_model_agreement,
    format_impact_simulation,
    population_stability_index,
    process_comparison,
    segment_performance,
    threshold_economics,
)

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning)

LOGGER = logging.getLogger("credit_risk")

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
)

#: IV feature selection for the scorecard. Refitted on the training rows of every
#: CV fold (see ``IVSelector``); features above ``max_iv`` are flagged, not dropped.
IV_SELECTION = {"min_iv": 0.02, "max_iv": 0.60, "top_n": 30}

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


def scorecard_parity(
    fitted, table: pd.DataFrame, X: pd.DataFrame, n_rows: int = 300
) -> Dict[str, object]:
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


def setup_logging(verbose: bool = True) -> None:
    """Configure root logging with a compact, timestamped format."""
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )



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



def run_pipeline(config: PipelineConfig) -> Dict[str, object]:
    """Run the credit-risk pipeline and write evaluation artifacts."""
    overall_start = time.time()
    frame = build_feature_matrix(config)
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
    }

    # --- Model 1: Scorecard Logistic Regression ------ #
    # IV selection is the first pipeline step, so every CV fold selects its own
    # features from that fold's training rows; the final fit selects from all of
    # X_train and never sees the holdout.
    scorecard_pipeline = build_scorecard_model(
        n_bins=config.n_woe_bins,
        min_bin_fraction=config.min_bin_fraction,
        iv_selection=IV_SELECTION,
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
    results["high_iv_features"] = iv_table[iv_table["iv"] > IV_SELECTION["max_iv"]][
        "feature"
    ].tolist()
    results["config"]["n_features_scorecard"] = len(scorecard_features)

    scorecard_table = scorecard_points(sc_fitted)
    scorecard_table.to_csv(config.output_dir / "scorecard_points.csv", index=False)
    results["scorecard_features"] = scorecard_features
    results["scorecard_top_spread"] = (
        scorecard_table.drop_duplicates("feature")
        .head(15)[["feature", "points_spread"]]
        .to_dict("records")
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

    # --- Calibration (protocol: docs/reproducibility/step1b-calibration-protocol.md) --- #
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
    except BaseException as exc:  # noqa: BLE001 - includes MemoryError
        LOGGER.warning("SHAP stage failed (%s) -- continuing without it", exc)
        results["shap_error"] = str(exc)

    # --- Business impact: before vs after ------- #
    # bo_proba drives ranking here; sc_fitted/scorecard produce the reason codes below.
    assumptions = BusinessAssumptions()
    simulation = business_impact_simulation(y_valid, bo_proba, assumptions)
    results["impact_simulation"] = simulation
    results["process_comparison"] = process_comparison().to_dict("records")
    process_comparison().to_csv(
        config.output_dir / "process_before_after.csv", index=False
    )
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
    except BaseException as exc:  # noqa: BLE001
        LOGGER.warning("explanation stage failed (%s) -- continuing", exc)
        results["explanation_error"] = str(exc)

    results["runtime_seconds"] = round(time.time() - overall_start, 1)

    results["missing_artifacts"] = missing_artifacts(config.output_dir, config.cache_path)
    if results["missing_artifacts"]:
        LOGGER.warning("INCOMPLETE RUN -- missing artifacts: %s", results["missing_artifacts"])

    output_path = config.output_dir / "results.json"
    with open(output_path, "w") as handle:
        json.dump(results, handle, indent=2, default=str)
    LOGGER.info("wrote %s", output_path)

    print_summary(results)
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


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Home Credit two-model credit risk pipeline",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("home-credit-default-risk"),
        help="Directory containing the competition CSV files",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="Subsample N applicants for a fast run (recommended: 30000)",
    )
    parser.add_argument("--test-size", type=float, default=0.20)
    parser.add_argument(
        "--split-seed",
        type=int,
        default=DEFAULT_SPLIT_SEED,
        help="Seed of the train/holdout split (separate from the model seed)",
    )
    parser.add_argument("--cv-splits", type=int, default=5)
    parser.add_argument("--cv-repeats", type=int, default=2)
    parser.add_argument("--n-woe-bins", type=int, default=8)
    parser.add_argument(
        "--keep-gender",
        action="store_true",
        help="Retain CODE_GENDER (only to quantify the fairness trade-off)",
    )
    parser.add_argument("--use-cache", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Command-line entry point. Returns 0 on success, 1 on a handled failure."""
    args = parse_args(argv)
    setup_logging(verbose=not args.quiet)

    config = PipelineConfig(
        data_dir=args.data_dir,
        output_dir=args.output_dir,
        sample=args.sample,
        test_size=args.test_size,
        split_seed=args.split_seed,
        cv_splits=args.cv_splits,
        cv_repeats=args.cv_repeats,
        n_woe_bins=args.n_woe_bins,
        keep_gender=args.keep_gender,
        use_cache=args.use_cache,
    )

    try:
        run_pipeline(config)
    except FileNotFoundError as exc:
        LOGGER.error("%s", exc)
        LOGGER.error("Pass --data-dir pointing at the competition CSV directory.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
