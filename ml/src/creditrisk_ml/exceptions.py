"""Exceptions raised by the public interfaces of ``creditrisk_ml``."""

from __future__ import annotations

from typing import Dict, List, Optional


class CreditRiskMLError(Exception):
    """Base class of every error this package raises on purpose."""


class InputValidationError(CreditRiskMLError, ValueError):
    """Scoring input breaks the feature contract.

    ``errors`` lists every problem found, each as
    ``{"field": ..., "message": ..., "rows": [...]}`` (row positions, at most 10).
    """

    def __init__(self, errors: List[Dict[str, object]]) -> None:
        self.errors = errors
        summary = "; ".join(f"{e['field']}: {e['message']}" for e in errors[:5])
        more = f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""
        super().__init__(f"input violates the feature contract: {summary}{more}")


class BundleError(CreditRiskMLError):
    """Base class of model-bundle errors."""


class BundleIntegrityError(BundleError):
    """A bundle file is missing, modified, unexpected, or its manifest does not
    match the trusted digest."""


class BundleFormatError(BundleError):
    """A bundle is structurally invalid: unsafe paths, malformed JSON or
    metadata, or inconsistent content."""


class UnsupportedBundleVersionError(BundleError):
    """The bundle format version is not supported by this package."""


class EnvironmentMismatchError(BundleError):
    """The runtime library versions differ from those the bundle was built with."""

    def __init__(self, mismatches: Dict[str, Dict[str, Optional[str]]]) -> None:
        self.mismatches = mismatches
        detail = ", ".join(
            f"{name}: bundle {v['bundle']} vs runtime {v['runtime']}" for name, v in mismatches.items()
        )
        super().__init__(f"runtime environment differs from the bundle's: {detail}")


class ScoringError(CreditRiskMLError):
    """Scoring produced an invalid result (for example a non-finite PD)."""


class DataQualityError(CreditRiskMLError):
    """Source data failed a data-quality gate during training."""
