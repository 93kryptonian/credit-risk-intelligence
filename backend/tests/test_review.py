"""Review workflow: queue, taking, notes, recommendations, overrides, history."""

import pytest
from sqlalchemy import text

from conftest import form

API = "/api/v1"


def take(client, headers, app_id):
    return client.post(f"{API}/applications/{app_id}/take", headers=headers)


def recommend(client, headers, app, recommendation, **extra):
    body = {"assessment_id": app["current_assessment"]["id"], "recommendation": recommendation, **extra}
    return client.post(f"{API}/applications/{app['id']}/recommendations", headers=headers, json=body)


def opposite(suggestion):
    return {"APPROVE": "DECLINE", "DECLINE": "APPROVE"}[suggestion]


@pytest.fixture()
def low_risk(make_application):
    return make_application(
        external_score_1=0.9,
        external_score_2=0.85,
        external_score_3=0.9,
        annual_income=450000,
        credit_amount=120000,
        annuity=8000,
        goods_price=115000,
        years_employed=12,
    )


@pytest.fixture()
def high_risk(make_application):
    return make_application(
        profile="heavy_credit_use",
        external_score_1=0.08,
        external_score_2=0.1,
        external_score_3=0.1,
        annual_income=60000,
        credit_amount=700000,
        annuity=45000,
        goods_price=650000,
    )


def test_queue_orders_flagged_first_then_riskier(client, analyst, make_application, low_risk, high_risk):
    flagged = make_application(profile="thin_file")
    items = client.get(f"{API}/review-queue", headers=analyst).json()["items"]
    refs = [i["reference"] for i in items]
    assert refs[0] == flagged["reference"] and items[0]["review_flags"]
    unflagged = [i for i in items if not i["review_flags"]]
    pds = [i["estimated_pd"] for i in unflagged]
    assert pds == sorted(pds, reverse=True)
    assert set(refs) == {low_risk["reference"], high_risk["reference"], flagged["reference"]}


def test_take_release_and_exclusive_hold(client, analyst, analyst2, low_risk):
    taken = take(client, analyst, low_risk["id"])
    assert (
        taken.status_code == 200
        and taken.json()["status"] == "IN_REVIEW"
        and taken.json()["assigned_to"] == "Riley Analyst"
    )
    assert take(client, analyst, low_risk["id"]).status_code == 200  # idempotent for the holder
    other = take(client, analyst2, low_risk["id"])
    assert other.status_code == 409 and other.json()["code"] == "APPLICATION_ALREADY_TAKEN"
    assert client.post(f"{API}/applications/{low_risk['id']}/release", headers=analyst2).status_code == 409
    assert client.get(f"{API}/review-queue", headers=analyst).json()["total"] == 0  # no longer waiting
    released = client.post(f"{API}/applications/{low_risk['id']}/release", headers=analyst)
    assert released.json()["status"] == "AWAITING_REVIEW" and released.json()["assigned_to"] is None
    assert take(client, analyst2, low_risk["id"]).status_code == 200


def test_recommendation_requires_taking_the_application_first(client, analyst, low_risk):
    r = recommend(client, analyst, low_risk, "APPROVE")
    assert r.status_code == 409 and r.json()["code"] == "INVALID_STATUS_TRANSITION"


def test_only_the_holder_can_recommend(client, analyst, analyst2, low_risk):
    take(client, analyst, low_risk["id"])
    assert recommend(client, analyst2, low_risk, "APPROVE").status_code == 409


def test_following_the_suggestion_needs_no_justification(client, analyst, low_risk):
    suggestion = low_risk["current_assessment"]["system_suggestion"]
    take(client, analyst, low_risk["id"])
    choice = {"APPROVE": "APPROVE", "DECLINE": "DECLINE"}.get(suggestion, "APPROVE")
    r = recommend(client, analyst, low_risk, choice, notes="Checked the file.")
    assert (
        r.status_code == 201 and r.json()["is_override"] is False and r.json()["analyst"] == "Riley Analyst"
    )
    after = client.get(f"{API}/applications/{low_risk['id']}", headers=analyst).json()
    assert after["status"] == "RECOMMENDATION_RECORDED" and after["assigned_to"] is None
    assert after["latest_recommendation"]["recommendation"] == choice


