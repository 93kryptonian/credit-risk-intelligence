"""Applicants and applications: submission through the form, validation, retrieval, search."""

from conftest import form, submit

API = "/api/v1"


def test_submit_with_form_and_history_profile(client, analyst):
    result = submit(client, analyst)
    app = result["application"]
    assert result["scoring"] == "completed"
    assert app["reference"] == "APP-000001" and app["applicant"]["external_ref"] == "APL-000001"
    assert app["status"] == "AWAITING_REVIEW" and app["synthetic"] is True
    assert app["history_source"] == "demo_profile:established_clean"
    assert app["history_summary"]["available"] and app["history_summary"]["items"]
    assert app["current_assessment"]["estimated_pd"] is not None
    assert 0 <= app["information_provided"] <= 1


def test_history_profile_values_are_copied_not_linked(client, analyst, factory):
    from sqlalchemy import text

    app = submit(client, analyst)["application"]
    with factory() as session:
        before = session.execute(
            text("select aggregates->>'BURO_COUNT' from credit_history_snapshots")
        ).scalar()
        session.execute(
            text(
                "update demo_history_profiles set aggregates = jsonb_set(aggregates, '{BURO_COUNT}', '99') where profile_key = 'established_clean'"
            )
        )
        session.commit()
        after = session.execute(
            text("select aggregates->>'BURO_COUNT' from credit_history_snapshots")
        ).scalar()
        session.execute(
            text(
                "update demo_history_profiles set aggregates = jsonb_set(aggregates, '{BURO_COUNT}', :v) where profile_key = 'established_clean'"
            ),
            {"v": before},
        )
        session.commit()
    assert before == after == "6" and app["history_source"].startswith("demo_profile:")


def test_analyst_never_supplies_the_model_features(client, analyst, factory):
    """The form has ~20 fields; the stored record is the full contract."""
    submit(client, analyst)
    from sqlalchemy import text

    with factory() as session:
        keys = session.execute(text("select jsonb_object_keys(attributes) from loan_applications")).all()
    assert len(form()) < 25 and len(keys) > 40


def test_validation_errors_are_field_level_and_plain(client, analyst):
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={"form": form(annual_income=-5, age_years=12), "history_profile_key": "thin_file"},
    )
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"
    fields = {e["field"] for e in r.json()["errors"]}
    assert {"form.annual_income", "form.age_years"} <= fields
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={"form": form(employment="employed", years_employed=None), "history_profile_key": "thin_file"},
    )
    assert r.status_code == 422 and any("years_employed" in e["message"] for e in r.json()["errors"])
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={"form": form(children=3, household_size=2), "history_profile_key": "thin_file"},
    )
    assert r.status_code == 422


def test_history_must_be_chosen_exactly_once(client, analyst):
    none = client.post(f"{API}/applications", headers=analyst, json={"form": form()})
    assert none.status_code == 422 and none.json()["code"] == "HISTORY_REQUIRED"
    both = client.post(
        f"{API}/applications",
        headers=analyst,
        json={
            "form": form(),
            "history_profile_key": "thin_file",
            "history_snapshot": {"as_of": "2020-01-01T00:00:00Z", "aggregates": {}},
        },
    )
    assert both.status_code == 422 and both.json()["code"] == "HISTORY_REQUIRED"
    unknown = client.post(
        f"{API}/applications", headers=analyst, json={"form": form(), "history_profile_key": "nope"}
    )
    assert unknown.status_code == 422 and unknown.json()["code"] == "UNKNOWN_HISTORY_PROFILE"


def test_snapshot_cannot_be_after_submission(client, analyst):
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={
            "form": form(),
            "submitted_at": "2024-01-01T00:00:00Z",
            "history_snapshot": {"as_of": "2024-06-01T00:00:00Z", "aggregates": {}},
        },
    )
    assert r.status_code == 422 and r.json()["code"] == "SNAPSHOT_AFTER_SUBMISSION"


