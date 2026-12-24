"""Versioned model bundles: export, integrity verification and loading.

Layout of one bundle (one model version, immutable once written)::

    <bundle>/
      manifest.json            format version, model id/version, sha256 + size of every other file
      metadata.json            identity, training data, config, metrics, calibration, environment
      feature_contract.json    see creditrisk_ml.contract
      model/scorecard.json     (scorecard)  bins, WOE, points, coefficients
      model/xgboost.json       (XGBoost)    native XGBoost JSON model
      calibration/calibrator.json
      scorecard_points.csv     (scorecard)  the published, hand-checkable points table

Every artifact is JSON or CSV. Nothing in a bundle is pickled, so loading a
bundle never executes code stored in it.

Integrity (see docs/ml/model-bundle.md for the threat model):

1. The caller supplies the expected SHA-256 of ``manifest.json``. It comes
   from outside the bundle (the training run's output, later the model
   registry). The manifest is checked against it first.
2. Manifest structure, format version and every listed path are validated:
   relative, normalised, inside the bundle, no symbolic links.
3. Every file in the bundle directory must be listed, and every listed file
   must exist with the recorded size and SHA-256.
4. Only after all of that are the files parsed, from the same bytes that were
   hashed (no second read between check and use).
5. Library versions recorded at export must match the runtime.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import platform
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from creditrisk_ml.calibration import PD_FLOOR, Calibrator
from creditrisk_ml.contract import FeatureContract
from creditrisk_ml.exceptions import (
    BundleFormatError,
    BundleIntegrityError,
    EnvironmentMismatchError,
    UnsupportedBundleVersionError,
)

BUNDLE_FORMAT_VERSION = 1
SUPPORTED_FORMAT_VERSIONS = frozenset({1})

MANIFEST_FILE = "manifest.json"
METADATA_FILE = "metadata.json"
CONTRACT_FILE = "feature_contract.json"
CALIBRATOR_FILE = "calibration/calibrator.json"
SCORECARD_FILE = "model/scorecard.json"
XGBOOST_FILE = "model/xgboost.json"
SCORECARD_TABLE_FILE = "scorecard_points.csv"

FAMILY_SCORECARD = "woe_logistic_scorecard"
FAMILY_XGBOOST = "xgboost"
MODEL_FILES = {FAMILY_SCORECARD: SCORECARD_FILE, FAMILY_XGBOOST: XGBOOST_FILE}

#: Libraries whose versions must match at load time: they execute inference.
RUNTIME_LIBRARIES = ("numpy", "pandas", "xgboost")
#: Libraries recorded for traceability only.
RECORDED_LIBRARIES = RUNTIME_LIBRARIES + ("scikit-learn", "scipy")

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_REQUIRED_METADATA = (
    "model_id",
    "model_version",
    "model_family",
    "created_at",
    "feature_contract_version",
    "artifact_format_version",
    "training_data",
    "training_config",
    "metrics",
    "calibration",
    "environment",
)


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


def runtime_environment() -> Dict[str, object]:
    """Python and library versions of the running interpreter."""
    from importlib.metadata import PackageNotFoundError, version

    libraries: Dict[str, Optional[str]] = {}
    for name in RECORDED_LIBRARIES:
        try:
            libraries[name] = version(name)
        except PackageNotFoundError:  # pragma: no cover - all are dependencies
            libraries[name] = None
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "libraries": libraries,
    }


def _python_minor(full: object) -> str:
    return ".".join(str(full).split(".")[:2])


def check_environment(recorded: Mapping[str, object], runtime: Optional[Mapping[str, object]] = None) -> None:
    """Raise :class:`EnvironmentMismatchError` if the Python minor version or a
    runtime library differs from what the bundle recorded."""
    runtime = runtime or runtime_environment()
    mismatches: Dict[str, Dict[str, Optional[str]]] = {}
    if _python_minor(recorded.get("python")) != _python_minor(runtime.get("python")):
        mismatches["python"] = {"bundle": str(recorded.get("python")), "runtime": str(runtime.get("python"))}
    rec_libs = recorded.get("libraries") or {}
    run_libs = runtime.get("libraries") or {}
    for name in RUNTIME_LIBRARIES:
        if rec_libs.get(name) != run_libs.get(name):  # type: ignore[union-attr]
            mismatches[name] = {"bundle": rec_libs.get(name), "runtime": run_libs.get(name)}  # type: ignore[union-attr]
    if mismatches:
        raise EnvironmentMismatchError(mismatches)


# --------------------------------------------------------------------------- #
# Runtime models (built only from verified JSON)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CalibratorRuntime:
    """Serving form of :class:`creditrisk_ml.calibration.Calibrator`."""

    method: str
    risk_input: str  # "negative_scorecard_points" or "logit_probability"
    params: Mapping[str, object]

    def to_dict(self) -> Dict[str, object]:
        return {"method": self.method, "risk_input": self.risk_input, "pd_floor": PD_FLOOR, **self.params}

    @classmethod
    def from_calibrator(cls, calibrator: Calibrator, risk_input: str) -> "CalibratorRuntime":
        if calibrator.method == "platt":
            params: Dict[str, object] = {
                "mean": calibrator.mean_,
                "std": calibrator.std_,
                "coef": calibrator.coef_,
                "intercept": calibrator.intercept_,
            }
        else:
            iso = calibrator.iso_
            params = {
                "x_thresholds": [float(v) for v in iso.X_thresholds_],
                "y_thresholds": [float(v) for v in iso.y_thresholds_],
            }
        return cls(method=calibrator.method, risk_input=risk_input, params=params)

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "CalibratorRuntime":
        method = payload.get("method")
        risk_input = payload.get("risk_input")
        if risk_input not in ("negative_scorecard_points", "logit_probability"):
            raise BundleFormatError(f"unknown calibrator risk input {risk_input!r}")
        if payload.get("pd_floor") != PD_FLOOR:
            raise BundleFormatError("calibrator PD floor differs from this package's")
        if method == "platt":
            keys = ("mean", "std", "coef", "intercept")
            params = {k: payload.get(k) for k in keys}
            if not all(isinstance(params[k], (int, float)) and np.isfinite(params[k]) for k in keys):
                raise BundleFormatError("Platt calibrator parameters must be finite numbers")
            if params["std"] == 0:
                raise BundleFormatError("Platt calibrator std must be non-zero")
        elif method == "isotonic":
            x = payload.get("x_thresholds")
            y = payload.get("y_thresholds")
            if not isinstance(x, list) or not isinstance(y, list) or len(x) != len(y) or len(x) < 2:
                raise BundleFormatError("isotonic thresholds must be two lists of equal length >= 2")
            if np.any(np.diff(np.asarray(x, dtype=np.float64)) < 0):
                raise BundleFormatError("isotonic x thresholds must be non-decreasing")
            params = {"x_thresholds": x, "y_thresholds": y}
        else:
            raise BundleFormatError(f"unknown calibration method {method!r}")
        return cls(method=str(method), risk_input=str(risk_input), params=params)

    def predict(self, risk: np.ndarray) -> np.ndarray:
        """Same arithmetic as ``Calibrator.predict``."""
        risk = np.asarray(risk, dtype=np.float64)
        if self.method == "platt":
            p = self.params
            z = float(p["coef"]) * (risk - float(p["mean"])) / float(p["std"]) + float(p["intercept"])
            pd_values = 1.0 / (1.0 + np.exp(-z))
        else:
            x = np.asarray(self.params["x_thresholds"], dtype=np.float64)
            y = np.asarray(self.params["y_thresholds"], dtype=np.float64)
            pd_values = np.interp(np.clip(risk, x[0], x[-1]), x, y)
        return np.clip(pd_values, PD_FLOOR, 1.0 - PD_FLOOR)


@dataclass(frozen=True)
class ScorecardRuntime:
    """WOE + logistic scorecard rebuilt from JSON. Bin assignment, WOE values,
    rounding and missing-value handling follow ``WOETransformer.transform`` and
    ``scorecard_total_points`` exactly."""

    features: Tuple[Mapping[str, object], ...]
    intercept: float
    base_score: int

    @classmethod
    def from_pipeline(cls, pipeline, base_points: int, base_odds: float, pdo: float) -> "ScorecardRuntime":
        from creditrisk_ml.woe import scorecard_base_score

        woe = pipeline.named_steps["woe"]
        model = pipeline.named_steps["model"]
        factor = pdo / np.log(2)
        coefficients = dict(zip(woe.get_feature_names_out(), model.coef_[0]))
        features = []
        for name in woe.feature_names_in_:
            beta = float(coefficients.get(f"{name}_WOE", 0.0))
            definitions = woe.bins_[name]
            value_bins = [b for b in definitions if not b.is_missing]
            missing_bin = next((b for b in definitions if b.is_missing), None)
            features.append(
                {
                    "name": str(name),
                    "coefficient": beta,
                    "edges": [float(b.upper) for b in value_bins[:-1]],
                    "labels": [b.label for b in value_bins],
                    "woe": [float(b.woe) for b in value_bins],
                    "points": [int(round(-factor * beta * b.woe)) for b in value_bins],
                    "missing_woe": float(missing_bin.woe) if missing_bin else 0.0,
                    "missing_points": int(round(-factor * beta * missing_bin.woe)) if missing_bin else 0,
                    "has_missing_bin": missing_bin is not None,
                }
            )
        return cls(
            features=tuple(features),
            intercept=float(model.intercept_[0]),
            base_score=scorecard_base_score(pipeline, base_points, base_odds, pdo),
        )

    def to_dict(self) -> Dict[str, object]:
        return {"features": list(self.features), "intercept": self.intercept, "base_score": self.base_score}

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "ScorecardRuntime":
        try:
            features = tuple(payload["features"])  # type: ignore[arg-type]
            intercept = float(payload["intercept"])  # type: ignore[arg-type]
            base_score = int(payload["base_score"])  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError) as exc:
            raise BundleFormatError(f"malformed scorecard model: {exc}") from exc
        if not features:
            raise BundleFormatError("scorecard has no features")
        for feature in features:
            n = len(feature.get("woe", []))
            if n < 1 or len(feature.get("points", [])) != n or len(feature.get("edges", [])) != n - 1:
                raise BundleFormatError(f"scorecard feature {feature.get('name')!r} has inconsistent bins")
            if np.any(np.diff(np.asarray(feature["edges"], dtype=np.float64)) <= 0):
                raise BundleFormatError(f"scorecard feature {feature.get('name')!r} edges not increasing")
        return cls(features=features, intercept=intercept, base_score=base_score)

    @property
    def feature_names(self) -> List[str]:
        return [str(f["name"]) for f in self.features]

    def feature_points(self, X: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
        """Integer points and bin index of every scorecard feature, per row.

        Returns ``(points, bins)``, both of shape ``(n_rows, n_features)`` in
        :attr:`feature_names` order. ``bins`` is the value-bin index, or -1 for
        the missing-value bin. :meth:`points` is the base score plus the row
        sum of ``points``, so a score and its breakdown share one calculation.
        """
        n_rows, n_features = len(X), len(self.features)
        points = np.zeros((n_rows, n_features), dtype=np.float64)
        bins = np.full((n_rows, n_features), -1, dtype=np.int64)
        for j, feature in enumerate(self.features):
            values = X[feature["name"]].to_numpy(dtype=np.float64)
            bin_points = np.asarray(feature["points"], dtype=np.float64)
            column = np.full(n_rows, float(feature["missing_points"]))
            observed = ~np.isnan(values)
            if observed.any():
                codes = np.clip(
                    np.digitize(
                        values[observed], np.asarray(feature["edges"], dtype=np.float64), right=False
                    ),
                    0,
                    len(bin_points) - 1,
                )
                column[observed] = bin_points[codes]
                bins[observed, j] = codes
            points[:, j] = column
        return points, bins

    def points(self, X: pd.DataFrame) -> np.ndarray:
        """Official integer score: base score + the integer points of each bin."""
        feature_points, _ = self.feature_points(X)
        total = np.full(len(X), float(self.base_score), dtype=np.float64)
        for j in range(feature_points.shape[1]):  # same summation order as before
            total += feature_points[:, j]
        return total


class XGBoostRuntime:
    """XGBoost booster loaded from verified native-JSON bytes."""

    def __init__(self, model_bytes: bytes, feature_names: List[str]) -> None:
        import xgboost as xgb

        booster = xgb.Booster()
        try:
            booster.load_model(bytearray(model_bytes))
        except xgb.core.XGBoostError as exc:
            raise BundleFormatError(f"XGBoost model could not be loaded: {exc}") from exc
        if list(booster.feature_names or []) != list(feature_names):
            raise BundleFormatError("XGBoost feature names differ from the feature contract")
        self._booster = booster
        self.feature_names = list(feature_names)

    def raw_probability(self, X: pd.DataFrame) -> np.ndarray:
        """Uncalibrated probability, as ``XGBClassifier.predict_proba(X)[:, 1]``."""
        # XGBClassifier.predict_proba uses the booster's in-place prediction on
        # the DataFrame, over all trees (no early stopping); so does this.
        values = self._booster.inplace_predict(
            X[self.feature_names], predict_type="value", missing=np.nan, validate_features=True
        )
        return np.asarray(values, dtype=np.float64)


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def _json_bytes(payload: object) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _json_safe(value: object) -> object:
    """Replace NaN/inf with None and numpy scalars with Python ones."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, np.bool_):
        return bool(value)
    return value


