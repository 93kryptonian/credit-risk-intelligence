"""Explanations and reason codes: reconstruction, direction, eligibility and
determinism, on bundles trained from the synthetic dataset."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from creditrisk_ml.bundle import load_bundle
from creditrisk_ml.config import PipelineConfig
from creditrisk_ml.contract import serving_inputs_from_training_frame
from creditrisk_ml.data import build_feature_matrix
from creditrisk_ml.explain import TREE_SHAP_TOLERANCE, explain
from creditrisk_ml.inference import PDScorer
from creditrisk_ml.reasons import (
    BARRED_PENDING,
    BARRED_PROTECTED,
    ELIGIBLE,
    FEATURE_TO_CODE,
    REASON_CATALOG,
    eligibility_class,
    select_reason_codes,
)

FIXED = "2026-12-21T00:00:00.000+00:00"


@pytest.fixture(scope="module")
def bundles(trained_run):
    config, _ = trained_run
    digests = json.loads((config.output_dir / "bundle_digests.json").read_text())
    return {k: load_bundle(config.output_dir / e["path"], e["manifest_sha256"]) for k, e in digests.items()}


@pytest.fixture(scope="module")
def inputs(trained_run, bundles):
    config, _ = trained_run
    cached = PipelineConfig(data_dir=config.data_dir, output_dir=config.output_dir, use_cache=True)
    frame = build_feature_matrix(cached)
    return serving_inputs_from_training_frame(frame.head(40), bundles["scorecard-calibrated"].contract)


class TestScorecardExplanation:
    def test_reconstructs_score_exactly(self, bundles, inputs):
        bundle = bundles["scorecard-calibrated"]
        explanations = explain(bundle, inputs, now=FIXED)
        scores = PDScorer(bundle).score(inputs)
        for e, s in zip(explanations, scores):
            assert e.explained_output == s.raw_score
            assert e.reconstruction_error == 0.0
            assert e.baseline + sum(c.amount for c in e.contributions) == e.explained_output

    def test_points_identity_and_median_baseline(self, bundles, inputs):
        bundle = bundles["scorecard-calibrated"]
        e = explain(bundle, inputs.iloc[:1], now=FIXED)[0]
        points = [c.detail["points"] for c in e.contributions]
        assert bundle.model.base_score + sum(points) == e.explained_output
        median = float(np.median(points))
        assert e.baseline == bundle.model.base_score + median * len(points)
        for c in e.contributions:
            assert c.amount == c.detail["points"] - median

    def test_direction_higher_points_lower_risk(self, bundles, inputs):
        e = explain(bundles["scorecard-calibrated"], inputs.iloc[:1], now=FIXED)[0]
        for c in e.contributions:
            expected = "raises_risk" if c.amount < 0 else "lowers_risk" if c.amount > 0 else "neutral"
            assert c.direction == expected

    def test_metadata(self, bundles, inputs):
        bundle = bundles["scorecard-calibrated"]
        e = explain(bundle, inputs.iloc[:1], now=FIXED)[0]
        assert (e.method, e.unit) == ("scorecard_points", "points")
        assert e.model_id == bundle.model_id and e.bundle_manifest_sha256 == bundle.manifest_sha256
        assert [c.feature for c in e.contributions] == bundle.model.feature_names


class TestTreeShapExplanation:
    def test_reconstructs_margin(self, bundles, inputs):
        bundle = bundles["xgb-calibrated"]
        explanations = explain(bundle, inputs, now=FIXED)
        scores = PDScorer(bundle).score(inputs)
        for e, s in zip(explanations, scores):
            assert e.reconstruction_error <= TREE_SHAP_TOLERANCE
            # The margin explained is the model's own raw output, in log-odds.
            assert math.isclose(1 / (1 + math.exp(-e.explained_output)), s.raw_score, abs_tol=1e-6)

    def test_direction_positive_raises_risk(self, bundles, inputs):
        e = explain(bundles["xgb-calibrated"], inputs.iloc[:1], now=FIXED)[0]
        assert (e.method, e.unit) == ("tree_shap", "log-odds")
        for c in e.contributions:
            expected = "raises_risk" if c.amount > 0 else "lowers_risk" if c.amount < 0 else "neutral"
            assert c.direction == expected
        assert len(e.contributions) == len(bundles["xgb-calibrated"].contract.model_features)

    def test_deterministic(self, bundles, inputs):
        a = explain(bundles["xgb-calibrated"], inputs.iloc[:3], now=FIXED)
        b = explain(bundles["xgb-calibrated"], inputs.iloc[:3], now=FIXED)
        assert [x.to_dict() for x in a] == [y.to_dict() for y in b]


class TestEligibility:
    @pytest.mark.parametrize("feature", ["AGE_YEARS", "DAYS_BIRTH", "EMPLOYED_RATIO", "AGE_AT_FIRST_JOB"])
    def test_age_and_derived_are_barred(self, feature):
        assert eligibility_class(feature) == BARRED_PROTECTED

    @pytest.mark.parametrize(
        "feature",
        [
            "REGION_RATING_CLIENT",
            "REGION_RATING_CLIENT_W_CITY",
            "CNT_CHILDREN",
            "CNT_FAM_MEMBERS",
            "INCOME_PER_CAPITA",
            "DAYS_EMPLOYED_ANOM",
        ],
    )
    def test_pending_features(self, feature):
        assert eligibility_class(feature) == BARRED_PENDING

    def test_unclassified_defaults_to_pending(self):
        assert eligibility_class("SOME_NEW_FEATURE") == BARRED_PENDING
        assert eligibility_class("FLAG_DOCUMENT_3") == BARRED_PENDING

    def test_catalog_maps_only_eligible_features(self):
        for entry in REASON_CATALOG:
            for feature in entry.features:
                assert eligibility_class(feature) == ELIGIBLE

    def test_barred_features_stay_visible(self, bundles, inputs):
        e = explain(bundles["scorecard-calibrated"], inputs.iloc[:1], now=FIXED)[0]
        for c in e.contributions:
            assert c.reason_eligible == (eligibility_class(c.feature) == ELIGIBLE)
        # Every model feature is present, barred or not.
        assert {c.feature for c in e.contributions} == set(
            bundles["scorecard-calibrated"].model.feature_names
        )


def _c(feature, amount):
    direction = "raises_risk" if amount < 0 else "lowers_risk" if amount > 0 else "neutral"
    return SimpleNamespace(feature=feature, amount=amount, direction=direction)


class TestReasonCodes:
    def test_barred_never_selected_even_when_largest(self):
        contributions = [
            _c("AGE_YEARS", -40),
            _c("DAYS_BIRTH", -35),
            _c("EMPLOYED_RATIO", -30),
            _c("REGION_RATING_CLIENT_W_CITY", -25),
            _c("INS_LATE_RATE", -5),
        ]
        codes = select_reason_codes(contributions)
        assert [r.code for r in codes] == ["R02"]
        sources = {s.feature for r in codes for s in r.sources}
        assert sources == {"INS_LATE_RATE"}

    def test_net_per_code_and_single_occurrence(self):
        codes = select_reason_codes(
            [
                _c("DAYS_EMPLOYED", 9.5),
                _c("EMPLOYED_YEARS", -7.5),
                _c("EXT_SOURCE_1", -3),
                _c("EXT_SOURCE_2", -2),
            ]
        )
        assert [r.code for r in codes] == ["R01"]  # employment nets to +2: not a reason
        assert codes[0].amount == -5

    def test_ranking_tie_break_and_limit(self):
        contributions = [
            _c("INS_UNDERPAID_RATE", -6),
            _c("BURO_UTILISATION", -6),
            _c("EXT_SOURCE_MEAN", -9),
            _c("CC_UTILISATION_MEAN", -1),
            _c("GOODS_CREDIT_RATIO", -2),
        ]
        codes = select_reason_codes(contributions, limit=3)
        assert [r.code for r in codes] == ["R01", "R03", "R05"]  # tie at -6 resolved by catalog order

    def test_lowering_factors_and_unmapped_ignored(self):
        assert select_reason_codes([_c("EXT_SOURCE_MEAN", 4), _c("BURO_COUNT", -9)]) == []

    def test_real_explanation_codes_are_eligible_and_stable(self, bundles, inputs):
        explanations = explain(bundles["scorecard-calibrated"], inputs, now=FIXED)
        for e in explanations:
            first = select_reason_codes(e.contributions)
            assert first == select_reason_codes(e.contributions)
            for r in first:
                assert r.amount < 0
                for s in r.sources:
                    assert eligibility_class(s.feature) == ELIGIBLE and s.feature in FEATURE_TO_CODE
