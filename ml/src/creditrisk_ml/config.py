"""Training configuration and the fixed seeds of the run of record.

Nothing in this module has side effects: constructing a configuration never
creates directories or reads files. Paths are used as given; relative paths are
resolved against the caller's working directory only when a run starts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Union

#: Seed of models, CV repeats and subsampling.
RANDOM_STATE = 42

#: Seed of the train / frozen-holdout split. Fixed on 2026-10-17 *before* any
#: result under this split was inspected, and kept separate from RANDOM_STATE
#: (models, CV, subsampling). Do not change it because the metrics look worse.
DEFAULT_SPLIT_SEED = 20261017

#: IV feature selection for the scorecard. Refitted on the training rows of every
#: CV fold (see ``IVSelector``); features above ``max_iv`` are flagged, not dropped.
IV_SELECTION: Dict[str, float] = {"min_iv": 0.02, "max_iv": 0.60, "top_n": 30}

#: Model identifiers and the version given to bundles exported by a run.
SCORECARD_MODEL_ID = "scorecard-calibrated"
BOOSTING_MODEL_ID = "xgb-calibrated"
DEFAULT_MODEL_VERSION = "1.0.0"

PathLike = Union[str, Path]


@dataclass
class PipelineConfig:
    """Runtime configuration for a full training run."""

    data_dir: Path
    output_dir: Path = Path("artifacts")
    sample: Optional[int] = None
    test_size: float = 0.20
    cv_splits: int = 5
    cv_repeats: int = 2
    n_woe_bins: int = 8
    min_bin_fraction: float = 0.05
    keep_gender: bool = False
    use_cache: bool = False
    random_state: int = RANDOM_STATE
    split_seed: int = DEFAULT_SPLIT_SEED
    model_version: str = DEFAULT_MODEL_VERSION
    #: Fail the run if the share of history rows breaking a point-in-time rule
    #: exceeds this value. ``None`` reports the counts without failing.
    max_point_in_time_violation_rate: Optional[float] = None
    #: Run the point-in-time scan of the raw history tables (one extra pass
    #: over the CSVs).
    check_point_in_time: bool = True
    iv_selection: Dict[str, float] = field(default_factory=lambda: dict(IV_SELECTION))

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.output_dir = Path(self.output_dir)

    @property
    def cache_path(self) -> Path:
        """Path of the cached engineered feature matrix (parquet)."""
        tag = f"sample{self.sample}" if self.sample else "full"
        return self.output_dir / f"features_{tag}.parquet"

    @property
    def bundle_dir(self) -> Path:
        """Directory that receives the exported model bundles."""
        return self.output_dir / "bundles"
