"""Migrations and the database-level guarantees: insert-only history."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.migrate import downgrade_to_base, upgrade_to_head

TABLES = {
    "users",
    "applicants",
    "loan_applications",
    "credit_history_snapshots",
    "demo_history_profiles",
    "model_versions",
    "risk_rule_sets",
    "credit_assessments",
    "assessment_model_results",
    "override_reasons",
    "recommendations",
    "review_events",
    "alembic_version",
}


def test_schema_has_expected_tables(factory):
    with factory() as session:
        names = {
            r[0] for r in session.execute(text("select tablename from pg_tables where schemaname='public'"))
        }
    assert TABLES <= names


def test_migration_round_trip_on_a_scratch_database(database_url):
    base, _, name = database_url.rpartition("/")
    scratch = "cri_migration_scratch"
    admin = create_engine(base + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {scratch}"))
        conn.execute(text(f"CREATE DATABASE {scratch}"))
    try:
        url = f"{base}/{scratch}"
        upgrade_to_head(url)
        engine = create_engine(url)
        with engine.connect() as conn:
            assert TABLES <= {
                r[0] for r in conn.execute(text("select tablename from pg_tables where schemaname='public'"))
            }
        downgrade_to_base(url)
        with engine.connect() as conn:
            left = {
                r[0] for r in conn.execute(text("select tablename from pg_tables where schemaname='public'"))
            }
        assert left <= {"alembic_version"}
        upgrade_to_head(url)  # and up again
        engine.dispose()
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {scratch}"))


def _complete_review(client, analyst, make_application):
    app = make_application()
    client.post(f"/api/v1/applications/{app['id']}/take", headers=analyst)
    rec = client.post(
        f"/api/v1/applications/{app['id']}/recommendations",
        headers=analyst,
        json={
            "assessment_id": app["current_assessment"]["id"],
            "recommendation": "REQUEST_INFORMATION",
            "notes": "Need payslips.",
        },
    )
    assert rec.status_code == 201, rec.text
    return app


@pytest.mark.parametrize(
    "statement",
    [
        "update recommendations set notes = 'edited'",
        "delete from recommendations",
        "update review_events set note = 'edited'",
        "delete from review_events",
        "update assessment_model_results set pd = 0.5",
        "delete from assessment_model_results",
        "update credit_assessments set champion_pd = 0.5",
        "update credit_assessments set risk_band = case when risk_band = 'A' then 'B' else 'A' end",
        "delete from credit_assessments",
    ],
)
def test_history_cannot_be_rewritten(client, analyst, make_application, factory, statement):
    _complete_review(client, analyst, make_application)
    with factory() as session:
        with pytest.raises(DBAPIError, match="insert-only"):
            session.execute(text(statement))
        session.rollback()


def test_only_current_flag_may_change_on_an_assessment(client, analyst, make_application, factory):
    _complete_review(client, analyst, make_application)
    with factory() as session:
        session.execute(text("update credit_assessments set is_current = false"))
        session.rollback()


def test_one_current_assessment_per_application_is_enforced_by_the_database(
    client, analyst, make_application, factory
):
    app = make_application()
    with factory() as session:
        with pytest.raises(DBAPIError):
            session.execute(
                text("""
                insert into credit_assessments (id, application_id, input_hash, model_set_hash, contract_version,
                  completeness, segments, champion_pd, credit_score, rule_set_id, risk_band, review_flags,
                  system_suggestion, priority_key, rule_trace, is_current)
                select gen_random_uuid(), application_id, 'other', model_set_hash, contract_version, completeness,
                  segments, champion_pd, credit_score, rule_set_id, risk_band, review_flags, system_suggestion,
                  priority_key, rule_trace, true
                from credit_assessments where application_id = :a
            """),
                {"a": app["id"]},
            )
        session.rollback()
