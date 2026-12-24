"""PD scoring contract: validated input in, calibrated probability of default out.

This module estimates a probability. It makes no approval, decline, referral,
risk-band, limit or review decision; those belong to the decision engine.

Individual and batch scoring run the same code (:meth:`PDScorer.score`); one
record is a batch of one. Results keep the input row order.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from creditrisk_ml.bundle import FAMILY_SCORECARD, ModelBundle
from creditrisk_ml.calibration import logit
from creditrisk_ml.exceptions import InputValidationError, ScoringError


@dataclass(frozen=True)
class ScoreResult:
    """One scored record.

    ``raw_score`` is the model's uncalibrated output: the integer scorecard
    points for the scorecard (higher = lower risk), the uncalibrated
    probability for XGBoost. ``pd`` is the calibrated probability of default.
    """

    request_id: str
    pd: float
    raw_score: float
    model_id: str
    model_version: str
    model_family: str
    feature_contract_version: str
    bundle_manifest_sha256: str
    scored_at: str
    input_completeness: float
    out_of_range_features: Tuple[str, ...]

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        payload["out_of_range_features"] = list(self.out_of_range_features)
        return payload


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class PDScorer:
    """Scores records with one verified :class:`ModelBundle`."""

    def __init__(self, bundle: ModelBundle, clock: Callable[[], str] = _utc_now) -> None:
        self.bundle = bundle
        self._clock = clock

    @property
    def contract(self):
        return self.bundle.contract

    def raw_and_pd(self, matrix: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
        """Raw model output and calibrated PD for a model matrix in contract order."""
        model = self.bundle.model
        if self.bundle.model_family == FAMILY_SCORECARD:
            raw = model.points(matrix)  # type: ignore[attr-defined]
            risk = -raw
        else:
            raw = model.raw_probability(matrix)  # type: ignore[attr-defined]
            risk = logit(raw)  # same transform the calibrator was fitted on
        pd_values = self.bundle.calibrator.predict(risk)
        if not np.all(np.isfinite(pd_values)) or np.any((pd_values < 0) | (pd_values > 1)):
            raise ScoringError("calibrated PD outside [0, 1] or not finite")
        return np.asarray(raw, dtype=np.float64), pd_values

    def score(
        self, inputs: pd.DataFrame, request_ids: Optional[Sequence[object]] = None
    ) -> List[ScoreResult]:
        """Score a batch. ``request_ids`` defaults to the frame's index labels.
        Raises :class:`InputValidationError` if any row breaks the contract;
        no partial results are returned."""
        if request_ids is not None and len(request_ids) != len(inputs):
            raise InputValidationError(
                [{"field": "request_ids", "message": "length differs from the number of rows", "rows": []}]
            )
        ids = [str(v) for v in (request_ids if request_ids is not None else inputs.index)]
        if len(inputs) == 0:
            return []
        validated = self.contract.validate(inputs)
        matrix = self.contract.build_model_matrix(validated.frame)
        return self.score_matrix(validated, matrix, ids)

    def score_matrix(self, validated, matrix: pd.DataFrame, ids: Sequence[str]) -> List[ScoreResult]:
        """Score rows that were already validated and turned into a model
        matrix by this bundle's contract (:meth:`score` does exactly that, then
        calls this). Lets a caller reuse the matrix, for example to explain the
        same rows without deriving features twice."""
        raw, pd_values = self.raw_and_pd(matrix)
        scored_at = self._clock()
        bundle = self.bundle
        return [
            ScoreResult(
                request_id=ids[i],
                pd=float(pd_values[i]),
                raw_score=float(raw[i]),
                model_id=bundle.model_id,
                model_version=bundle.model_version,
                model_family=bundle.model_family,
                feature_contract_version=bundle.contract.version,
                bundle_manifest_sha256=bundle.manifest_sha256,
                scored_at=scored_at,
                input_completeness=float(validated.completeness[i]),
                out_of_range_features=validated.out_of_range[i],
            )
            for i in range(len(ids))
        ]

    def score_one(self, record: Mapping[str, object], request_id: Optional[str] = None) -> ScoreResult:
        """Score a single record (a mapping of input field to value)."""
        if not isinstance(record, Mapping):
            raise InputValidationError([{"field": "*", "message": "record must be a mapping", "rows": []}])
        frame = pd.DataFrame([dict(record)], index=[request_id if request_id is not None else "0"])
        return self.score(frame)[0]

    def score_frame(
        self, inputs: pd.DataFrame, request_ids: Optional[Sequence[object]] = None
    ) -> pd.DataFrame:
        """:meth:`score` as a DataFrame, one row per input row, same order."""
        results = self.score(inputs, request_ids)
        return pd.DataFrame([r.to_dict() for r in results], columns=list(ScoreResult.__dataclass_fields__))
