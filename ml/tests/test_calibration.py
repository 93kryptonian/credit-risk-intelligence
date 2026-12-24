"""Tests for creditrisk_ml.calibration and the scorecard integer score (protocol:
docs/ml/reproducibility/step1b-calibration-protocol.md)."""

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.tree import DecisionTreeClassifier

import creditrisk_ml.calibration as cal
from creditrisk_ml.calibration import (
    Calibrator,
    ModelSpec,
    NestedResult,
    brier_score,
    calibrate_model,
    choose_method,
    expected_calibration_error,
    holdout_metrics,
    log_loss_score,
    logit,
    metric_vector,
    nested_cross_fit,
)
from creditrisk_ml.models import build_scorecard_model, predict_proba_scorer, repeated_cv_oof
from creditrisk_ml.woe import scorecard_applicant_points, scorecard_points, scorecard_total_points


def lr_spec():
    return ModelSpec(
        name="boosting",
        scorer=predict_proba_scorer,
        to_risk=logit,
        raw_pd=predict_proba_scorer,
    )


def signal_data(n, seed, shift=0.0, scale=1.0):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame(rng.normal(size=(n, 4)), columns=list("abcd"))
    true_logit = 1.1 * X["a"] - 0.8 * X["b"] - 2.4
    y = pd.Series((rng.uniform(size=n) < 1 / (1 + np.exp(-true_logit))).astype(int))
    return X, y


class TestOutOfFoldIntegrity:
    def test_memorising_model_is_chance_out_of_fold_but_perfect_in_sample(self):
        rng = np.random.default_rng(0)
        X = pd.DataFrame(rng.normal(size=(500, 10)))
        y = pd.Series(rng.integers(0, 2, 500))
        tree = DecisionTreeClassifier(random_state=0)  # unlimited depth memorises
        oof, _ = repeated_cv_oof(tree, X, y, {"proba": predict_proba_scorer}, 5, 2)
        assert roc_auc_score(y, oof["proba"].mean(axis=0)) < 0.58
        in_sample = tree.fit(X, y).predict_proba(X)[:, 1]
        assert roc_auc_score(y, in_sample) > 0.99

    def test_every_row_has_one_score_per_repeat(self):
        X, y = signal_data(400, 1)
        oof, _ = repeated_cv_oof(
            LogisticRegression(), X, y, {"proba": predict_proba_scorer}, 5, 2
        )
        assert oof["proba"].shape == (2, 400)
        assert not np.isnan(oof["proba"]).any()


class TestHoldoutIsolation:
    def test_labels_requested_once_and_only_after_all_calibrators_are_fitted(self, monkeypatch):
        events = []
        real_fit = cal.fit_calibrator

        def spy_fit(*args, **kwargs):
            events.append("fit")
            return real_fit(*args, **kwargs)

        monkeypatch.setattr(cal, "fit_calibrator", spy_fit)
        X, y = signal_data(1500, 2)
        X_train, y_train, X_hold, y_hold = X.iloc[:1000], y.iloc[:1000], X.iloc[1000:], y.iloc[1000:]
        oof, _ = repeated_cv_oof(LogisticRegression(), X_train, y_train,
                                 {"proba": predict_proba_scorer}, 5, 2)
        fitted = LogisticRegression().fit(X_train, y_train)

        def labels():
            events.append("labels")
            return y_hold

        calibrate_model(lr_spec(), LogisticRegression(), X_train, y_train, oof["proba"],
                        fitted, X_hold, labels, n_boot=20)
        assert events.count("labels") == 1
        last_fit = max(i for i, e in enumerate(events) if e == "fit")
        assert events.index("labels") > last_fit


