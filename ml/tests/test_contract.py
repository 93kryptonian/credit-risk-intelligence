"""Feature contract, shared feature derivation and leakage controls."""

from __future__ import annotations

import shutil
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from creditrisk_ml.config import PipelineConfig
from creditrisk_ml.contract import (
    FeatureContract,
    InputField,
    contract_from_training,
    serving_inputs_from_training_frame,
)
from creditrisk_ml.data import DAYS_EMPLOYED_SENTINEL, build_feature_matrix
from creditrisk_ml.features import (
    DERIVED_FEATURES,
    build_business_features,
    derive_features,
    prepare_model_inputs,
)


@pytest.fixture(scope="module")
def frame(trained_run):
    config, _ = trained_run
    return build_feature_matrix(PipelineConfig(config.data_dir, config.output_dir, use_cache=True))


@pytest.fixture(scope="module")
def contract(frame):
    features, _, _ = prepare_model_inputs(frame)
    return contract_from_training(frame, list(features.columns))


class TestSharedDerivation:
    def test_build_business_features_leaves_input_unchanged(self, frame):
        raw = frame.drop(columns=[c for c in DERIVED_FEATURES if c != "DAYS_EMPLOYED_ANOM"])
        before = raw.copy()
        build_business_features(raw)
        pd.testing.assert_frame_equal(raw, before)

    def test_derive_features_leaves_input_unchanged(self, frame, contract):
        inputs = serving_inputs_from_training_frame(frame, contract)
        before = inputs.copy()
        derive_features(inputs)
        pd.testing.assert_frame_equal(inputs, before)

    def test_declared_derived_features_match_what_is_produced(self, frame, contract):
        inputs = serving_inputs_from_training_frame(frame, contract)
        produced = set(derive_features(inputs).columns) - set(inputs.columns)
        assert produced == set(DERIVED_FEATURES)

    def test_serving_derivation_reproduces_training_matrix(self, frame, contract):
        """The serving path rebuilds the training model matrix exactly
        (values, NaN positions and dtypes) from the raw inputs."""
        features, _, _ = prepare_model_inputs(frame)
        validated = contract.validate(serving_inputs_from_training_frame(frame, contract))
        rebuilt = contract.build_model_matrix(validated.frame)
        pd.testing.assert_frame_equal(rebuilt, features, check_exact=True)

    def test_serving_derivation_is_row_independent(self, frame, contract):
        inputs = serving_inputs_from_training_frame(frame, contract)
        whole = contract.build_model_matrix(contract.validate(inputs).frame)
        for position in (0, 5, 17):
            single = contract.build_model_matrix(contract.validate(inputs.iloc[[position]]).frame)
            pd.testing.assert_frame_equal(single, whole.iloc[[position]], check_exact=True)


class TestContract:
    def test_feature_order_is_the_training_order(self, frame, contract):
        features, _, _ = prepare_model_inputs(frame)
        assert contract.model_feature_names == list(features.columns)

    def test_identifier_outcome_and_excluded_columns_are_not_inputs(self, contract):
        names = set(contract.input_names) | set(contract.model_feature_names)
        assert not names & {"TARGET", "SK_ID_CURR", "CODE_GENDER"}

    def test_derived_columns_are_not_inputs(self, contract):
        assert not set(contract.input_names) & set(DERIVED_FEATURES)

    def test_days_employed_is_a_raw_integer_input(self, frame, contract):
        field = next(f for f in contract.inputs if f.name == "DAYS_EMPLOYED")
        assert (field.dtype, field.nullable, field.observed_max) == ("int32", False, DAYS_EMPLOYED_SENTINEL)
        restored = serving_inputs_from_training_frame(frame, contract)["DAYS_EMPLOYED"]
        assert ((restored == DAYS_EMPLOYED_SENTINEL) == (frame["DAYS_EMPLOYED_ANOM"] == 1)).all()

    def test_nullable_follows_training_missingness(self, frame, contract):
        for field in contract.inputs:
            if field.name != "DAYS_EMPLOYED":
                assert field.nullable == bool(frame[field.name].isna().any()), field.name

    def test_sources(self, contract):
        sources = {f.name: f.source for f in contract.inputs}
        assert sources["BURO_COUNT"] == "history" and sources["AMT_CREDIT"] == "application"

    def test_round_trip(self, contract):
        assert FeatureContract.from_dict(contract.to_dict()) == contract

    @pytest.mark.parametrize(
        "mutate, message",
        [
            (
                lambda c: replace(
                    c, inputs=c.inputs + (InputField("TARGET", "float32", True, "application", 0, 1),)
                ),
                "forbidden",
            ),
            (lambda c: replace(c, inputs=c.inputs + (c.inputs[0],)), "duplicate"),
            (lambda c: replace(c, inputs=(replace(c.inputs[0], dtype="object"),) + c.inputs[1:]), "dtype"),
            (lambda c: replace(c, model_features=()), "non-empty"),
        ],
    )
    def test_check_rejects_inconsistent_contracts(self, contract, mutate, message):
        with pytest.raises(ValueError, match=message):
            mutate(contract).check()

    def test_integer_fields_cannot_be_nullable(self, contract):
        field = next(f for f in contract.inputs if f.dtype.startswith("int"))
        broken = replace(
            contract, inputs=tuple(replace(f, nullable=True) if f is field else f for f in contract.inputs)
        )
        with pytest.raises(ValueError, match="cannot be nullable"):
            broken.check()

    def test_unsupported_format_version(self, contract):
        payload = contract.to_dict() | {"format_version": 99}
        with pytest.raises(ValueError, match="unsupported contract format"):
            FeatureContract.from_dict(payload)


class TestLeakage:
    def test_aggregation_never_uses_the_target(self, synthetic_data_dir, tmp_path):
        """Permuting TARGET changes no feature: aggregations and derived
        features use only pre-application information."""
        shuffled = tmp_path / "shuffled"
        shutil.copytree(synthetic_data_dir, shuffled)
        app = pd.read_csv(shuffled / "application_train.csv")
        app["TARGET"] = np.random.default_rng(0).permutation(app["TARGET"].to_numpy())
        app.to_csv(shuffled / "application_train.csv", index=False)

        original = build_feature_matrix(PipelineConfig(synthetic_data_dir, tmp_path / "a"))
        permuted = build_feature_matrix(PipelineConfig(shuffled, tmp_path / "b"))
        pd.testing.assert_frame_equal(original.drop(columns="TARGET"), permuted.drop(columns="TARGET"))
        assert not original["TARGET"].equals(permuted["TARGET"])

    def test_model_inputs_exclude_target_and_identifier(self, frame):
        features, target, dropped = prepare_model_inputs(frame)
        assert "TARGET" not in features.columns and "SK_ID_CURR" not in features.columns
        assert target.name == "TARGET"
