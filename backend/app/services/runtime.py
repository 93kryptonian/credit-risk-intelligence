"""Model runtime: loads verified bundles through ``model_versions`` rows.

The manifest digest comes from the database row (written by an administrator
when the version was registered), never from the bundle itself. A wrong
digest, a modified file or a library mismatch makes the model unavailable.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from creditrisk_ml import PDScorer, load_bundle
from creditrisk_ml.exceptions import CreditRiskMLError

from app.models import ModelVersion

LOGGER = logging.getLogger("cri.models")


class ModelUnavailable(Exception):
    """A required model bundle is missing, unverifiable or incompatible."""


@dataclass(frozen=True)
class LoadedModel:
    row_id: object
    role: str
    model_id: str
    version: str
    manifest_sha256: str
    scorer: PDScorer

    @property
    def bundle(self):
        return self.scorer.bundle


class ModelRuntime:
    def __init__(self, bundle_dir: Path) -> None:
        self.bundle_dir = Path(bundle_dir)
        self._cache: Dict[Tuple[str, str], LoadedModel] = {}
        self._lock = threading.Lock()

    def resolve(self, bundle_path: str) -> Path:
        root = self.bundle_dir.resolve()
        path = (root / bundle_path).resolve()
        if root != path and root not in path.parents:
            raise ModelUnavailable("bundle path is outside the configured bundle directory")
        return path

    def load(self, row: ModelVersion) -> LoadedModel:
        key = (str(row.id), row.manifest_sha256)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            try:
                bundle = load_bundle(self.resolve(row.bundle_path), row.manifest_sha256)
            except ModelUnavailable:
                raise
            except (CreditRiskMLError, OSError, ValueError) as exc:
                LOGGER.error("model %s@%s unavailable: %s", row.model_id, row.version, type(exc).__name__)
                raise ModelUnavailable(
                    f"Model {row.model_id} {row.version} could not be loaded and verified "
                    f"({type(exc).__name__})."
                ) from exc
            if bundle.model_id != row.model_id or bundle.model_version != row.version:
                raise ModelUnavailable("the bundle's identity differs from its registered model version")
            loaded = LoadedModel(
                row_id=row.id,
                role=row.role,
                model_id=row.model_id,
                version=row.version,
                manifest_sha256=row.manifest_sha256,
                scorer=PDScorer(bundle),
            )
            self._cache[key] = loaded
            return loaded

    def verify(self, bundle_path: str, manifest_sha256: str) -> Tuple[object, Optional[str]]:
        """Load a bundle that is about to be registered; return it with no error or the error text."""
        try:
            return load_bundle(self.resolve(bundle_path), manifest_sha256), None
        except ModelUnavailable as exc:
            return None, str(exc)
        except (CreditRiskMLError, OSError, ValueError) as exc:
            return None, f"{type(exc).__name__}: {exc}"
