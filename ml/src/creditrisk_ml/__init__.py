"""creditrisk_ml: feature engineering, training, model bundles and PD scoring
for CreditRisk Intelligence.

Public interface::

    from creditrisk_ml import load_bundle, PDScorer

    bundle = load_bundle(path, expected_manifest_sha256)   # verified before use
    scorer = PDScorer(bundle)
    results = scorer.score(frame)          # batch, input order kept
    result = scorer.score_one(record)      # one record, same code path

Training: ``creditrisk-train`` (``creditrisk_ml.cli``) or
:func:`creditrisk_ml.training.run_training`.
"""

__version__ = "0.1.0"

from creditrisk_ml.bundle import ModelBundle, load_bundle  # noqa: E402
from creditrisk_ml.config import PipelineConfig  # noqa: E402
from creditrisk_ml.contract import FeatureContract  # noqa: E402
from creditrisk_ml.exceptions import (  # noqa: E402
    BundleError,
    BundleFormatError,
    BundleIntegrityError,
    CreditRiskMLError,
    DataQualityError,
    EnvironmentMismatchError,
    InputValidationError,
    ScoringError,
    UnsupportedBundleVersionError,
)
from creditrisk_ml.inference import PDScorer, ScoreResult  # noqa: E402

__all__ = [
    "__version__",
    "BundleError",
    "BundleFormatError",
    "BundleIntegrityError",
    "CreditRiskMLError",
    "DataQualityError",
    "EnvironmentMismatchError",
    "FeatureContract",
    "InputValidationError",
    "ModelBundle",
    "PDScorer",
    "PipelineConfig",
    "ScoreResult",
    "ScoringError",
    "UnsupportedBundleVersionError",
    "load_bundle",
]