@pytest.mark.parametrize("fixture", ["low_risk", "high_risk"])
def test_departing_from_the_suggestion_requires_reason_and_written_justification(
    client, analyst, request, fixture
):
    app = request.getfixturevalue(fixture)
    suggestion = app["current_assessment"]["system_suggestion"]
    if suggestion == "REFER":
        pytest.skip("a refer suggestion has no opposite; covered separately")
    take(client, analyst, app["id"])
    against = opposite(suggestion)
    missing = recommend(client, analyst, app, against)
    assert missing.status_code == 422 and missing.json()["code"] == "OVERRIDE_JUSTIFICATION_REQUIRED"
    assert {e["field"] for e in missing.json()["errors"]} == {"override_reason_code", "justification"}
    short = recommend(client, analyst, app, against, override_reason_code="OTHER", justification="no")
    assert short.status_code == 422 and {e["field"] for e in short.json()["errors"]} == {"justification"}
    blank = recommend(client, analyst, app, against, override_reason_code="OTHER", justification="          ")
    assert blank.status_code == 422
    bad_code = recommend(
        client,
        analyst,
        app,
        against,
        override_reason_code="NOT_A_REASON",
        justification="Reviewed the full file in detail.",
    )
    assert bad_code.status_code == 422 and {e["field"] for e in bad_code.json()["errors"]} == {
        "override_reason_code"
    }
    assert (
        client.get(f"{API}/applications/{app['id']}", headers=analyst).json()["status"] == "IN_REVIEW"
    )  # nothing recorded
    ok = recommend(
        client,
        analyst,
        app,
        against,
        override_reason_code="MODEL_LIMITATION",
        justification="Estimate rests on missing external scores.",
    )
    assert ok.status_code == 201 and ok.json()["is_override"] is True
    assert ok.json()["override_reason"] == "Model limitation" and ok.json()["system_suggestion"] == suggestion


def test_any_choice_against_a_refer_suggestion_is_analyst_judgement(client, analyst, make_application):
    app = make_application(profile="thin_file")  # flagged, so the suggestion cannot be APPROVE
    assert app["current_assessment"]["system_suggestion"] == "REFER"
    take(client, analyst, app["id"])
    r = recommend(client, analyst, app, "DECLINE", notes="Not enough history to support the amount.")
    assert r.status_code == 201 and r.json()["is_override"] is False


def test_request_information_needs_a_note_and_reopens_on_update(client, analyst, make_application):
    app = make_application()
    take(client, analyst, app["id"])
    assert recommend(client, analyst, app, "REQUEST_INFORMATION").status_code == 422
    r = recommend(
        client, analyst, app, "REQUEST_INFORMATION", notes="Please provide the last three payslips."
    )
    assert r.status_code == 201 and r.json()["is_override"] is False
    state = client.get(f"{API}/applications/{app['id']}", headers=analyst).json()
    assert state["status"] == "INFORMATION_REQUESTED" and state["assigned_to"] is None
    update = client.put(
        f"{API}/applications/{app['id']}/details",
        headers=analyst,
        json={"form": form(annual_income=95000), "reason": "Payslips received"},
    )
    assert update.status_code == 200 and update.json()["application"]["status"] == "AWAITING_REVIEW"
    assert update.json()["application"]["current_assessment"]["id"] != app["current_assessment"]["id"]
    events = [
        e["event_type"] for e in client.get(f"{API}/applications/{app['id']}/history", headers=analyst).json()
    ]
    assert {"INFORMATION_RECEIVED", "DETAILS_UPDATED", "RECOMMENDATION_RECORDED"} <= set(events)


