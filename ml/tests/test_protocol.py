"""Tests for the validation protocol: fold-local IV selection (no label
leakage through feature selection), genuine out-of-fold CV splits, and the
separate split seed."""

import numpy as np
import pandas as pd
import pytest

from creditrisk_ml.config import DEFAULT_SPLIT_SEED, RANDOM_STATE, PipelineConfig
from creditrisk_ml.models import build_scorecard_model, cv_splitter, repeated_cv_auc
from creditrisk_ml.woe import IVSelector, WOETransformer, select_by_iv

SELECTION = {"min_iv": 0.0, "max_iv": 10.0, "top_n": 5}


def noise_data(seed, n=600, p=150):
    """Features and labels that are independent noise: any honest AUC is 0.5."""
    rng = np.random.default_rng(seed)
    X = pd.DataFrame(rng.normal(size=(n, p)), columns=[f"N{i}" for i in range(p)])
    return X, pd.Series(rng.integers(0, 2, n))


def leaky_cv_auc(X, y):
    """The old protocol: pick features using ALL labels, then cross-validate."""
    scout = WOETransformer(n_bins=5, min_bin_fraction=0.05).fit(X, y)
    chosen = select_by_iv(scout, min_iv=0.0, max_iv=10.0, top_n=SELECTION["top_n"])
    model = build_scorecard_model(n_bins=5, min_bin_fraction=0.05)
    return repeated_cv_auc(model, X[chosen], y, 5, 1)[0]


class TestFeatureSelectionLeakage:
    @pytest.mark.parametrize("seed", [0, 1])
    def test_fold_local_selection_stays_near_chance_on_noise(self, seed):
        X, y = noise_data(seed)
        model = build_scorecard_model(n_bins=5, min_bin_fraction=0.05, iv_selection=SELECTION)
        auc = repeated_cv_auc(model, X, y, 5, 1)[0]
        assert auc < 0.54, f"CV AUC {auc:.3f} on pure noise: selection is leaking labels"

    @pytest.mark.parametrize("seed", [0, 1])
    def test_detector_has_power_leaky_protocol_is_inflated(self, seed):
        # Same noise data, selection done on all labels first: the guard above
        # must be able to see this. If this fails the test above proves nothing.
        X, y = noise_data(seed)
        assert leaky_cv_auc(X, y) > 0.55


class TestIVSelector:
    def test_selected_features_come_from_fit_rows_only(self):
        X, y = noise_data(3, n=400, p=40)
        selector = IVSelector(n_bins=5, **SELECTION).fit(X.iloc[:200], y.iloc[:200])
        scout = WOETransformer(n_bins=5, min_bin_fraction=0.05).fit(X.iloc[:200], y.iloc[:200])
        assert selector.selected_ == select_by_iv(scout, min_iv=0.0, max_iv=10.0, top_n=5)

    def test_transform_returns_only_selected_columns(self):
        X, y = noise_data(4, n=400, p=40)
        selector = IVSelector(n_bins=5, **SELECTION).fit(X, y)
        assert list(selector.transform(X).columns) == selector.selected_

    def test_pipeline_selection_step_is_optional(self):
        assert "select" not in build_scorecard_model().named_steps
        assert "select" in build_scorecard_model(iv_selection=SELECTION).named_steps

    def test_empty_selection_raises(self):
        X, y = noise_data(5, n=300, p=10)
        with pytest.raises(ValueError):
            IVSelector(n_bins=5, min_iv=5.0, max_iv=10.0, top_n=5).fit(X, y)


class TestCvFolds:
    N, SPLITS, REPEATS = 500, 5, 2

    def _splits(self):
        rng = np.random.default_rng(0)
        y = pd.Series((rng.uniform(size=self.N) < 0.1).astype(int))
        X = pd.DataFrame({"a": np.arange(self.N)})
        cv = cv_splitter(self.SPLITS, self.REPEATS, RANDOM_STATE)
        return y, list(cv.split(X, y))

    def test_each_row_validated_once_per_repeat_and_never_in_its_own_training_set(self):
        _, splits = self._splits()
        assert len(splits) == self.SPLITS * self.REPEATS
        for repeat in range(self.REPEATS):
            fold_slice = splits[repeat * self.SPLITS : (repeat + 1) * self.SPLITS]
            validated = np.concatenate([valid for _, valid in fold_slice])
            assert sorted(validated.tolist()) == list(range(self.N))
            for train, valid in fold_slice:
                assert set(train).isdisjoint(valid)

    def test_repeats_use_different_partitions(self):
        _, splits = self._splits()
        first = [frozenset(valid) for _, valid in splits[: self.SPLITS]]
        second = [frozenset(valid) for _, valid in splits[self.SPLITS :]]
        assert set(first) != set(second)

    def test_splits_are_deterministic_and_stratified(self):
        y, splits = self._splits()
        _, again = self._splits()
        assert all(np.array_equal(a[1], b[1]) for a, b in zip(splits, again))
        rates = [y.iloc[valid].mean() for _, valid in splits]
        assert max(rates) - min(rates) < 0.03


class TestSplitSeed:
    def test_split_seed_is_separate_from_model_seed(self, tmp_path):
        config = PipelineConfig(data_dir=tmp_path, output_dir=tmp_path / "out")
        assert config.split_seed == DEFAULT_SPLIT_SEED
        assert config.random_state == RANDOM_STATE
        assert config.split_seed != config.random_state