@dataclass(frozen=True)
class ExportedBundle:
    path: Path
    model_id: str
    model_version: str
    manifest_sha256: str


def export_bundle(
    directory: Path,
    *,
    model_id: str,
    model_version: str,
    model_family: str,
    model_payload: bytes,
    calibrator: CalibratorRuntime,
    contract: FeatureContract,
    training_data: Mapping[str, object],
    training_config: Mapping[str, object],
    metrics: Mapping[str, object],
    calibration: Mapping[str, object],
    extra_files: Optional[Mapping[str, bytes]] = None,
    created_at: Optional[str] = None,
    code_version: Optional[Mapping[str, object]] = None,
) -> ExportedBundle:
    """Write an immutable bundle directory and return its manifest digest.

    ``model_payload`` is the serialised model: ``ScorecardRuntime.to_dict()``
    JSON for the scorecard, native XGBoost JSON for XGBoost. The directory must
    not exist yet.
    """
    directory = Path(directory)
    if model_family not in MODEL_FILES:
        raise BundleFormatError(f"unknown model family {model_family!r}")
    if not _MODEL_ID.match(model_id) or not _SEMVER.match(model_version):
        raise BundleFormatError("model_id must be lowercase kebab-case and model_version MAJOR.MINOR.PATCH")
    if directory.exists():
        raise BundleFormatError(f"bundle directory already exists (bundles are immutable): {directory}")

    metadata = _json_safe(
        {
            "model_id": model_id,
            "model_version": model_version,
            "model_family": model_family,
            "created_at": created_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "feature_contract_version": contract.version,
            "artifact_format_version": BUNDLE_FORMAT_VERSION,
            "training_data": dict(training_data),
            "training_config": dict(training_config),
            "metrics": dict(metrics),
            "calibration": dict(calibration),
            "environment": runtime_environment(),
            "code_version": dict(code_version or {}),
        }
    )
    files: Dict[str, bytes] = {
        METADATA_FILE: _json_bytes(metadata),
        CONTRACT_FILE: _json_bytes(contract.to_dict()),
        CALIBRATOR_FILE: _json_bytes(calibrator.to_dict()),
        MODEL_FILES[model_family]: model_payload,
    }
    for name, content in (extra_files or {}).items():
        _check_relative_path(name)
        files[name] = content

    directory.mkdir(parents=True)
    entries = []
    for name in sorted(files):
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files[name])
        entries.append(
            {"path": name, "bytes": len(files[name]), "sha256": hashlib.sha256(files[name]).hexdigest()}
        )
    manifest = _json_bytes(
        {
            "format_version": BUNDLE_FORMAT_VERSION,
            "model_id": model_id,
            "model_version": model_version,
            "files": entries,
        }
    )
    (directory / MANIFEST_FILE).write_bytes(manifest)
    return ExportedBundle(directory, model_id, model_version, hashlib.sha256(manifest).hexdigest())


