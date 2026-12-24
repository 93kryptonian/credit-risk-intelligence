"""Backend test fixtures.

* Database: PostgreSQL at ``CRI_TEST_DATABASE_URL`` (tests are skipped if it is
  not set or not reachable). The schema is created by the real migrations.
* Models: bundles trained on the **synthetic** dataset from the ML test suite
  (decision D5: nothing trained on competition data is in CI). Set
  ``CRI_TEST_BUNDLE_RUN`` to a local training run directory (one that contains
  ``bundle_digests.json``) to run the same tests against the real bundles.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.bootstrap import ensure_reference_data, ensure_rule_set, ensure_user, register_bundles_from_digests
from app.config import Settings
from app.db import make_session_factory
from app.main import create_app
from app.migrate import upgrade_to_head
from app.models import ROLE_ADMIN, ROLE_ANALYST
from app.services.runtime import ModelRuntime

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"
TRANSACTIONAL = (
    "recommendations, review_events, assessment_model_results, credit_assessments, "
    "credit_history_snapshots, loan_applications, applicants"
)


def _db_url() -> str:
    url = os.environ.get("CRI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CRI_TEST_DATABASE_URL is not set (a PostgreSQL database is required)")
    return url


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _db_url()
    try:
        with create_engine(url).connect() as conn:
            conn.execute(text("select 1"))
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"test database not reachable: {type(exc).__name__}")
    return url


# The ML package's synthetic generator writes a reduced application table, so a model trained on it has a
# narrower contract than the 186-input production contract the intake form targets. These are the
# application columns it leaves out. Float columns get missing values so they are learned as nullable.
_EXTRA_FLOAT_COLUMNS = (
    ["REGION_POPULATION_RELATIVE", "OWN_CAR_AGE", "TOTALAREA_MODE"]
    + [
        f"{base}_{kind}"
        for kind in ("AVG", "MODE", "MEDI")
        for base in (
            "APARTMENTS",
            "BASEMENTAREA",
            "YEARS_BEGINEXPLUATATION",
            "YEARS_BUILD",
            "COMMONAREA",
            "ELEVATORS",
            "ENTRANCES",
            "FLOORSMAX",
            "FLOORSMIN",
            "LANDAREA",
            "LIVINGAPARTMENTS",
            "LIVINGAREA",
            "NONLIVINGAPARTMENTS",
            "NONLIVINGAREA",
        )
    ]
    + [f"{kind}_{n}_CNT_SOCIAL_CIRCLE" for kind in ("OBS", "DEF") for n in (30, 60)]
    + [f"AMT_REQ_CREDIT_BUREAU_{p}" for p in ("HOUR", "DAY", "WEEK", "MON", "QRT", "YEAR")]
)
_EXTRA_INT_COLUMNS = ["REGION_RATING_CLIENT_W_CITY", "HOUR_APPR_PROCESS_START"] + [
    f"FLAG_DOCUMENT_{k}" for k in range(6, 22)
]


def _widen_synthetic_application_table(path: Path) -> None:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(11)
    frame = pd.read_csv(path)
    n = len(frame)
    for name in _EXTRA_FLOAT_COLUMNS:
        values = rng.uniform(0.0, 1.0, n)
        if name.startswith(("OBS_", "DEF_", "AMT_REQ_")) or name == "OWN_CAR_AGE":
            values = rng.integers(0, 8, n).astype(float)
        frame[name] = np.where(rng.uniform(size=n) < 0.3, np.nan, values)
    for name in _EXTRA_INT_COLUMNS:
        if name == "HOUR_APPR_PROCESS_START":
            frame[name] = rng.integers(0, 24, n)
        elif name == "REGION_RATING_CLIENT_W_CITY":
            frame[name] = rng.integers(1, 4, n)
        else:
            frame[name] = (rng.uniform(size=n) < 0.02).astype(int)
    frame.to_csv(path, index=False)


@pytest.fixture(scope="session")
def bundle_run(tmp_path_factory) -> Path:
    """A training run directory holding ``bundle_digests.json`` and ``bundles/``."""
    existing = os.environ.get("CRI_TEST_BUNDLE_RUN")
    if existing:
        return Path(existing).resolve()
    spec = importlib.util.spec_from_file_location("ml_test_conftest", ROOT / "ml" / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    from creditrisk_ml.config import PipelineConfig
    from creditrisk_ml.training import run_training

    data_dir = module.write_synthetic_dataset(tmp_path_factory.mktemp("synthetic") / "data")
    _widen_synthetic_application_table(data_dir / "application_train.csv")
    out = tmp_path_factory.mktemp("run")
    run_training(PipelineConfig(data_dir=data_dir, output_dir=out))
    return out


@pytest.fixture(scope="session")
def settings(database_url, bundle_run) -> Settings:
    return Settings(
        env="test",
        database_url=database_url,
        bundle_dir=bundle_run,
        jwt_secret="test-secret-not-for-production-use-0123456789",
        cors_origins=["http://localhost:5173"],
    )


@pytest.fixture(scope="session")
def factory(settings):
    upgrade_to_head(settings.database_url)
    return make_session_factory(settings.database_url)


@pytest.fixture(scope="session")
def runtime(settings) -> ModelRuntime:
    return ModelRuntime(settings.bundle_dir)


@pytest.fixture(scope="session", autouse=True)
def reference_data(factory, runtime, settings, bundle_run):
    """Reference data, users and registered models, once per session."""
    with factory() as session:
        session.execute(text(f"TRUNCATE {TRANSACTIONAL} RESTART IDENTITY CASCADE"))
        session.execute(text("TRUNCATE model_versions, risk_rule_sets, users CASCADE"))
        session.commit()
        ensure_reference_data(session)
        ensure_rule_set(session)
        admin = ensure_user(session, "admin", "Morgan Admin", PASSWORD, ROLE_ADMIN)
        ensure_user(session, "analyst", "Riley Analyst", PASSWORD, ROLE_ANALYST)
        ensure_user(session, "analyst2", "Sam Analyst", PASSWORD, ROLE_ANALYST)
        register_bundles_from_digests(session, runtime, bundle_run / "bundle_digests.json", admin)


@pytest.fixture(autouse=True)
def clean(factory):
    """Each test starts with no applications, applicants or history."""
    with factory() as session:
        session.execute(text(f"TRUNCATE {TRANSACTIONAL} RESTART IDENTITY CASCADE"))
        session.execute(text("ALTER SEQUENCE applicant_ref_seq RESTART"))
        session.execute(text("ALTER SEQUENCE application_ref_seq RESTART"))
        session.commit()
    yield


@pytest.fixture()
def app(settings, runtime):
    application = create_app(settings)
    application.state.runtime = runtime  # share loaded bundles across tests
    return application


@pytest.fixture()
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def login(client: TestClient, username: str, password: str = PASSWORD) -> dict:
    response = client.post("/api/v1/auth/token", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def analyst(client):
    return login(client, "analyst")


@pytest.fixture()
def analyst2(client):
    return login(client, "analyst2")


@pytest.fixture()
def admin(client):
    return login(client, "admin")


def form(**overrides) -> dict:
    base = {
        "purpose": "Vehicle",
        "credit_amount": 450000,
        "annuity": 24700,
        "goods_price": 405000,
        "annual_income": 180000,
        "age_years": 38,
        "employment": "employed",
        "years_employed": 6.5,
        "children": 1,
        "household_size": 3,
        "region_rating": 2,
        "years_at_address": 5,
        "years_since_id_issued": 4,
        "years_since_phone_change": 2,
        "external_score_1": 0.55,
        "external_score_2": 0.6,
        "external_score_3": 0.5,
    }
    base.update(overrides)
    return base


def submit(client, headers, profile="established_clean", **form_overrides):
    response = client.post(
        "/api/v1/applications",
        json={"form": form(**form_overrides), "history_profile_key": profile},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def make_application(client, analyst):
    def _make(profile="established_clean", headers=None, **form_overrides):
        return submit(client, headers or analyst, profile, **form_overrides)["application"]

    return _make
