"""Dashboard and portfolio endpoints."""

from conftest import form

API = "/api/v1"


def test_empty_portfolio_returns_zeros_not_errors(client, analyst):
    d = client.get(f"{API}/dashboard/summary", headers=analyst).json()
    assert d["totals"]["applications"] == 0 and d["recent_applications"] == [] and len(d["trend"]) == 30
    p = client.get(f"{API}/portfolio/summary", headers=analyst).json()
    assert p["indicators"]["assessed_applications"] == 0 and p["outcomes"]["total_recommendations"] == 0
    assert len(p["risk_distribution"]) == 5


def test_dashboard_counts_match_the_data(client, analyst, make_application):
    apps = [make_application() for _ in range(3)]
    make_application(profile="thin_file")
    client.post(f"{API}/applications/{apps[0]['id']}/take", headers=analyst)
    d = client.get(f"{API}/dashboard/summary", headers=analyst).json()
    t = d["totals"]
    assert t["applications"] == 4 and t["pending_review"] == 3 and t["in_review"] == 1
    assert t["completed_assessments"] == 4 and t["completed_reviews"] == 0
    assert sum(b["count"] for b in d["risk_distribution"]) == 4
    assert abs(sum(b["share"] for b in d["risk_distribution"]) - 1) < 1e-9
    assert sum(x["applications"] for x in d["trend"]) == 4
    assert len(d["recent_applications"]) == 4 and d["attention"]
    assert any(a["kind"] == "flagged" for a in d["attention"])
    assert d["oldest_waiting_since"]


def test_portfolio_outcomes_and_overrides(client, analyst, make_application):
    a = make_application(
        external_score_1=0.9,
        external_score_2=0.9,
        external_score_3=0.9,
        annual_income=500000,
        credit_amount=100000,
        annuity=7000,
        goods_price=95000,
    )
    b = make_application(
        profile="heavy_credit_use",
        external_score_1=0.05,
        external_score_2=0.1,
        external_score_3=0.1,
        annual_income=50000,
        credit_amount=800000,
        annuity=60000,
        goods_price=700000,
    )
    c = make_application(profile="thin_file")
    for app in (a, b, c):
        client.post(f"{API}/applications/{app['id']}/take", headers=analyst)

    def rec(app, recommendation, **extra):
        return client.post(
            f"{API}/applications/{app['id']}/recommendations",
            headers=analyst,
            json={
                "assessment_id": app["current_assessment"]["id"],
                "recommendation": recommendation,
                **extra,
            },
        )

    sa, sb = a["current_assessment"]["system_suggestion"], b["current_assessment"]["system_suggestion"]
    follow = lambda s: s if s in ("APPROVE", "DECLINE") else "APPROVE"  # noqa: E731
    rec(a, follow(sa), notes="ok")
    against = {"APPROVE": "DECLINE", "DECLINE": "APPROVE"}.get(sb)
    if against:
        assert (
            rec(
                b,
                against,
                override_reason_code="POLICY_EXCEPTION",
                justification="Exception agreed with the portfolio lead.",
            ).status_code
            == 201
        )
    else:
        rec(b, "APPROVE", notes="ok")
    rec(c, "REQUEST_INFORMATION", notes="Need history details.")
    o = client.get(f"{API}/portfolio/overrides", headers=analyst).json()
    assert o["total_recommendations"] == 3 and sum(r["count"] for r in o["recommendations"]) == 3
    assert o["overrides"] == (1 if against else 0)
    if against:
        assert o["override_rate"] == 1 / 3 and o["override_reasons"][0]["label"] == "Policy exception"


def test_segments_and_trends(client, analyst, make_application):
    make_application(profile="thin_file")
    make_application(profile="established_clean")
    make_application(profile="established_clean", purpose="Education")
    seg = client.get(f"{API}/portfolio/segments", params={"dimension": "history"}, headers=analyst).json()
    assert {s["segment"]: s["applications"] for s in seg["segments"]} == {"No history": 1, "Established": 2}
    assert all(0 <= s["mean_pd"] <= 1 and 0 <= s["elevated_or_high_share"] <= 1 for s in seg["segments"])
    assert {d["key"] for d in seg["available_dimensions"]} >= {
        "history",
        "income_band",
        "age_band",
        "loan_size",
        "purpose",
    }
    purposes = client.get(
        f"{API}/portfolio/segments", params={"dimension": "purpose"}, headers=analyst
    ).json()["segments"]
    assert {s["segment"] for s in purposes} == {"Vehicle", "Education"}
    assert (
        client.get(f"{API}/portfolio/segments", params={"dimension": "gender"}, headers=analyst).status_code
        == 422
    )
    weeks = client.get(f"{API}/portfolio/trends", headers=analyst).json()["weeks"]
    assert sum(w["applications"] for w in weeks) == 3 and all(0 <= w["mean_pd"] <= 1 for w in weeks)
    assert form()  # helper import used for parity with other modules
