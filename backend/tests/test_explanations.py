"""Explanations and reason codes through the API."""

import math

import pytest

from conftest import submit

API = "/api/v1"
BARRED = {"AGE_YEARS", "DAYS_BIRTH", "EMPLOYED_RATIO", "AGE_AT_FIRST_JOB"}
PENDING = {"REGION_RATING_CLIENT", "REGION_RATING_CLIENT_W_CITY", "CNT_CHILDREN", "CNT_FAM_MEMBERS"}


def explanation(client, headers, scored):
    return client.get(
        f"{API}/assessments/{scored['current_assessment']['id']}/explanation", headers=headers
    ).json()


@pytest.fixture()
def scored(make_application):
    return make_application(
        profile="recent_late_payments", external_score_1=0.25, external_score_2=0.3, external_score_3=0.28
    )


def test_scorecard_reconstructs_the_score_exactly(client, analyst, scored):
    e = explanation(client, analyst, scored)["models"]["champion"]["explanation"]
    assert e["method"] == "scorecard_points" and e["unit"] == "points"
    total = e["baseline"] + sum(c["amount"] for c in e["contributions"])
    assert math.isclose(total, e["explained_output"], abs_tol=1e-9) and e["reconstruction_error"] == 0
    detail = client.get(f"{API}/assessments/{scored['current_assessment']['id']}", headers=analyst).json()
    assert (
        e["explained_output"]
        == next(m for m in detail["model_results"] if m["role"] == "champion")["raw_score"]
    )


def test_tree_shap_reconstructs_the_raw_model_output(client, analyst, scored):
    e = explanation(client, analyst, scored)["models"]["challenger"]["explanation"]
    assert e["method"] == "tree_shap" and e["unit"] == "log-odds"
    total = e["baseline"] + sum(c["amount"] for c in e["contributions"])
    assert math.isclose(total, e["explained_output"], abs_tol=1e-3) and e["reconstruction_error"] <= 1e-3
    detail = client.get(f"{API}/assessments/{scored['current_assessment']['id']}", headers=analyst).json()
    raw = next(m for m in detail["model_results"] if m["role"] == "challenger")["raw_score"]
    assert math.isclose(
        1 / (1 + math.exp(-e["explained_output"])), raw, abs_tol=1e-6
    )  # margin of the uncalibrated probability
    assert "calibrat" in e["output_space"] or "uncalibrated" in e["output_space"]


def test_direction_semantics(client, analyst, scored):
    models = explanation(client, analyst, scored)["models"]
    for c in models["champion"]["explanation"]["contributions"]:  # higher points lower risk
        assert c["direction"] == (
            "raises_risk" if c["amount"] < 0 else "lowers_risk" if c["amount"] > 0 else "neutral"
        )
    for c in models["challenger"]["explanation"]["contributions"]:  # positive log-odds raise risk
        assert c["direction"] == (
            "raises_risk" if c["amount"] > 0 else "lowers_risk" if c["amount"] < 0 else "neutral"
        )


def test_barred_features_stay_visible_but_are_never_reasons(client, analyst, scored):
    payload = explanation(client, analyst, scored)["models"]
    contributions = {c["feature"]: c for c in payload["champion"]["explanation"]["contributions"]}
    present = BARRED & set(contributions)
    assert present, "the scorecard of record uses age and age-derived inputs"
    for name in present | (PENDING & set(contributions)):
        assert contributions[name]["reason_eligible"] is False  # visible, marked, not offered
    sources = {s["feature"] for r in payload["champion"]["reason_codes"]["codes"] for s in r["sources"]}
    assert not sources & (BARRED | PENDING)
    assert all(contributions[f]["reason_eligible"] for f in sources)


def test_reason_codes_are_deterministic_and_ordered(client, analyst, scored):
    first = explanation(client, analyst, scored)["models"]["champion"]["reason_codes"]
    second = explanation(client, analyst, scored)["models"]["champion"]["reason_codes"]
    assert first == second and first["catalog_version"] and first["eligibility_version"]
    amounts = [r["amount"] for r in first["codes"]]
    assert amounts == sorted(amounts) and all(a < 0 for a in amounts)
    assert len({r["code"] for r in first["codes"]}) == len(first["codes"]) <= 4
    for r in first["codes"]:
        assert r["text"] and all(s["label"] for s in r["sources"])


def test_the_second_opinion_carries_no_reason_codes(client, analyst, scored):
    assert explanation(client, analyst, scored)["models"]["challenger"]["reason_codes"] is None


def test_identical_inputs_give_identical_explanations(client, analyst):
    a = submit(client, analyst)["application"]
    b = submit(client, analyst)["application"]
    ea, eb = explanation(client, analyst, a)["models"], explanation(client, analyst, b)["models"]
    for role in ("champion", "challenger"):
        assert [(c["feature"], c["amount"]) for c in ea[role]["explanation"]["contributions"]] == [
            (c["feature"], c["amount"]) for c in eb[role]["explanation"]["contributions"]
        ]


def test_every_model_feature_is_explained_with_a_plain_label(client, analyst, scored):
    for role in ("champion", "challenger"):
        e = explanation(client, analyst, scored)["models"][role]["explanation"]
        assert e["model_id"] and e["bundle_manifest_sha256"] and e["feature_contract_version"]
        assert all(c["label"] and c["value_kind"] for c in e["contributions"])
    champion = explanation(client, analyst, scored)["models"]["champion"]["explanation"]["contributions"]
    assert all(c["detail"]["points"] is not None and c["detail"]["band"] for c in champion)


def test_explanation_is_stored_not_recomputed(client, analyst, scored, factory):
    """The screen shows what was produced at assessment time, even if the rules change later."""
    from sqlalchemy import text

    before = explanation(client, analyst, scored)
    with factory() as session:
        stored = session.execute(text("select count(*) from assessment_model_results")).scalar()
    assert stored == 2 and before["models"]["champion"]["explanation"]["explained_at"]
