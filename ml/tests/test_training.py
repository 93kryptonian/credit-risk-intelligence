"""End-to-end training workflow on synthetic data: artifacts, bundles,
serving parity, reproducibility, point-in-time checks and the feature cache key."""

from __future__ import annotations

import json
import shutil

import pandas as pd
import pytest

import creditrisk_ml.data as data_module
from creditrisk_ml.bundle import load_bundle
from creditrisk_ml.config import PipelineConfig
from creditrisk_ml.data import build_feature_matrix, cache_key_path, data_fingerprint, point_in_time_report
from creditrisk_ml.exceptions import DataQualityError
from creditrisk_ml.training import EXPECTED_ARTIFACTS, missing_artifacts, run_training
from tests.conftest import INJECTED_DECISION_VIOLATIONS


class TestRunOutputs:
    def test_every_expected_artifact_is_written(self, trained_run):
        config, results = trained_run
        assert missing_artifacts(config.output_dir, config.cache_path) == []
        assert results["missing_artifacts"] == []
        assert set(EXPECTED_ARTIFACTS) >= {"bundle_digests.json", "serving_parity.json"}

    def test_serving_parity_passes_on_every_holdout_row(self, trained_run):
        _, results = trained_run
        for name, report in results["serving_parity"].items():
            assert report["passed"], (name, report)
            assert report["rows"] == results["config"]["n_holdout"]
            assert report["feature_matrix_identical"]
            assert report["max_abs_pd_diff"] <= report["pd_tolerance"]
        assert results["serving_parity"]["scorecard"]["rows_raw_beyond_tolerance"] == 0

    def test_bundles_load_with_recorded_digests(self, trained_run):
        config, results = trained_run
        for model_id, entry in results["bundles"].items():
            loaded = load_bundle(config.output_dir / entry["path"], entry["manifest_sha256"])
            assert loaded.model_id == model_id

    def test_bundle_metadata_separates_metric_kinds(self, trained_run):
        config, results = trained_run
        entry = results["bundles"]["xgb-calibrated"]
        metadata = load_bundle(config.output_dir / entry["path"], entry["manifest_sha256"]).metadata
        metrics = metadata["metrics"]
        assert {
            "discrimination_raw_model",
            "calibrated_probability_quality",
            "uncalibrated_probability_quality",
            "ranking_at_review_capacity",
            "reference",
        } <= set(metrics)
        assert metadata["calibration"]["method"] in ("platt", "isotonic")
        assert metadata["training_data"]["data_fingerprint"] == data_fingerprint(config.data_dir)
        assert metadata["training_data"]["split"]["split_seed"] == config.split_seed
        assert metadata["training_config"]["estimator"]["n_estimators"] == 400

    def test_results_keep_the_existing_report(self, trained_run):
        _, results = trained_run
        for key in (
            "scorecard",
            "boosting",
            "calibration",
            "agreement",
            "capacity_analysis",
            "capacity_analysis_scorecard",
            "impact_simulation",
            "example_explanation",
        ):
            assert key in results, key
        assert results["example_explanation"]["reason_codes"]["source"] == "deterministic"

    def test_bundles_are_immutable(self, trained_run):
        config, _ = trained_run
        with pytest.raises(FileExistsError, match="immutable"):
            run_training(config)


def test_training_is_reproducible(synthetic_data_dir, tmp_path):
    """Two runs with the same data and configuration export identical models,
    calibrators, contracts and metrics."""
    outputs = []
    for name in ("first", "second"):
        config = PipelineConfig(synthetic_data_dir, tmp_path / name, sample=700, check_point_in_time=False)
        outputs.append((config, run_training(config)))
    (c1, r1), (c2, r2) = outputs
    for model_id, entry in r1["bundles"].items():
        b1, b2 = c1.output_dir / entry["path"], c2.output_dir / r2["bundles"][model_id]["path"]
        for name in ("feature_contract.json", "calibration/calibrator.json"):
            assert (b1 / name).read_bytes() == (b2 / name).read_bytes(), (model_id, name)
        model_file = "model/scorecard.json" if model_id.startswith("scorecard") else "model/xgboost.json"
        assert (b1 / model_file).read_bytes() == (b2 / model_file).read_bytes()
        m1 = json.loads((b1 / "metadata.json").read_text())["metrics"]
        m2 = json.loads((b2 / "metadata.json").read_text())["metrics"]
        assert m1 == m2
    for key in ("cv_fold_aucs", "valid_auc"):
        assert r1["scorecard"][key] == r2["scorecard"][key]
        assert r1["boosting"][key] == r2["boosting"][key]


class TestPointInTime:
    def test_injected_violations_are_counted(self, synthetic_data_dir):
        report = point_in_time_report(synthetic_data_dir)
        decision = report["tables"]["previous_application.csv"]["DAYS_DECISION"]
        assert decision["after_application"] == INJECTED_DECISION_VIOLATIONS
        assert report["tables"]["bureau_balance.csv"]["MONTHS_BALANCE"]["after_application"] == 0
        # contractual future dates are reported, not counted as violations
        enddate = report["tables"]["bureau.csv"]["DAYS_CREDIT_ENDDATE"]
        assert enddate["rule"] == "contractual" and enddate["after_application"] > 0

    def test_threshold_fails_the_check(self, synthetic_data_dir):
        with pytest.raises(DataQualityError):
            point_in_time_report(synthetic_data_dir, max_violation_rate=0.0)

    def test_report_is_in_the_run_results(self, trained_run):
        _, results = trained_run
        assert results["point_in_time"]["previous_application.csv"]["DAYS_DECISION"]["after_application"] == (
            INJECTED_DECISION_VIOLATIONS
        )


class TestFeatureCacheKey:
    def test_cache_is_reused_only_for_the_same_data_and_code(self, synthetic_data_dir, tmp_path, monkeypatch):
        data = tmp_path / "data"
        shutil.copytree(synthetic_data_dir, data)
        config = PipelineConfig(data, tmp_path / "out", use_cache=True)
        first = build_feature_matrix(config)
        assert cache_key_path(config.cache_path).exists()

        reads = []
        real_read = data_module.read_table
        monkeypatch.setattr(data_module, "read_table", lambda *a, **k: reads.append(a) or real_read(*a, **k))
        pd.testing.assert_frame_equal(build_feature_matrix(config), first)
        assert reads == []  # served from cache

        app = pd.read_csv(data / "application_train.csv")
        app.loc[0, "AMT_INCOME_TOTAL"] += 1.0
        app.to_csv(data / "application_train.csv", index=False)
        build_feature_matrix(config)
        assert reads  # data changed: cache ignored and rebuilt

    def test_cache_ignored_when_feature_definitions_change(self, synthetic_data_dir, tmp_path, monkeypatch):
        config = PipelineConfig(synthetic_data_dir, tmp_path / "out", use_cache=True)
        build_feature_matrix(config)
        monkeypatch.setattr(data_module, "FEATURE_DEFINITIONS_VERSION", "9.9.9")
        reads = []
        real_read = data_module.read_table
        monkeypatch.setattr(data_module, "read_table", lambda *a, **k: reads.append(a) or real_read(*a, **k))
        build_feature_matrix(config)
        assert reads
