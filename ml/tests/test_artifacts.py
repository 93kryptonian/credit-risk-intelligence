"""Tests for the run-completeness check in creditrisk_ml.training."""

from creditrisk_ml.training import EXPECTED_ARTIFACTS, missing_artifacts


def test_empty_directory_reports_every_expected_artifact(tmp_path):
    assert missing_artifacts(tmp_path) == list(EXPECTED_ARTIFACTS)


def test_complete_directory_reports_nothing_missing(tmp_path):
    for name in EXPECTED_ARTIFACTS:
        (tmp_path / name).write_text("x")
    assert missing_artifacts(tmp_path) == []


def test_missing_shap_output_is_named(tmp_path):
    for name in EXPECTED_ARTIFACTS:
        if name != "shap_importance.csv":
            (tmp_path / name).write_text("x")
    assert missing_artifacts(tmp_path) == ["shap_importance.csv"]


def test_absent_feature_cache_is_reported(tmp_path):
    for name in EXPECTED_ARTIFACTS:
        (tmp_path / name).write_text("x")
    assert missing_artifacts(tmp_path, tmp_path / "features_full.parquet") == [
        "features_full.parquet"
    ]