class TestControls:
    def test_negative_control_noise_gets_no_better_than_the_base_rate(self):
        rng = np.random.default_rng(3)
        X = pd.DataFrame(rng.normal(size=(2400, 6)))
        y = pd.Series((rng.uniform(size=2400) < 0.1).astype(int))
        X_train, y_train, X_hold, y_hold = X.iloc[:1600], y.iloc[:1600], X.iloc[1600:], y.iloc[1600:]
        oof, _ = repeated_cv_oof(LogisticRegression(), X_train, y_train,
                                 {"proba": predict_proba_scorer}, 5, 2)
        fitted = LogisticRegression().fit(X_train, y_train)
        result = calibrate_model(lr_spec(), LogisticRegression(), X_train, y_train, oof["proba"],
                                 fitted, X_hold, lambda: y_hold, n_boot=20)
        constant = np.full(len(y_hold), y_train.mean())
        base_ll = log_loss_score(y_hold, constant)
        calibrated_ll = log_loss_score(y_hold, result.holdout_preds[result.chosen])
        assert calibrated_ll > base_ll - 0.01, "calibrated noise beats the base rate: leakage"

    @pytest.mark.parametrize("method", ["platt", "isotonic"])
    def test_positive_control_recovers_known_probabilities(self, method):
        rng = np.random.default_rng(4)
        n = 30000
        true_p = 1 / (1 + np.exp(-(1.2 * rng.normal(size=n) - 2.5)))
        y = (rng.uniform(size=n) < true_p).astype(int)
        distorted = 2.0 * np.log(true_p / (1 - true_p)) + 1.0  # too extreme and shifted
        train, hold = slice(0, 20000), slice(20000, n)
        calibrator = Calibrator(method).fit(distorted[train], y[train])
        p = calibrator.predict(distorted[hold])
        mv = metric_vector(y[hold], p)
        assert abs(mv["rel_diff"]) < 0.06
        assert 0.85 < mv["cal_slope"] < 1.15
        assert mv["ece"] < 0.012
        uncalibrated = metric_vector(y[hold], 1 / (1 + np.exp(-distorted[hold])))
        assert uncalibrated["ece"] > 0.04  # the distortion is real


class TestIntegerScoreReporting:
    def test_integer_score_auc_is_reported_in_risk_orientation(self):
        # Points: higher = safer, so the calibrator input (and the AUC-only variant)
        # must be -points. A sign slip here once reported 1 - AUC (0.25 instead of 0.75).
        X, y = signal_data(2400, 12)
        X_train, y_train, X_hold, y_hold = X.iloc[:1600], y.iloc[:1600], X.iloc[1600:], y.iloc[1600:]

        def points(model, part):
            return np.round(-40 * model.decision_function(part) / 3)

        spec = ModelSpec(name="scorecard", scorer=points, to_risk=lambda raw: -np.asarray(raw),
                         raw_pd=predict_proba_scorer)
        lr = LogisticRegression()
        oof = np.vstack([points(lr.fit(X_train, y_train), X_train)] * 2)  # shape only matters here
        fitted = LogisticRegression().fit(X_train, y_train)
        result = calibrate_model(spec, lr, X_train, y_train, oof, fitted, X_hold,
                                 lambda: y_hold, n_boot=10)
        auc = result.metrics[(result.metrics["variant"] == "integer_score")
                             & (result.metrics["metric"] == "auc")].iloc[0]["estimate"]
        expected = roc_auc_score(y_hold, -points(fitted, X_hold))
        assert auc == pytest.approx(expected) and auc > 0.5