def test_recommendation_on_a_superseded_assessment_is_refused(client, analyst, make_application):
    app = make_application()
    take(client, analyst, app["id"])
    client.put(
        f"{API}/applications/{app['id']}/details",
        headers=analyst,
        json={"form": form(annual_income=70000), "reason": "Income corrected"},
    )
    r = recommend(
        client, analyst, app, "REQUEST_INFORMATION", notes="Checking."
    )  # still the old assessment id
    assert r.status_code == 409 and r.json()["code"] == "ASSESSMENT_SUPERSEDED"


def test_a_recorded_recommendation_closes_the_application(client, analyst, low_risk):
    take(client, analyst, low_risk["id"])
    suggestion = low_risk["current_assessment"]["system_suggestion"]
    recommend(client, analyst, low_risk, "APPROVE" if suggestion != "DECLINE" else "DECLINE")
    r = client.put(
        f"{API}/applications/{low_risk['id']}/details",
        headers=analyst,
        json={"form": form(annual_income=70000), "reason": "Late change"},
    )
    assert r.status_code == 409
    assert take(client, analyst, low_risk["id"]).status_code == 409


def test_notes_and_history_are_append_only_and_attributed(client, analyst, analyst2, low_risk, factory):
    take(client, analyst, low_risk["id"])
    n1 = client.post(
        f"{API}/applications/{low_risk['id']}/notes", headers=analyst, json={"text": "Called the employer."}
    )
    n2 = client.post(
        f"{API}/applications/{low_risk['id']}/notes", headers=analyst2, json={"text": "Second pair of eyes."}
    )
    assert (
        n1.status_code == n2.status_code == 201
        and n1.json()["actor"] == "Riley Analyst"
        and n2.json()["actor"] == "Sam Analyst"
    )
    assert (
        client.post(
            f"{API}/applications/{low_risk['id']}/notes", headers=analyst, json={"text": "   "}
        ).status_code
        == 422
    )
    events = client.get(f"{API}/applications/{low_risk['id']}/history", headers=analyst).json()
    kinds = [e["event_type"] for e in reversed(events)]
    assert kinds == ["SUBMITTED", "ASSESSED", "TAKEN", "NOTE_ADDED", "NOTE_ADDED"]
    assert all(e["occurred_at"] for e in events) and events[0]["id"] > events[-1]["id"]
    # No endpoint edits or removes history.
    for method in ("put", "patch", "delete"):
        assert getattr(client, method)(
            f"{API}/applications/{low_risk['id']}/history", headers=analyst
        ).status_code in (404, 405)
    with factory() as session:
        assert session.execute(text("select count(*) from review_events")).scalar() == 5


def test_history_records_the_model_and_rule_versions_with_the_recommendation(client, analyst, low_risk):
    take(client, analyst, low_risk["id"])
    suggestion = low_risk["current_assessment"]["system_suggestion"]
    recommend(client, analyst, low_risk, "DECLINE" if suggestion == "DECLINE" else "APPROVE", notes="ok")
    events = client.get(f"{API}/applications/{low_risk['id']}/history", headers=analyst).json()
    assessed = next(e for e in events if e["event_type"] == "ASSESSED")
    assert assessed["details"]["rule_set_version"] == 1 and set(assessed["details"]["models"]) == {
        "champion",
        "challenger",
    }
    decided = next(e for e in events if e["event_type"] == "RECOMMENDATION_RECORDED")
    assert (
        decided["assessment_id"] == low_risk["current_assessment"]["id"]
        and "system_suggestion" in decided["details"]
    )


def test_administrator_cannot_work_cases(client, admin, low_risk):
    assert take(client, admin, low_risk["id"]).status_code == 403
    assert client.get(f"{API}/applications/{low_risk['id']}", headers=admin).status_code == 200  # read-only
