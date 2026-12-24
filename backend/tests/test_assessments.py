"""Assessments: persistence, identity of models and rules, duplicates, supersession, failure and retry."""

from sqlalchemy import text

from conftest import form

API = "/api/v1"


def history(client, headers, app_id):
    return client.get(f"{API}/applications/{app_id}/assessments", headers=headers).json()


def test_assessment_is_persisted_with_model_and_rule_identity(client, analyst, make_application, factory):
    app = make_application()
    a = app["current_assessment"]
    detail = client.get(f"{API}/assessments/{a['id']}", headers=analyst).json()
    roles = {m["role"]: m for m in detail["model_results"]}
    assert set(roles) == {"champion", "challenger"}
    for m in roles.values():
        assert len(m["manifest_sha256"]) == 64 and m["model_version"] and 0 < m["pd"] < 1
    assert detail["estimated_pd"] == roles["champion"]["pd"]
    assert detail["credit_score"] == round(roles["champion"]["raw_score"])
    assert detail["rule_set_version"] == 1 and detail["feature_contract_version"]
    assert detail["system_suggestion"] in {"APPROVE", "REFER", "DECLINE"}
    assert (
        detail["rule_trace"]["flags"]
        and detail["rule_trace"]["suggestion"]["value"] == detail["system_suggestion"]
    )
    with factory() as session:
        row = session.execute(
            text("select model_set_hash, input_hash, is_current from credit_assessments")
        ).one()
    assert len(row.model_set_hash) == 64 and len(row.input_hash) == 64 and row.is_current


def test_second_opinion_never_sets_the_band_or_suggestion(client, analyst, make_application):
    a = make_application()["current_assessment"]
    detail = client.get(f"{API}/assessments/{a['id']}", headers=analyst).json()
    champion = next(m for m in detail["model_results"] if m["role"] == "champion")
    assert detail["estimated_pd"] == champion["pd"]
    assert a["second_opinion_pd"] is not None


def test_reassessing_unchanged_application_returns_the_existing_assessment(client, analyst, make_application):
    app = make_application()
    first = app["current_assessment"]["id"]
    again = client.post(f"{API}/applications/{app['id']}/assessments", headers=analyst)
    assert (
        again.status_code == 200
        and again.json()["created"] is False
        and again.json()["assessment"]["id"] == first
    )
    assert len(history(client, analyst, app["id"])) == 1


def test_changed_details_create_a_new_assessment_and_supersede_the_old(client, analyst, make_application):
    app = make_application()
    old = app["current_assessment"]["id"]
    r = client.put(
        f"{API}/applications/{app['id']}/details",
        headers=analyst,
        json={"form": form(annual_income=90000), "reason": "Income corrected from payslip"},
    )
    assert r.status_code == 200 and r.json()["scoring"] == "completed"
    items = history(client, analyst, app["id"])
    assert len(items) == 2
    current = [i for i in items if i["is_current"]]
    assert len(current) == 1 and current[0]["id"] != old
    assert next(i for i in items if i["id"] == old)["is_current"] is False
    events = client.get(f"{API}/applications/{app['id']}/history", headers=analyst).json()
    update = next(e for e in events if e["event_type"] == "DETAILS_UPDATED")
    assert update["note"] == "Income corrected from payslip" and update["details"]["changed_fields"] == [
        "annual_income"
    ]
    assert "90000" not in str(update["details"])  # field names only, never values


def test_returning_to_earlier_inputs_reactivates_the_earlier_assessment(client, analyst, make_application):
    app = make_application()
    first = app["current_assessment"]["id"]
    client.put(
        f"{API}/applications/{app['id']}/details",
        headers=analyst,
        json={"form": form(annual_income=90000), "reason": "Correction one"},
    )
    r = client.put(
        f"{API}/applications/{app['id']}/details",
        headers=analyst,
        json={"form": form(), "reason": "Correction reverted"},
    )
    assert r.json()["application"]["current_assessment"]["id"] == first
    items = history(client, analyst, app["id"])
    assert len(items) == 2 and [i["is_current"] for i in items if i["id"] == first] == [True]