class TestDeterminismAndRanking:
    def test_nested_cross_fit_is_deterministic(self):
        X, y = signal_data(800, 5)
        a = nested_cross_fit(lr_spec(), LogisticRegression(), X, y, n_outer=3, n_inner=3)
        b = nested_cross_fit(lr_spec(), LogisticRegression(), X, y, n_outer=3, n_inner=3)
        for method in cal.METHODS:
            assert np.array_equal(a.preds[method], b.preds[method])
        assert np.array_equal(a.fold_id, b.fold_id)

    def test_nested_predictions_cover_every_row_once(self):
        X, y = signal_data(800, 6)
        nested = nested_cross_fit(lr_spec(), LogisticRegression(), X, y, n_outer=4, n_inner=3)
        assert not np.isnan(nested.preds["platt"]).any()
        assert sorted(set(nested.fold_id.tolist())) == [0, 1, 2, 3]

    def test_platt_preserves_ranking_of_a_continuous_score(self):
        X, y = signal_data(3000, 7)
        p = LogisticRegression().fit(X, y).predict_proba(X)[:, 1]
        risk = logit(p)
        platt = Calibrator("platt").fit(risk, y).predict(risk)
        assert roc_auc_score(y, platt) == pytest.approx(roc_auc_score(y, risk), abs=1e-12)

    def test_platt_on_an_integer_score_keeps_that_scores_ties(self):
        X, y = signal_data(3000, 8)
        points = np.round(-40 * LogisticRegression().fit(X, y).decision_function(X) / 3)
        risk = -points
        platt = Calibrator("platt").fit(risk, y).predict(risk)
        assert roc_auc_score(y, platt) == pytest.approx(roc_auc_score(y, risk), abs=1e-12)

    def test_isotonic_ties_may_change_auc_but_stay_close(self):
        X, y = signal_data(3000, 9)
        risk = LogisticRegression().fit(X, y).decision_function(X)
        iso = Calibrator("isotonic").fit(risk, y).predict(risk)
        assert abs(roc_auc_score(y, iso) - roc_auc_score(y, risk)) < 0.02


