"""PD scoring contract: individual and batch scoring, output schema, input
validation and agreement with the training-path computations."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from creditrisk_ml.bundle import CalibratorRuntime, ScorecardRuntime, load_bundle
from creditrisk_ml.calibration import Calibrator
from creditrisk_ml.config import PipelineConfig
from creditrisk_ml.contract import serving_inputs_from_training_frame
from creditrisk_ml.data import build_feature_matrix
from creditrisk_ml.exceptions import InputValidationError
from creditrisk_ml.inference import PDScorer, ScoreResult
from creditrisk_ml.models import build_scorecard_model
from creditrisk_ml.woe import (
    SCORECARD_BASE_ODDS,
    SCORECARD_BASE_POINTS,
    SCORECARD_PDO,
    scorecard_total_points,
)

FIXED_CLOCK = "2026-12-10T00:00:00.000+00:00"


@pytest.fixture(scope="module")
def scorers(trained_run):
    config, _ = trained_run
    digests = json.loads((config.output_dir / "bundle_digests.json").read_text())
    return {
        model_id: PDScorer(
            load_bundle(config.output_dir / e["path"], e["manifest_sha256"]), clock=lambda: FIXED_CLOCK
        )
        for model_id, e in digests.items()
    }


@pytest.fixture(scope="module")
def inputs(trained_run, scorers):
    config, _ = trained_run
    cached = PipelineConfig(data_dir=config.data_dir, output_dir=config.output_dir, use_cache=True)
    frame = build_feature_matrix(cached)
    contract = scorers["scorecard-calibrated"].contract
    return serving_inputs_from_training_frame(frame.head(60), contract)


@pytest.fixture(params=["scorecard-calibrated", "xgb-calibrated"])
def scorer(request, scorers):
    return scorers[request.param]


class TestOutputContract:
    def test_schema_and_values(self, scorer, inputs):
        results = scorer.score(inputs)
        assert len(results) == len(inputs)
        for result in results:
            assert isinstance(result, ScoreResult)
            assert math.isfinite(result.pd) and 0.0 <= result.pd <= 1.0
            assert result.model_id == scorer.bundle.model_id
            assert result.model_version == "1.0.0"
            assert result.feature_contract_version == scorer.contract.version
            assert result.bundle_manifest_sha256 == scorer.bundle.manifest_sha256
            assert result.scored_at == FIXED_CLOCK
            assert 0.0 < result.input_completeness <= 1.0
        assert set(results[0].to_dict()) == set(ScoreResult.__dataclass_fields__)

    def test_no_decision_fields(self, scorer, inputs):
        fields = set(ScoreResult.__dataclass_fields__)
        for forbidden in ("decision", "approve", "decline", "risk_band", "limit", "review"):
            assert not any(forbidden in name for name in fields)

    def test_scorecard_raw_score_is_integer_points(self, scorers, inputs):
        for result in scorers["scorecard-calibrated"].score(inputs):
            assert result.raw_score == int(result.raw_score)

    def test_score_frame_matches_score(self, scorer, inputs):
        frame = scorer.score_frame(inputs)
        assert list(frame["pd"]) == [r.pd for r in scorer.score(inputs)]
        assert list(frame.columns) == list(ScoreResult.__dataclass_fields__)


class TestBatchAndIndividual:
    def test_single_record_equals_batch_row(self, scorer, inputs):
        batch = scorer.score(inputs)
        for position in (0, 7, len(inputs) - 1):
            record = inputs.iloc[position].to_dict()
            single = scorer.score_one(record, request_id=str(inputs.index[position]))
            assert single == batch[position]

    def test_order_is_preserved(self, scorer, inputs):
        forward = scorer.score(inputs)
        backward = scorer.score(inputs.iloc[::-1])
        assert [r.pd for r in backward] == [r.pd for r in forward][::-1]
        assert [r.request_id for r in forward] == [str(i) for i in inputs.index]

    def test_deterministic(self, scorer, inputs):
        assert scorer.score(inputs) == scorer.score(inputs)

    def test_explicit_request_ids(self, scorer, inputs):
        ids = [f"req-{i}" for i in range(len(inputs))]
        assert [r.request_id for r in scorer.score(inputs, request_ids=ids)] == ids

    def test_request_id_length_must_match(self, scorer, inputs):
        with pytest.raises(InputValidationError, match="request_ids"):
            scorer.score(inputs, request_ids=["only-one"])

    def test_empty_batch(self, scorer, inputs):
        assert scorer.score(inputs.iloc[:0]) == []


class TestInputValidation:
    def errors(self, scorer, frame):
        with pytest.raises(InputValidationError) as info:
            scorer.score(frame)
        return {(e["field"], e["message"]) for e in info.value.errors}

    def nullable(self, scorer):
        return next(f.name for f in scorer.contract.inputs if f.nullable)

    def required(self, scorer, kind="f"):
        return next(
            f.name for f in scorer.contract.inputs if not f.nullable and np.dtype(f.dtype).kind == kind
        )

    def test_missing_field(self, scorer, inputs):
        name = scorer.contract.input_names[3]
        assert (name, "required field is missing") in self.errors(scorer, inputs.drop(columns=[name]))

    def test_unknown_field_rejected(self, scorer, inputs):
        assert ("NAME_CONTRACT_TYPE", "unknown field") in self.errors(
            scorer, inputs.assign(NAME_CONTRACT_TYPE="Cash loans")
        )

    def test_target_column_is_a_leakage_error(self, scorer, inputs):
        errors = self.errors(scorer, inputs.assign(TARGET=0))
        assert any(field == "TARGET" and "leakage" in message for field, message in errors)

    def test_non_numeric_value(self, scorer, inputs):
        name = self.nullable(scorer)
        frame = inputs.astype({name: object})
        frame.iloc[2, frame.columns.get_loc(name)] = "high"
        assert (name, "non-numeric value") in self.errors(scorer, frame)

    def test_boolean_value(self, scorer, inputs):
        name = self.nullable(scorer)
        assert (name, "boolean values are not accepted") in self.errors(scorer, inputs.assign(**{name: True}))

    def test_infinite_value(self, scorer, inputs):
        name = self.nullable(scorer)
        frame = inputs.copy()
        frame[name] = frame[name].astype(np.float64)
        frame.iloc[0, frame.columns.get_loc(name)] = np.inf
        assert (name, "value must be finite") in self.errors(scorer, frame)

    def test_null_in_required_field(self, scorer, inputs):
        name = self.required(scorer, "f")
        frame = inputs.copy()
        frame.iloc[1, frame.columns.get_loc(name)] = np.nan
        assert (name, "value required (not nullable)") in self.errors(scorer, frame)

    def test_fractional_integer(self, scorer, inputs):
        name = self.required(scorer, "i")
        frame = inputs.astype({name: np.float64})
        frame.iloc[0, frame.columns.get_loc(name)] = 1.5
        assert (name, "value must be a whole number") in self.errors(scorer, frame)

    def test_integer_overflow(self, scorer, inputs):
        field = next(f for f in scorer.contract.inputs if f.dtype == "int8")
        frame = inputs.astype({field.name: np.int64})
        frame.iloc[0, frame.columns.get_loc(field.name)] = 1000
        errors = self.errors(scorer, frame)
        assert any(f == field.name and "int8 range" in m for f, m in errors)

    def test_all_errors_reported_together(self, scorer, inputs):
        errors = self.errors(scorer, inputs.drop(columns=scorer.contract.input_names[:2]).assign(EXTRA=1))
        assert len(errors) == 3

    def test_record_must_be_a_mapping(self, scorer):
        with pytest.raises(InputValidationError):
            scorer.score_one([1, 2, 3])


class TestPartialAndOutOfRange:
    def test_partial_input_scores_and_reports_completeness(self, scorer, inputs):
        nullable = [f.name for f in scorer.contract.inputs if f.nullable]
        frame = inputs.copy()
        frame.loc[frame.index[0], nullable] = np.nan
        full, partial = scorer.score(inputs)[0], scorer.score(frame)[0]
        assert 0.0 <= partial.pd <= 1.0
        assert partial.input_completeness < full.input_completeness
        expected = 1 - len(nullable) / len(scorer.contract.inputs)
        assert partial.input_completeness == pytest.approx(expected)

    def test_out_of_range_value_is_reported_not_rejected(self, scorer, inputs):
        field = next(f for f in scorer.contract.inputs if f.dtype == "float32" and f.observed_max is not None)
        frame = inputs.copy()
        frame[field.name] = frame[field.name].astype(np.float64)
        frame.iloc[0, frame.columns.get_loc(field.name)] = field.observed_max * 10 + 1
        result = scorer.score(frame)[0]
        assert field.name in result.out_of_range_features


class TestTrainingPathAgreement:
    def test_calibrator_runtime_matches_training_calibrator(self):
        rng = np.random.default_rng(3)
        risk = rng.normal(size=2000)
        y = (rng.uniform(size=2000) < 1 / (1 + np.exp(-(risk * 1.3 - 2)))).astype(int)
        grid = np.concatenate([rng.normal(size=500), [-50.0, 50.0]])
        for method in ("platt", "isotonic"):
            fitted = Calibrator(method).fit(risk, y)
            runtime = CalibratorRuntime.from_dict(
                json.loads(
                    json.dumps(CalibratorRuntime.from_calibrator(fitted, "logit_probability").to_dict())
                )
            )
            assert np.max(np.abs(runtime.predict(grid) - fitted.predict(grid))) <= 1e-12

    def test_scorecard_runtime_points_equal_training_points(self):
        rng = np.random.default_rng(11)
        n = 3000
        X = pd.DataFrame({"a": rng.normal(size=n), "b": rng.uniform(size=n), "c": rng.normal(size=n)})
        X.loc[rng.uniform(size=n) < 0.1, "a"] = np.nan
        y = pd.Series((rng.uniform(size=n) < 1 / (1 + np.exp(-(X["a"].fillna(0) - 2 * X["b"])))).astype(int))
        pipeline = build_scorecard_model(n_bins=6).fit(X, y)
        runtime = ScorecardRuntime.from_dict(
            json.loads(
                json.dumps(
                    ScorecardRuntime.from_pipeline(
                        pipeline, SCORECARD_BASE_POINTS, SCORECARD_BASE_ODDS, SCORECARD_PDO
                    ).to_dict()
                )
            )
        )
        edges = [float(e) for f in runtime.features for e in f["edges"]]
        probe = X.copy()
        probe.loc[: len(edges) - 1, "a"] = edges[: len(probe)]  # values exactly on bin edges
        probe.loc[len(edges) : len(edges) + 20, "b"] = np.nan  # missing where training had none
        assert np.array_equal(runtime.points(probe), scorecard_total_points(pipeline, probe))