def test_full_contract_path_for_integrations(client, analyst):
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={
            "form": form(),
            "attribute_overrides": {"AMT_REQ_CREDIT_BUREAU_YEAR": 2},
            "history_snapshot": {
                "as_of": "2024-01-01T00:00:00Z",
                "source": "integration",
                "aggregates": {"BURO_COUNT": 3, "BURO_ACTIVE_COUNT": 1},
            },
            "submitted_at": "2024-02-01T00:00:00Z",
        },
    )
    assert r.status_code == 201 and r.json()["application"]["history_source"] == "integration"


def test_unknown_contract_field_is_reported_not_ignored(client, analyst):
    r = client.post(
        f"{API}/applications",
        headers=analyst,
        json={"form": form(), "history_profile_key": "thin_file", "attribute_overrides": {"NOT_A_FIELD": 1}},
    )
    assert r.status_code == 201  # the application is kept ...
    assert (
        r.json()["scoring"] == "failed" and r.json()["application"]["status"] == "SCORING_FAILED"
    )  # ... and visibly failed


def test_retrieve_and_404(client, analyst, make_application):
    app = make_application()
    assert (
        client.get(f"{API}/applications/{app['id']}", headers=analyst).json()["reference"] == app["reference"]
    )
    assert (
        client.get(f"{API}/applications/00000000-0000-0000-0000-000000000009", headers=analyst).status_code
        == 404
    )
    assert (
        client.get(f"{API}/applicants/{app['applicant']['id']}", headers=analyst).json()["external_ref"]
        == "APL-000001"
    )


def test_list_search_filter_sort_paginate(client, analyst, make_application):
    a = make_application(
        annual_income=60000, credit_amount=100000, annuity=9000, goods_price=95000, purpose="Education"
    )
    b = make_application(
        profile="heavy_credit_use",
        credit_amount=900000,
        annuity=50000,
        annual_income=120000,
        goods_price=850000,
        external_score_1=0.2,
        external_score_2=0.25,
        external_score_3=0.2,
    )
    c = make_application(profile="thin_file", purpose="Education")
    listing = client.get(f"{API}/applications", headers=analyst).json()
    assert listing["total"] == 3 and {i["reference"] for i in listing["items"]} == {
        a["reference"],
        b["reference"],
        c["reference"],
    }
    assert listing["items"][0]["estimated_pd"] is not None and listing["items"][0][
        "applicant_ref"
    ].startswith("APL-")
    assert (
        client.get(f"{API}/applications", params={"q": a["reference"]}, headers=analyst).json()["total"] == 1
    )
    assert client.get(f"{API}/applications", params={"q": "education"}, headers=analyst).json()["total"] == 2
    assert (
        client.get(f"{API}/applications", params={"flagged": True}, headers=analyst).json()["total"] >= 1
    )  # the thin file
    by_amount = client.get(
        f"{API}/applications", params={"sort": "credit_amount", "direction": "desc"}, headers=analyst
    ).json()["items"]
    assert by_amount[0]["reference"] == b["reference"]
    by_pd = client.get(
        f"{API}/applications", params={"sort": "estimated_pd", "direction": "asc"}, headers=analyst
    ).json()["items"]
    pds = [i["estimated_pd"] for i in by_pd]
    assert pds == sorted(pds)
    page = client.get(f"{API}/applications", params={"limit": 2, "offset": 2}, headers=analyst).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get(f"{API}/applications", params={"status": "NOPE"}, headers=analyst).status_code == 422
    assert client.get(f"{API}/applications", params={"sort": "password"}, headers=analyst).status_code == 422
    band = by_pd[0]["risk_band"]
    assert all(
        i["risk_band"] == band
        for i in client.get(f"{API}/applications", params={"risk_band": band}, headers=analyst).json()[
            "items"
        ]
    )


def test_references_and_profiles_endpoints(client, analyst):
    profiles = client.get(f"{API}/demo/history-profiles", headers=analyst).json()
    assert {p["profile_key"] for p in profiles} >= {"established_clean", "thin_file"}
    assert all(p["label"] and p["description"] for p in profiles)
    reasons = client.get(f"{API}/override-reasons", headers=analyst).json()
    assert [r["description"] for r in reasons] == [
        "Additional information received",
        "Data correction",
        "Policy exception",
        "Model limitation",
        "Other",
    ]