# --------------------------------------------------------------------------- #
# Load
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ModelBundle:
    """A verified, loaded bundle. Use :class:`creditrisk_ml.inference.PDScorer`
    to score with it."""

    path: Path
    manifest_sha256: str
    model_id: str
    model_version: str
    model_family: str
    metadata: Mapping[str, object]
    contract: FeatureContract
    calibrator: CalibratorRuntime
    model: object  # ScorecardRuntime or XGBoostRuntime


def _check_relative_path(name: object) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise BundleFormatError(f"invalid artifact path {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts) or str(path) != name:
        raise BundleFormatError(f"unsafe artifact path {name!r}")
    if name == MANIFEST_FILE:
        raise BundleFormatError("the manifest cannot list itself")
    return path


def _read_regular_file(root: Path, name: str) -> bytes:
    """Read a bundle file, refusing symbolic links anywhere under the root."""
    current = root
    for part in PurePosixPath(name).parts:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError as exc:
            raise BundleIntegrityError(f"missing artifact: {name}") from exc
        if stat.S_ISLNK(mode):
            raise BundleFormatError(f"symbolic link in bundle: {name}")
    if not stat.S_ISREG(current.lstat().st_mode):
        raise BundleFormatError(f"not a regular file: {name}")
    return current.read_bytes()


def _parse_json(name: str, content: bytes) -> object:
    try:
        return json.loads(content.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise BundleFormatError(f"{name} is not valid JSON: {exc}") from exc


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token}")


def _validate_metadata(metadata: object, manifest: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(metadata, dict):
        raise BundleFormatError("metadata.json must be an object")
    missing = [key for key in _REQUIRED_METADATA if key not in metadata]
    if missing:
        raise BundleFormatError(f"metadata.json lacks {missing}")
    if metadata["model_family"] not in MODEL_FILES:
        raise BundleFormatError(f"unsupported model family {metadata['model_family']!r}")
    if not isinstance(metadata["model_id"], str) or not _MODEL_ID.match(metadata["model_id"]):
        raise BundleFormatError("invalid model_id")
    if not isinstance(metadata["model_version"], str) or not _SEMVER.match(metadata["model_version"]):
        raise BundleFormatError("invalid model_version")
    if (metadata["model_id"], metadata["model_version"]) != (
        manifest.get("model_id"),
        manifest.get("model_version"),
    ):
        raise BundleFormatError("manifest and metadata disagree on model identity")
    if metadata["artifact_format_version"] != manifest.get("format_version"):
        raise BundleFormatError("manifest and metadata disagree on the format version")
    try:
        datetime.fromisoformat(str(metadata["created_at"]))
    except ValueError as exc:
        raise BundleFormatError("created_at is not an ISO-8601 timestamp") from exc
    environment = metadata["environment"]
    if not isinstance(environment, dict) or not isinstance(environment.get("libraries"), dict):
        raise BundleFormatError("metadata environment is malformed")
    return metadata


def load_bundle(
    path: Path,
    expected_manifest_sha256: str,
    *,
    check_runtime: bool = True,
    runtime: Optional[Callable[[], Mapping[str, object]]] = None,
) -> ModelBundle:
    """Verify and load a bundle. See the module docstring for the checks.

    ``expected_manifest_sha256`` must come from a source the bundle's writer
    cannot silently change together with the bundle (registry, deployment
    configuration). ``check_runtime=False`` skips only the library-version
    check, for inspecting a bundle; never use it to serve predictions.
    """
    root = Path(path)
    if not root.is_dir() or root.is_symlink():
        raise BundleIntegrityError(f"bundle directory not found: {root}")
    if not isinstance(expected_manifest_sha256, str) or not _SHA256.match(expected_manifest_sha256):
        raise BundleIntegrityError("expected manifest digest must be a 64-character lowercase hex SHA-256")

    manifest_bytes = _read_regular_file(root, MANIFEST_FILE)
    actual = hashlib.sha256(manifest_bytes).hexdigest()
    if not hmac.compare_digest(actual, expected_manifest_sha256):
        raise BundleIntegrityError("manifest digest does not match the trusted digest")
    manifest = _parse_json(MANIFEST_FILE, manifest_bytes)
    if not isinstance(manifest, dict):
        raise BundleFormatError("manifest.json must be an object")
    if manifest.get("format_version") not in SUPPORTED_FORMAT_VERSIONS:
        raise UnsupportedBundleVersionError(
            f"bundle format {manifest.get('format_version')!r} is not supported "
            f"(supported: {sorted(SUPPORTED_FORMAT_VERSIONS)})"
        )
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise BundleFormatError("manifest lists no files")

    listed: Dict[str, Tuple[int, str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise BundleFormatError("manifest file entries must be objects")
        name = entry.get("path")
        _check_relative_path(name)
        size, digest = entry.get("bytes"), entry.get("sha256")
        if not isinstance(size, int) or size < 0 or not isinstance(digest, str) or not _SHA256.match(digest):
            raise BundleFormatError(f"manifest entry for {name!r} is malformed")
        if name in listed:
            raise BundleFormatError(f"manifest lists {name!r} twice")
        listed[str(name)] = (size, digest)

    present = set()
    for item in root.rglob("*"):
        if item.is_symlink():
            raise BundleFormatError(f"symbolic link in bundle: {item.relative_to(root)}")
        if item.is_file():
            present.add(item.relative_to(root).as_posix())
    unexpected = sorted(present - set(listed) - {MANIFEST_FILE})
    if unexpected:
        raise BundleIntegrityError(f"files not listed in the manifest: {unexpected}")

    contents: Dict[str, bytes] = {}
    for name, (size, digest) in sorted(listed.items()):
        content = _read_regular_file(root, name)
        if len(content) != size or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest):
            raise BundleIntegrityError(f"artifact modified: {name}")
        contents[name] = content

    # Everything below parses bytes that have just been verified.
    for required in (METADATA_FILE, CONTRACT_FILE, CALIBRATOR_FILE):
        if required not in contents:
            raise BundleIntegrityError(f"missing artifact: {required}")
    metadata = _validate_metadata(_parse_json(METADATA_FILE, contents[METADATA_FILE]), manifest)
    family = str(metadata["model_family"])
    model_file = MODEL_FILES[family]
    if model_file not in contents:
        raise BundleIntegrityError(f"missing artifact: {model_file}")

    if check_runtime:
        check_environment(metadata["environment"], runtime() if runtime else None)  # type: ignore[arg-type]

    try:
        contract = FeatureContract.from_dict(_parse_json(CONTRACT_FILE, contents[CONTRACT_FILE]))  # type: ignore[arg-type]
    except ValueError as exc:
        raise BundleFormatError(f"invalid feature contract: {exc}") from exc
    if contract.version != metadata["feature_contract_version"]:
        raise BundleFormatError("metadata and feature contract disagree on the contract version")
    calibrator_payload = _parse_json(CALIBRATOR_FILE, contents[CALIBRATOR_FILE])
    if not isinstance(calibrator_payload, dict):
        raise BundleFormatError("calibrator.json must be an object")
    calibrator = CalibratorRuntime.from_dict(calibrator_payload)

    model: object
    if family == FAMILY_SCORECARD:
        payload = _parse_json(model_file, contents[model_file])
        if not isinstance(payload, dict):
            raise BundleFormatError("scorecard.json must be an object")
        model = ScorecardRuntime.from_dict(payload)
        unknown = set(model.feature_names) - set(contract.model_feature_names)  # type: ignore[attr-defined]
        if unknown:
            raise BundleFormatError(f"scorecard uses features outside the contract: {sorted(unknown)}")
        expected_risk = "negative_scorecard_points"
    else:
        model = XGBoostRuntime(contents[model_file], contract.model_feature_names)
        expected_risk = "logit_probability"
    if calibrator.risk_input != expected_risk:
        raise BundleFormatError(f"calibrator risk input {calibrator.risk_input!r} does not fit {family}")

    return ModelBundle(
        path=root,
        manifest_sha256=actual,
        model_id=str(metadata["model_id"]),
        model_version=str(metadata["model_version"]),
        model_family=family,
        metadata=metadata,
        contract=contract,
        calibrator=calibrator,
        model=model,
    )


def scorecard_table_csv(table: pd.DataFrame) -> bytes:
    """The published points table as CSV bytes."""
    buffer = io.StringIO()
    table.to_csv(buffer, index=False)
    return buffer.getvalue().encode("utf-8")