def test_new_rule_set_version_creates_a_new_assessment(client, analyst, admin, make_application):
    app = make_application()
    old = app["current_assessment"]
    rules = client.get(f"{API}/rule-sets", headers=admin).json()
    rule = next(r for r in rules if r["active"])
    document = dict(rule["document"], suggestion={"approve_pd_max": 0.01, "decline_pd_min": 0.02})
    created = client.post(f"{API}/rule-sets", headers=admin, json={"document": document}).json()
    assert created["version"] == max(r["version"] for r in rules) + 1 and created["active"] is False
    try:
        client.post(f"{API}/rule-sets/{created['id']}/activate", headers=admin)
        r = client.post(f"{API}/applications/{app['id']}/assessments", headers=analyst)
        assert r.status_code == 201 and r.json()["assessment"]["rule_set_version"] == created["version"]
        assert (
            r.json()["assessment"]["estimated_pd"] == old["estimated_pd"]
        )  # same models, same inputs: same PD
        assert r.json()["assessment"]["system_suggestion"] == "DECLINE"  # new thresholds
    finally:
        client.post(f"{API}/rule-sets/{rule['id']}/activate", headers=admin)


def test_scoring_failure_is_visible_and_retryable(client, analyst, make_application, runtime, factory):
    # Break the champion's registered digest; scoring must become unavailable, never silently pass.
    with factory() as session:
        good = session.execute(
            text("select id, manifest_sha256 from model_versions where role='champion' and active")
        ).one()
        session.execute(
            text("update model_versions set manifest_sha256 = :d where id = :i"),
            {"d": "0" * 64, "i": good.id},
        )
        session.commit()
    try:
        r = client.post(
            f"{API}/applications", headers=analyst, json={"form": form(), "history_profile_key": "thin_file"}
        )
        assert r.status_code == 201 and r.json()["scoring"] == "failed" and r.json()["scoring_message"]
        app = r.json()["application"]
        assert app["status"] == "SCORING_FAILED" and app["current_assessment"] is None
        blocked = client.post(f"{API}/applications/{app['id']}/assessments", headers=analyst)
        assert blocked.status_code == 503 and blocked.json()["code"] == "MODEL_UNAVAILABLE"
    finally:
        with factory() as session:
            session.execute(
                text("update model_versions set manifest_sha256 = :d where id = :i"),
                {"d": good.manifest_sha256, "i": good.id},
            )
            session.commit()
    ok = client.post(f"{API}/applications/{app['id']}/assessments", headers=analyst)
    assert ok.status_code == 201 and ok.json()["application_status"] == "AWAITING_REVIEW"
    events = [
        e["event_type"] for e in client.get(f"{API}/applications/{app['id']}/history", headers=analyst).json()
    ]
    assert "SCORING_FAILED" in events and events.count("ASSESSED") == 1


def test_no_automated_outcome_even_for_the_lowest_risk(client, analyst, make_application):
    """D2: every application waits for an analyst, whatever the suggestion."""
    apps = [
        make_application(
            external_score_1=0.9,
            external_score_2=0.85,
            external_score_3=0.9,
            annual_income=400000,
            credit_amount=150000,
            annuity=9000,
            goods_price=140000,
        ),
        make_application(
            profile="heavy_credit_use", external_score_1=0.1, external_score_2=0.1, external_score_3=0.1
        ),
    ]
    suggestions = {a["current_assessment"]["system_suggestion"] for a in apps}
    for a in apps:
        assert a["status"] == "AWAITING_REVIEW" and a["latest_recommendation"] is None
    queue = client.get(f"{API}/review-queue", headers=analyst).json()
    assert queue["total"] == 2 and suggestions  # both queued, none decided


def test_out_of_range_values_are_reported_not_rejected(client, analyst):
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={
            "form": form(annual_income=300_000_000, credit_amount=9_000_000, annuity=900_000),
            "history_profile_key": "thin_file",
        },
    )
    assert r.status_code == 201 and r.json()["scoring"] == "completed"
    detail = client.get(
        f"{API}/assessments/{r.json()['application']['current_assessment']['id']}", headers=analyst
    ).json()
    assert any(m["out_of_range_features"] for m in detail["model_results"])
