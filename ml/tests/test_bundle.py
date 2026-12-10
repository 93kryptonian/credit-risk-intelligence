"""Bundle export, integrity verification and loading."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

import creditrisk_ml.bundle as bundle_module
from creditrisk_ml.bundle import (
    MANIFEST_FILE,
    ScorecardRuntime,
    XGBoostRuntime,
    export_bundle,
    load_bundle,
    runtime_environment,
)
from creditrisk_ml.exceptions import (
    BundleFormatError,
    BundleIntegrityError,
    EnvironmentMismatchError,
    UnsupportedBundleVersionError,
)


@pytest.fixture(scope="module")
def digests(trained_run):
    config, _ = trained_run
    return json.loads((config.output_dir / "bundle_digests.json").read_text())


def copy_bundle(trained_run, digests, tmp_path, model_id):
    config, _ = trained_run
    source = config.output_dir / digests[model_id]["path"]
    target = tmp_path / model_id
    shutil.copytree(source, target)
    return target, digests[model_id]["manifest_sha256"]


def reseal(directory: Path, mutate_manifest=None) -> str:
    """Rewrite the manifest so it matches the files on disk, as a writer of a
    consistent bundle would, and return its digest. Used to reach the checks
    that come after the integrity check."""
    manifest = json.loads((directory / MANIFEST_FILE).read_text())
    entries = []
    for item in sorted(directory.rglob("*")):
        name = item.relative_to(directory).as_posix()
        if item.is_file() and name != MANIFEST_FILE:
            content = item.read_bytes()
            entries.append(
                {"path": name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            )
    manifest["files"] = entries
    if mutate_manifest:
        mutate_manifest(manifest)
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    (directory / MANIFEST_FILE).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def edit_json(path: Path, change) -> None:
    payload = json.loads(path.read_text())
    change(payload)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


class TestValidBundles:
    @pytest.mark.parametrize(
        "model_id, family",
        [
            ("scorecard-calibrated", "woe_logistic_scorecard"),
            ("xgb-calibrated", "xgboost"),
        ],
    )
    def test_loads_with_identity_contract_and_metadata(self, trained_run, digests, model_id, family):
        config, _ = trained_run
        loaded = load_bundle(
            config.output_dir / digests[model_id]["path"], digests[model_id]["manifest_sha256"]
        )
        assert (loaded.model_id, loaded.model_version, loaded.model_family) == (model_id, "1.0.0", family)
        assert loaded.contract.version == loaded.metadata["feature_contract_version"]
        for key in (
            "training_data",
            "training_config",
            "metrics",
            "calibration",
            "environment",
            "created_at",
            "artifact_format_version",
            "code_version",
        ):
            assert key in loaded.metadata
        assert loaded.metadata["training_data"]["data_fingerprint"]["sha256"]

    def test_bundle_contains_no_pickled_artifacts(self, trained_run, digests):
        config, _ = trained_run
        for entry in digests.values():
            for item in (config.output_dir / entry["path"]).rglob("*"):
                if item.is_file():
                    assert item.suffix in (".json", ".csv"), item

    def test_export_refuses_existing_directory(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        loaded = load_bundle(target, digests["scorecard-calibrated"]["manifest_sha256"])
        with pytest.raises(BundleFormatError, match="immutable"):
            export_bundle(
                target,
                model_id="scorecard-calibrated",
                model_version="1.0.0",
                model_family="woe_logistic_scorecard",
                model_payload=b"{}",
                calibrator=loaded.calibrator,
                contract=loaded.contract,
                training_data={},
                training_config={},
                metrics={},
                calibration={},
            )


class TestIntegrity:
    def test_wrong_expected_digest(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        with pytest.raises(BundleIntegrityError, match="trusted digest"):
            load_bundle(target, "0" * 64)

    def test_malformed_expected_digest(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        with pytest.raises(BundleIntegrityError, match="64-character"):
            load_bundle(target, "abc")

    def test_modified_model_artifact(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        edit_json(target / "model/scorecard.json", lambda p: p.update(base_score=p["base_score"] + 1))
        with pytest.raises(BundleIntegrityError, match="artifact modified: model/scorecard.json"):
            load_bundle(target, digest)

    def test_modified_xgboost_model_is_rejected_before_deserialisation(
        self, trained_run, digests, tmp_path, monkeypatch
    ):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "xgb-calibrated")
        path = target / "model/xgboost.json"
        content = bytearray(path.read_bytes())
        content[-10] = ord(" ") if content[-10] != ord(" ") else ord("\t")
        path.write_bytes(bytes(content))

        def must_not_run(*args, **kwargs):
            raise AssertionError("model deserialised before integrity verification")

        monkeypatch.setattr(XGBoostRuntime, "__init__", must_not_run)
        with pytest.raises(BundleIntegrityError, match="artifact modified"):
            load_bundle(target, digest)

    def test_modified_calibrator(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "xgb-calibrated")
        edit_json(target / "calibration/calibrator.json", lambda p: p.update(method="isotonic"))
        with pytest.raises(BundleIntegrityError):
            load_bundle(target, digest)

    def test_manifest_resealed_after_tampering_fails_the_trusted_digest(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        edit_json(target / "model/scorecard.json", lambda p: p.update(intercept=0.0))
        reseal(target)  # attacker recomputes every hash inside the bundle
        with pytest.raises(BundleIntegrityError, match="trusted digest"):
            load_bundle(target, digest)

    def test_missing_artifact(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        (target / "calibration/calibrator.json").unlink()
        with pytest.raises(BundleIntegrityError, match="missing artifact"):
            load_bundle(target, digest)

    def test_missing_manifest(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        (target / MANIFEST_FILE).unlink()
        with pytest.raises(BundleIntegrityError):
            load_bundle(target, digest)

    def test_unlisted_extra_file(self, trained_run, digests, tmp_path):
        target, digest = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        (target / "model" / "payload.pkl").write_bytes(b"not listed")
        with pytest.raises(BundleIntegrityError, match="not listed"):
            load_bundle(target, digest)

    def test_missing_directory(self, tmp_path):
        with pytest.raises(BundleIntegrityError, match="not found"):
            load_bundle(tmp_path / "absent", "0" * 64)


class TestPathsAndFormat:
    @pytest.mark.parametrize(
        "bad_path",
        [
            "../outside.json",
            "/etc/passwd",
            "model/../metadata.json",
            "model\\scorecard.json",
            "",
            "./metadata.json",
        ],
    )
    def test_unsafe_manifest_paths(self, trained_run, digests, tmp_path, bad_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        digest = reseal(
            target, lambda m: m["files"].append({"path": bad_path, "bytes": 0, "sha256": "0" * 64})
        )
        with pytest.raises(BundleFormatError):
            load_bundle(target, digest)

    def test_symbolic_link_rejected(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        outside = tmp_path / "outside.csv"
        outside.write_text("x")
        (target / "scorecard_points.csv").unlink()
        (target / "scorecard_points.csv").symlink_to(outside)
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match="symbolic link"):
            load_bundle(target, digest)

    def test_unsupported_format_version(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        digest = reseal(target, lambda m: m.update(format_version=2))
        with pytest.raises(UnsupportedBundleVersionError):
            load_bundle(target, digest)

    @pytest.mark.parametrize(
        "change, message",
        [
            (lambda m: m.pop("model_family"), "lacks"),
            (lambda m: m.update(model_family="random_forest"), "model family"),
            (lambda m: m.update(model_version="1.0"), "model_version"),
            (lambda m: m.update(model_id="Other Model"), "model_id"),
            (lambda m: m.update(created_at="yesterday"), "created_at"),
            (lambda m: m.update(feature_contract_version="9.9.9"), "contract version"),
            (lambda m: m.update(environment="unknown"), "environment"),
        ],
    )
    def test_invalid_metadata(self, trained_run, digests, tmp_path, change, message):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        edit_json(target / "metadata.json", change)
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match=message):
            load_bundle(target, digest)

    def test_manifest_and_metadata_identity_must_agree(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        digest = reseal(target, lambda m: m.update(model_version="2.0.0"))
        with pytest.raises(BundleFormatError, match="disagree"):
            load_bundle(target, digest)

    def test_non_standard_json_constant(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        path = target / "model/scorecard.json"
        path.write_text(path.read_text().replace('"intercept": ', '"intercept": NaN, "x": ', 1))
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match="not valid JSON"):
            load_bundle(target, digest)

    def test_contract_exposing_the_target_is_rejected(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")

        def add_target(contract):
            contract["inputs"].append(
                {
                    "name": "TARGET",
                    "dtype": "float32",
                    "nullable": True,
                    "source": "application",
                    "observed_min": 0,
                    "observed_max": 1,
                }
            )

        edit_json(target / "feature_contract.json", add_target)
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match="forbidden"):
            load_bundle(target, digest)

    def test_calibrator_must_fit_the_model_family(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        edit_json(target / "calibration/calibrator.json", lambda p: p.update(risk_input="logit_probability"))
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match="does not fit"):
            load_bundle(target, digest)

    def test_inconsistent_scorecard_bins(self, trained_run, digests, tmp_path):
        target, _ = copy_bundle(trained_run, digests, tmp_path, "scorecard-calibrated")
        edit_json(target / "model/scorecard.json", lambda p: p["features"][0]["points"].append(5))
        digest = reseal(target)
        with pytest.raises(BundleFormatError, match="inconsistent bins"):
            load_bundle(target, digest)


class TestEnvironment:
    def test_library_version_mismatch_is_refused(self, trained_run, digests):
        config, _ = trained_run
        entry = digests["xgb-calibrated"]
        current = runtime_environment()
        other = {**current, "libraries": {**current["libraries"], "xgboost": "3.0.0"}}
        with pytest.raises(EnvironmentMismatchError, match="xgboost"):
            load_bundle(config.output_dir / entry["path"], entry["manifest_sha256"], runtime=lambda: other)

    def test_python_minor_mismatch_is_refused(self, trained_run, digests):
        config, _ = trained_run
        entry = digests["scorecard-calibrated"]
        other = {**runtime_environment(), "python": "3.12.1"}
        with pytest.raises(EnvironmentMismatchError, match="python"):
            load_bundle(config.output_dir / entry["path"], entry["manifest_sha256"], runtime=lambda: other)

    def test_inspection_without_runtime_check(self, trained_run, digests):
        config, _ = trained_run
        entry = digests["xgb-calibrated"]
        other = {**runtime_environment(), "libraries": {"numpy": "0", "pandas": "0", "xgboost": "0"}}
        loaded = load_bundle(
            config.output_dir / entry["path"],
            entry["manifest_sha256"],
            check_runtime=False,
            runtime=lambda: other,
        )
        assert loaded.model_id == "xgb-calibrated"


def test_scorecard_runtime_round_trips_through_json(trained_run, digests):
    config, _ = trained_run
    entry = digests["scorecard-calibrated"]
    loaded = load_bundle(config.output_dir / entry["path"], entry["manifest_sha256"])
    again = ScorecardRuntime.from_dict(json.loads(json.dumps(loaded.model.to_dict())))
    assert again == loaded.model


def test_supported_versions_are_explicit():
    assert bundle_module.SUPPORTED_FORMAT_VERSIONS == frozenset({bundle_module.BUNDLE_FORMAT_VERSION})