class TestSelectionRule:
    """The prespecified rule: isotonic only with >= 4 of 5 outer-fold log-loss
    wins AND lower pooled ECE; otherwise Platt."""

    @staticmethod
    def _nested(n_iso_win_folds, n=5000, seed=0):
        rng = np.random.default_rng(seed)
        true_p = rng.uniform(0.03, 0.3, n)
        y = (rng.uniform(size=n) < true_p).astype(int)
        fold = np.repeat(np.arange(5), n // 5)
        platt = np.clip(true_p * 1.4, 0.01, 0.99)          # same mild miscalibration everywhere
        iso = true_p.copy()                                  # well calibrated ...
        for f in range(n_iso_win_folds, 5):                  # ... except in the losing folds
            iso[fold == f] = np.clip(true_p[fold == f] * 1.8, 0.01, 0.99)
        return y, NestedResult(preds={"platt": platt, "isotonic": iso}, fold_id=fold)

    @pytest.mark.parametrize("wins, expected", [(5, "isotonic"), (4, "isotonic"), (3, "platt"), (0, "platt")])
    def test_fold_win_threshold(self, wins, expected):
        y, nested = self._nested(wins)
        chosen, table = choose_method(y, nested)
        assert table.attrs["isotonic_fold_wins"] == wins
        assert chosen == expected

    def test_platt_kept_when_isotonic_wins_every_fold_but_not_pooled_ece(self, monkeypatch):
        y, nested = self._nested(5)
        real_ece = cal.expected_calibration_error

        def fake_ece(yy, pp, n_bins=10):
            if pp is nested.preds["isotonic"]:        # the pooled call passes the full array
                return 0.05
            if pp is nested.preds["platt"]:
                return 0.01
            return real_ece(yy, pp, n_bins)

        monkeypatch.setattr(cal, "expected_calibration_error", fake_ece)
        chosen, table = choose_method(y, nested)
        assert table.attrs["isotonic_fold_wins"] == 5
        assert chosen == "platt"


class TestMetrics:
    def test_brier_and_log_loss_known_values(self):
        y = np.array([1, 0, 1, 0])
        p = np.array([0.8, 0.2, 0.6, 0.4])
        assert brier_score(y, p) == pytest.approx(np.mean([0.04, 0.04, 0.16, 0.16]))
        expected = -np.mean(np.log([0.8, 0.8, 0.6, 0.6]))
        assert log_loss_score(y, p) == pytest.approx(expected)

    def test_perfectly_calibrated_bins_have_zero_ece(self):
        y = np.array([1] * 2 + [0] * 8 + [1] * 5 + [0] * 5)
        p = np.array([0.2] * 10 + [0.5] * 10)
        assert expected_calibration_error(y, p, n_bins=2) == pytest.approx(0.0)

    def test_mean_pd_gap_sign_shows_direction(self):
        y = np.array([1] * 20 + [0] * 80)
        under = metric_vector(y, np.full(100, 0.10))
        over = metric_vector(y, np.full(100, 0.30))
        assert under["obs_minus_pred"] > 0 and under["rel_diff"] == pytest.approx(0.5)
        assert over["obs_minus_pred"] < 0 and over["rel_diff"] == pytest.approx(-0.5)

    def test_paired_bootstrap_difference_of_identical_variants_is_exactly_zero(self):
        rng = np.random.default_rng(10)
        p = rng.uniform(0.02, 0.4, 3000)
        y = (rng.uniform(size=3000) < p).astype(int)
        table = holdout_metrics(y, {"raw": p, "copy": p.copy()}, n_boot=30)
        diff = table[(table["variant"] == "copy - raw") & (table["metric"] == "brier")].iloc[0]
        assert diff["estimate"] == 0 and diff["ci_low"] == 0 and diff["ci_high"] == 0


class TestScorecardPointsParity:
    def _fitted(self):
        rng = np.random.default_rng(11)
        n = 4000
        X = pd.DataFrame(
            {
                "A": rng.normal(size=n),
                "B": rng.uniform(0, 10, size=n),
                "C": rng.normal(size=n),
                "D": rng.integers(0, 5, size=n).astype(float),
            }
        )
        X.loc[rng.uniform(size=n) < 0.2, "A"] = np.nan   # A has a missing bin
        logit_true = -0.9 * X["A"].fillna(0.5) + 0.2 * X["B"] - 3
        y = pd.Series((rng.uniform(size=n) < 1 / (1 + np.exp(-logit_true))).astype(int))
        pipeline = build_scorecard_model(n_bins=5, min_bin_fraction=0.05,
                                         iv_selection={"min_iv": 0.0, "max_iv": 10.0, "top_n": 4})
        return pipeline.fit(X, y), X

    def test_vectorised_points_equal_applicant_points_incl_missing_and_bin_edges(self):
        fitted, X = self._fitted()
        table = scorecard_points(fitted)
        woe = fitted.named_steps["woe"]
        probe = X.iloc[:60].copy()
        # values exactly on bin edges, a missing value in a feature with no missing bin
        edge = next(b.upper for b in woe.bins_["B"] if np.isfinite(b.upper))
        probe.loc[probe.index[0], "B"] = edge
        probe.loc[probe.index[1], "B"] = np.nan
        probe.loc[probe.index[2], "C"] = np.nan
        vectorised = scorecard_total_points(fitted, probe)
        base = int(table.attrs["base_score"])
        reference = []
        for position in range(len(probe)):
            contributions = scorecard_applicant_points(fitted, table, probe, position)
            reference.append(base + int(contributions["points"].sum()))
        assert np.array_equal(vectorised, np.array(reference, dtype=float))

    def test_scores_are_integers(self):
        fitted, X = self._fitted()
        scores = scorecard_total_points(fitted, X.iloc[:200])
        assert np.array_equal(scores, np.round(scores))


def test_segment_calibration_with_no_segment_large_enough_is_empty():
    y = np.array([0, 1, 0, 1])
    p = np.array([0.1, 0.6, 0.2, 0.7])
    index = pd.RangeIndex(4)
    table = cal.segment_calibration(y, p, {"band": pd.Series(["a", "a", "b", "b"], index=index)}, index)
    assert table.empty and "flag" in table.columns
