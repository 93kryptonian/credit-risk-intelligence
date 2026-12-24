"""Feature contract: what a model accepts, in what order and with which types.

A contract is built from the training frame by :func:`contract_from_training`
and shipped inside every model bundle as ``feature_contract.json``. Scoring
validates its input against the contract and then derives the model features
with the same functions as training (:func:`creditrisk_ml.features.derive_features`).

Validation behaviour (contract format 1):

* Every input field must be present as a column. A missing column is an error.
* Unknown columns are rejected, not ignored. Outcome columns (``TARGET``) get a
  dedicated leakage message.
* Non-nullable fields (never missing in training) must have a value in every row.
  Nullable fields may be null; the model handles missing values natively and
  the share of non-null inputs is reported as ``input_completeness``.
* Values must be numeric and finite. Integer fields must be whole numbers that
  fit the training dtype. Booleans and strings are rejected.
* Values outside the range observed in training are accepted and reported per
  row in ``out_of_range_features``; they are not errors.
* Categorical (string) fields are not model inputs in this contract version,
  so there are no category encodings and no unseen-category handling.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from creditrisk_ml.data import DAYS_EMPLOYED_SENTINEL, FEATURE_DEFINITIONS_VERSION
from creditrisk_ml.exceptions import InputValidationError
from creditrisk_ml.features import (
    DERIVED_FEATURES,
    EXCLUDED_FEATURES,
    HISTORY_PREFIXES,
    ID_COLUMN,
    TARGET_COLUMNS,
    derive_features,
)

CONTRACT_FORMAT_VERSION = 1

#: Raw dtype of DAYS_EMPLOYED before the sentinel fix turns it into a float.
_RAW_DTYPE_OVERRIDES = {"DAYS_EMPLOYED": "int32"}

_ALLOWED_DTYPES = {"int8", "int16", "int32", "int64", "float32", "float64"}
_MAX_REPORTED_ROWS = 10


@dataclass(frozen=True)
class InputField:
    """One raw input the scorer must receive."""

    name: str
    dtype: str
    nullable: bool
    source: str  # "application" or "history"
    observed_min: Optional[float]
    observed_max: Optional[float]


@dataclass(frozen=True)
class ModelFeature:
    """One column of the model matrix, in model order."""

    name: str
    dtype: str


@dataclass(frozen=True)
class ValidatedInput:
    """Typed input plus the per-row quality signals scoring reports."""

    frame: pd.DataFrame
    completeness: np.ndarray
    out_of_range: List[Tuple[str, ...]]


@dataclass(frozen=True)
class FeatureContract:
    """Versioned description of the scoring input and the model matrix."""

    version: str
    feature_definitions_version: str
    inputs: Tuple[InputField, ...]
    derived: Tuple[str, ...]
    model_features: Tuple[ModelFeature, ...]
    excluded: Tuple[str, ...]

    # -- views -----------------------------------------------------------

    @property
    def input_names(self) -> List[str]:
        return [field.name for field in self.inputs]

    @property
    def model_feature_names(self) -> List[str]:
        return [feature.name for feature in self.model_features]

    # -- serialisation -----------------------------------------------------

    def to_dict(self) -> Dict[str, object]:
        return {
            "format_version": CONTRACT_FORMAT_VERSION,
            "contract_version": self.version,
            "feature_definitions_version": self.feature_definitions_version,
            "inputs": [
                {
                    "name": f.name,
                    "dtype": f.dtype,
                    "nullable": f.nullable,
                    "source": f.source,
                    "observed_min": f.observed_min,
                    "observed_max": f.observed_max,
                }
                for f in self.inputs
            ],
            "derived": list(self.derived),
            "model_features": [{"name": m.name, "dtype": m.dtype} for m in self.model_features],
            "excluded": list(self.excluded),
            "rejected_as_leakage": list(TARGET_COLUMNS),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "FeatureContract":
        """Rebuild a contract, rejecting malformed content with ``ValueError``."""
        if payload.get("format_version") != CONTRACT_FORMAT_VERSION:
            raise ValueError(f"unsupported contract format {payload.get('format_version')!r}")
        try:
            inputs = tuple(
                InputField(
                    name=str(f["name"]),
                    dtype=str(f["dtype"]),
                    nullable=bool(f["nullable"]),
                    source=str(f["source"]),
                    observed_min=None if f["observed_min"] is None else float(f["observed_min"]),
                    observed_max=None if f["observed_max"] is None else float(f["observed_max"]),
                )
                for f in payload["inputs"]  # type: ignore[union-attr]
            )
            model_features = tuple(
                ModelFeature(name=str(m["name"]), dtype=str(m["dtype"]))
                for m in payload["model_features"]  # type: ignore[union-attr]
            )
            contract = cls(
                version=str(payload["contract_version"]),
                feature_definitions_version=str(payload["feature_definitions_version"]),
                inputs=inputs,
                derived=tuple(str(d) for d in payload["derived"]),  # type: ignore[union-attr]
                model_features=model_features,
                excluded=tuple(str(e) for e in payload["excluded"]),  # type: ignore[union-attr]
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"malformed feature contract: {exc}") from exc
        contract.check()
        return contract

    def check(self) -> None:
        """Internal consistency of the contract itself."""
        names = self.input_names
        if len(set(names)) != len(names):
            raise ValueError("duplicate input names in contract")
        model_names = self.model_feature_names
        if not model_names or len(set(model_names)) != len(model_names):
            raise ValueError("model features must be a non-empty list of unique names")
        for item in list(self.inputs) + list(self.model_features):
            if item.dtype not in _ALLOWED_DTYPES:
                raise ValueError(f"{item.name}: unsupported dtype {item.dtype!r}")
        for field in self.inputs:
            if np.dtype(field.dtype).kind == "i" and field.nullable:
                raise ValueError(f"{field.name}: integer fields cannot be nullable")
            if field.source not in ("application", "history"):
                raise ValueError(f"{field.name}: unknown source {field.source!r}")
        forbidden = set(TARGET_COLUMNS) | {ID_COLUMN} | set(self.excluded)
        leaked = forbidden & (set(names) | set(model_names))
        if leaked:
            raise ValueError(f"contract exposes forbidden columns: {sorted(leaked)}")
        unknown = set(model_names) - set(names) - set(self.derived)
        if unknown:
            raise ValueError(f"model features neither input nor derived: {sorted(unknown)}")

    # -- validation and feature building --------------------------------

    def validate(self, inputs: pd.DataFrame) -> ValidatedInput:
        """Check and type the raw input. Raises :class:`InputValidationError`
        listing every problem found."""
        if not isinstance(inputs, pd.DataFrame):
            raise InputValidationError([{"field": "*", "message": "input must be a DataFrame", "rows": []}])
        errors: List[Dict[str, object]] = []
        columns = list(inputs.columns)
        if len(set(columns)) != len(columns):
            errors.append({"field": "*", "message": "duplicate column names", "rows": []})
        expected = set(self.input_names)
        for column in columns:
            if column in TARGET_COLUMNS:
                errors.append(
                    {
                        "field": str(column),
                        "message": "outcome column supplied to scoring (target leakage); remove it",
                        "rows": [],
                    }
                )
            elif column not in expected:
                errors.append({"field": str(column), "message": "unknown field", "rows": []})
        for name in self.input_names:
            if name not in inputs.columns:
                errors.append({"field": name, "message": "required field is missing", "rows": []})
        if errors:
            raise InputValidationError(errors)

        typed: Dict[str, np.ndarray] = {}
        n_rows = len(inputs)
        non_null = np.zeros(n_rows, dtype=np.int64)
        outside = np.zeros((n_rows, len(self.inputs)), dtype=bool)
        for position, field in enumerate(self.inputs):
            values, problem = _coerce(inputs[field.name], field)
            if problem:
                errors.append(problem)
                continue
            missing = np.isnan(values) if values.dtype.kind == "f" else np.zeros(n_rows, dtype=bool)
            non_null += ~missing
            if field.observed_min is not None and field.observed_max is not None:
                with np.errstate(invalid="ignore"):
                    outside[:, position] = ~missing & (
                        (values < field.observed_min) | (values > field.observed_max)
                    )
            typed[field.name] = values
        if errors:
            raise InputValidationError(errors)

        frame = pd.DataFrame(typed, index=inputs.index, columns=self.input_names)
        names = np.array(self.input_names, dtype=object)
        out_of_range = [tuple(names[row]) for row in outside]
        completeness = non_null / max(len(self.inputs), 1)
        return ValidatedInput(frame=frame, completeness=completeness, out_of_range=out_of_range)

    def build_model_matrix(self, validated: pd.DataFrame) -> pd.DataFrame:
        """Derive features from validated input and return the model matrix in
        contract order and dtypes."""
        derived = derive_features(validated)
        missing = [name for name in self.model_feature_names if name not in derived.columns]
        if missing:
            raise ValueError(f"derivation did not produce model features: {missing}")
        matrix = derived[self.model_feature_names]
        return matrix.astype({m.name: m.dtype for m in self.model_features})


def _rows(mask: np.ndarray) -> List[int]:
    return [int(i) for i in np.flatnonzero(mask)[:_MAX_REPORTED_ROWS]]


def _coerce(series: pd.Series, field: InputField) -> Tuple[np.ndarray, Optional[Dict[str, object]]]:
    """Convert one input column to the field's dtype, or describe the problem."""
    name = field.name
    if pd.api.types.is_bool_dtype(series):
        return np.empty(0), {"field": name, "message": "boolean values are not accepted", "rows": []}
    if series.dtype == object:
        bad = series.map(lambda v: isinstance(v, (bool, np.bool_, str, bytes)))
        if bad.any():
            return np.empty(0), {
                "field": name,
                "message": "non-numeric value",
                "rows": _rows(bad.to_numpy()),
            }
    numeric = pd.to_numeric(series, errors="coerce")
    unconvertible = numeric.isna().to_numpy() & series.notna().to_numpy()
    if unconvertible.any():
        return np.empty(0), {"field": name, "message": "non-numeric value", "rows": _rows(unconvertible)}
    values = numeric.to_numpy(dtype=np.float64, na_value=np.nan)
    missing = np.isnan(values)
    if missing.any() and not field.nullable:
        return np.empty(0), {
            "field": name,
            "message": "value required (not nullable)",
            "rows": _rows(missing),
        }
    infinite = np.isinf(values)
    if infinite.any():
        return np.empty(0), {"field": name, "message": "value must be finite", "rows": _rows(infinite)}

    dtype = np.dtype(field.dtype)
    if dtype.kind == "i":
        fractional = values != np.floor(values)
        if fractional.any():
            return np.empty(0), {
                "field": name,
                "message": "value must be a whole number",
                "rows": _rows(fractional),
            }
        info = np.iinfo(dtype)
        overflow = (values < info.min) | (values > info.max)
        if overflow.any():
            return np.empty(0), {
                "field": name,
                "message": f"value outside the {field.dtype} range [{info.min}, {info.max}]",
                "rows": _rows(overflow),
            }
        return values.astype(dtype), None
    converted = values.astype(dtype)
    overflow = np.isinf(converted) & ~infinite
    if overflow.any():
        return np.empty(0), {
            "field": name,
            "message": f"value overflows {field.dtype}",
            "rows": _rows(overflow),
        }
    return converted, None


