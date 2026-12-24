"""The demonstration seed: deterministic, idempotent, scored by the loaded model, and honest about gaps."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text, update

from app.models import AssessmentModelResult, CreditAssessment, LoanApplication, ModelVersion, Recommendation
from app.seed import seed_applications, seed_users
from tests.conftest import PASSWORD, TRANSACTIONAL


def _seed(factory, runtime, settings, count):
    with factory() as session:
        users = seed_users(session, PASSWORD)
        stats = seed_applications(session, runtime, settings, users, count=count)
        session.commit()
        return stats


def _snapshot(factory):
    with factory() as session:
        return session.execute(
            select(
                CreditAssessment.risk_band, CreditAssessment.system_suggestion, CreditAssessment.champion_pd
            )
            .join(LoanApplication, LoanApplication.id == CreditAssessment.application_id)
            .order_by(LoanApplication.reference)
        ).all()


def test_seed_creates_scored_applications_with_activity(factory, runtime, settings):
    stats = _seed(factory, runtime, settings, 24)
    assert stats["created"] == 24 and stats["failed"] == 0
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(LoanApplication)) == 24
        assert session.scalar(select(func.count(func.distinct(CreditAssessment.application_id)))) == 24
        # Every score came from a registered model version, never a placeholder.
        registered = set(session.scalars(select(ModelVersion.id)))
        used = set(session.scalars(select(AssessmentModelResult.model_version_id)))
        assert used and used <= registered
        recommended = session.scalar(select(func.count()).select_from(Recommendation))
        assert recommended == stats["recommended"] + stats["info_requested"]


def test_seed_is_idempotent(factory, runtime, settings):
    first = _seed(factory, runtime, settings, 6)
    again = _seed(factory, runtime, settings, 6)
    assert first["created"] == 6
    assert again == {"created": 0, "skipped": 1}
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(LoanApplication)) == 6


def test_seed_is_deterministic(factory, runtime, settings):
    _seed(factory, runtime, settings, 8)
    one = _snapshot(factory)
    with factory() as session:
        session.execute(text(f"TRUNCATE {TRANSACTIONAL} RESTART IDENTITY CASCADE"))
        session.commit()
    _seed(factory, runtime, settings, 8)
    assert _snapshot(factory) == one and len(one) == 8


def test_seed_refuses_without_a_registered_model(factory, runtime, settings):
    with factory() as session:
        users = seed_users(session, PASSWORD)
        session.execute(update(ModelVersion).values(active=False))
        session.commit()
    try:
        with factory() as session:
            users = seed_users(session, PASSWORD)
            with pytest.raises(RuntimeError, match="No scoring model"):
                seed_applications(session, runtime, settings, users, count=2)
        with factory() as session:
            assert session.scalar(select(func.count()).select_from(LoanApplication)) == 0
    finally:
        with factory() as session:
            session.execute(update(ModelVersion).values(active=True))
            session.commit()
