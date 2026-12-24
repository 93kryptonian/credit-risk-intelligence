"""Command-line entry point of the training workflow (``creditrisk-train``)."""

from __future__ import annotations

import argparse
import logging
import sys
import warnings
from pathlib import Path
from typing import Optional, Sequence

from creditrisk_ml.config import DEFAULT_MODEL_VERSION, DEFAULT_SPLIT_SEED, PipelineConfig
from creditrisk_ml.exceptions import DataQualityError

LOGGER = logging.getLogger("credit_risk")


def setup_logging(verbose: bool = True) -> None:
    """Configure root logging with a compact, timestamped format."""
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="creditrisk-train",
        description="Train, evaluate, calibrate and bundle the scorecard and XGBoost models",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("home-credit-default-risk"),
        help="Directory containing the competition CSV files",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="Subsample N applicants for a fast run (recommended: 30000)",
    )
    parser.add_argument("--test-size", type=float, default=0.20)
    parser.add_argument(
        "--split-seed",
        type=int,
        default=DEFAULT_SPLIT_SEED,
        help="Seed of the train/holdout split (separate from the model seed)",
    )
    parser.add_argument("--cv-splits", type=int, default=5)
    parser.add_argument("--cv-repeats", type=int, default=2)
    parser.add_argument("--n-woe-bins", type=int, default=8)
    parser.add_argument(
        "--keep-gender",
        action="store_true",
        help="Retain CODE_GENDER (only to quantify the fairness trade-off)",
    )
    parser.add_argument(
        "--use-cache",
        action="store_true",
        help="Reuse the cached feature matrix if its key matches the data and code",
    )
    parser.add_argument(
        "--model-version", default=DEFAULT_MODEL_VERSION, help="Version given to the exported bundles"
    )
    parser.add_argument(
        "--skip-point-in-time-check",
        action="store_true",
        help="Skip the point-in-time scan of the raw history tables",
    )
    parser.add_argument(
        "--max-point-in-time-violation-rate",
        type=float,
        default=None,
        help="Fail if a history event column exceeds this violation rate",
    )
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Returns 0 on success, 1 on a handled failure, 2 if serving parity failed."""
    args = parse_args(argv)
    setup_logging(verbose=not args.quiet)
    # Third-party deprecation noise only; scoped to this process, not set on import.
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings("ignore", category=UserWarning)

    from creditrisk_ml.training import print_summary, run_training

    config = PipelineConfig(
        data_dir=args.data_dir,
        output_dir=args.output_dir,
        sample=args.sample,
        test_size=args.test_size,
        split_seed=args.split_seed,
        cv_splits=args.cv_splits,
        cv_repeats=args.cv_repeats,
        n_woe_bins=args.n_woe_bins,
        keep_gender=args.keep_gender,
        use_cache=args.use_cache,
        model_version=args.model_version,
        check_point_in_time=not args.skip_point_in_time_check,
        max_point_in_time_violation_rate=args.max_point_in_time_violation_rate,
    )
    try:
        results = run_training(config)
    except FileNotFoundError as exc:
        LOGGER.error("%s", exc)
        LOGGER.error("Pass --data-dir pointing at the competition CSV directory.")
        return 1
    except (FileExistsError, DataQualityError) as exc:
        LOGGER.error("%s", exc)
        return 1
    print_summary(results)
    parity = results.get("serving_parity", {})
    if parity and not all(report.get("passed") for report in parity.values()):
        LOGGER.error("training-serving parity FAILED; do not use these bundles")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