def contract_from_training(
    frame: pd.DataFrame,
    model_columns: Sequence[str],
    version: str = "1.0.0",
) -> FeatureContract:
    """Build the contract from the engineered training frame.

    Inputs are every numeric column that is not derived, not an outcome, not the
    identifier and not excluded. Dtypes are those the training transformations
    received (``DAYS_EMPLOYED`` is raw ``int32`` before the sentinel fix).
    A field is nullable when training data contained missing values for it.
    Observed ranges are reported, not enforced.
    """
    skip = set(DERIVED_FEATURES) | set(TARGET_COLUMNS) | {ID_COLUMN} | set(EXCLUDED_FEATURES)
    numeric = frame.select_dtypes(include=[np.number])
    inputs: List[InputField] = []
    for name in numeric.columns:
        if name in skip:
            continue
        column = numeric[name]
        if name == "DAYS_EMPLOYED" and "DAYS_EMPLOYED_ANOM" in frame.columns:
            # Training stores the fixed column; the raw input also carries the sentinel.
            column = column.where(frame["DAYS_EMPLOYED_ANOM"] == 0, DAYS_EMPLOYED_SENTINEL)
        nullable = bool(column.isna().any())
        dtype = str(column.dtype)
        if name in _RAW_DTYPE_OVERRIDES and not nullable:
            dtype = _RAW_DTYPE_OVERRIDES[name]
        observed = column.dropna()
        inputs.append(
            InputField(
                name=str(name),
                dtype=dtype,
                nullable=nullable,
                source="history" if str(name).startswith(HISTORY_PREFIXES) else "application",
                observed_min=float(observed.min()) if len(observed) else None,
                observed_max=float(observed.max()) if len(observed) else None,
            )
        )
    model_features = tuple(ModelFeature(name=str(c), dtype=str(frame[c].dtype)) for c in model_columns)
    contract = FeatureContract(
        version=version,
        feature_definitions_version=FEATURE_DEFINITIONS_VERSION,
        inputs=tuple(inputs),
        derived=tuple(d for d in DERIVED_FEATURES),
        model_features=model_features,
        excluded=tuple(EXCLUDED_FEATURES),
    )
    contract.check()
    return contract


def serving_inputs_from_training_frame(frame: pd.DataFrame, contract: FeatureContract) -> pd.DataFrame:
    """The raw scoring input of training rows: the contract's input columns,
    with ``DAYS_EMPLOYED`` returned to its raw value (sentinel restored where
    ``DAYS_EMPLOYED_ANOM`` is 1). Used by the training-serving parity check."""
    inputs = frame[contract.input_names].copy()
    if "DAYS_EMPLOYED" in inputs.columns and "DAYS_EMPLOYED_ANOM" in frame.columns:
        raw = inputs["DAYS_EMPLOYED"].where(frame["DAYS_EMPLOYED_ANOM"] == 0, DAYS_EMPLOYED_SENTINEL)
        inputs["DAYS_EMPLOYED"] = raw
    return inputs
