"""Package installation, public interface and configuration."""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

import pytest

import creditrisk_ml
from creditrisk_ml.cli import parse_args
from creditrisk_ml.config import DEFAULT_SPLIT_SEED, RANDOM_STATE, PipelineConfig

ROOT = Path(__file__).resolve().parent.parent


def test_installed_distribution_matches_the_package():
    assert metadata.version("creditrisk-ml") == creditrisk_ml.__version__


def test_package_is_imported_from_the_source_tree():
    assert Path(creditrisk_ml.__file__).resolve().parent == ROOT / "src" / "creditrisk_ml"


def test_public_interface():
    for name in creditrisk_ml.__all__:
        assert hasattr(creditrisk_ml, name), name
    assert callable(creditrisk_ml.load_bundle)
    assert issubclass(creditrisk_ml.InputValidationError, creditrisk_ml.CreditRiskMLError)
    assert issubclass(creditrisk_ml.BundleIntegrityError, creditrisk_ml.BundleError)


def test_console_script_is_registered():
    scripts = {e.name: e.value for e in metadata.entry_points(group="console_scripts")}
    assert scripts.get("creditrisk-train") == "creditrisk_ml.cli:main"


def test_configuration_has_no_side_effects(tmp_path):
    config = PipelineConfig(data_dir=tmp_path / "data", output_dir=tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert config.cache_path == tmp_path / "out" / "features_full.parquet"
    assert config.bundle_dir == tmp_path / "out" / "bundles"


def test_configuration_defaults_are_the_run_of_record():
    config = PipelineConfig(data_dir=Path("x"))
    assert (config.split_seed, config.random_state) == (DEFAULT_SPLIT_SEED, RANDOM_STATE) == (20261017, 42)
    assert (config.cv_splits, config.cv_repeats, config.n_woe_bins, config.test_size) == (5, 2, 8, 0.20)
    assert config.iv_selection == {"min_iv": 0.02, "max_iv": 0.60, "top_n": 30}


def test_cli_defaults():
    args = parse_args([])
    assert args.split_seed == DEFAULT_SPLIT_SEED and args.model_version == "1.0.0"
    assert not args.skip_point_in_time_check


def test_cli_rejects_removed_llm_flag():
    with pytest.raises(SystemExit):
        parse_args(["--genai-reasons"])


def test_pyproject_pins_match_the_lockfile():
    lock = {}
    for line in (ROOT / "requirements-lock.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            lock[name.strip().lower().replace("_", "-")] = version.strip()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    requirements = list(project["dependencies"])
    for group in project["optional-dependencies"].values():
        requirements.extend(group)
    for requirement in requirements:
        name, version = requirement.split("==", 1)
        assert lock.get(name.lower()) == version, requirement
