"""Administration: model registration, rule sets, users, model information."""

from conftest import PASSWORD, login

API = "/api/v1"


def test_model_information_comes_from_the_bundles_own_metadata(client, analyst):
    models = client.get(f"{API}/models", headers=analyst).json()
    active = {m["role"]: m for m in models if m["active"]}
    assert set(active) == {"champion", "challenger"}
    c = active["champion"]
    assert c["display_name"].startswith("Scorecard") and len(c["manifest_sha256"]) == 64
    assert c["offline_metrics"]["label"].lower().startswith("measured offline")
    holdout = c["offline_metrics"]["discrimination"]["holdout_auc"]
    assert 0.5 < holdout < 1  # copied from the bundle, not computed here
    d = c["description"]
    assert d["limitations"] and any("not validated for real lending" in x for x in d["limitations"])
    assert d["methodology"] and d["explanation_method"] and d["training_data"]["dataset"]
    barred = d["sensitive_features"]
    assert d["sensitive_features"]["note"] and isinstance(barred["barred_protected"], list)
    assert client.get(f"{API}/models/{c['id']}", headers=analyst).json()["id"] == c["id"]


def test_register_rejects_a_wrong_digest_and_an_escaping_path(client, admin):
    models = client.get(f"{API}/models", headers=admin).json()
    champ = next(m for m in models if m["role"] == "champion" and m["active"])
    path = "bundles/scorecard-calibrated/1.0.0"
    bad = client.post(
        f"{API}/models",
        headers=admin,
        json={"bundle_path": path, "manifest_sha256": "0" * 64, "role": "champion"},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "BUNDLE_REJECTED"
    escape = client.post(
        f"{API}/models",
        headers=admin,
        json={"bundle_path": "../../../etc", "manifest_sha256": "a" * 64, "role": "champion"},
    )
    assert escape.status_code == 422 and escape.json()["code"] == "BUNDLE_REJECTED"
    assert (
        client.post(
            f"{API}/models",
            headers=admin,
            json={"bundle_path": path, "manifest_sha256": "XYZ", "role": "champion"},
        ).status_code
        == 422
    )
    still = next(
        m
        for m in client.get(f"{API}/models", headers=admin).json()
        if m["role"] == "champion" and m["active"]
    )
    assert still["id"] == champ["id"]


def test_rule_set_versions_validate_and_activate(client, admin):
    current = next(r for r in client.get(f"{API}/rule-sets", headers=admin).json() if r["active"])
    bad = client.post(
        f"{API}/rule-sets",
        headers=admin,
        json={
            "document": {**current["document"], "suggestion": {"approve_pd_max": 0.5, "decline_pd_min": 0.1}}
        },
    )
    assert bad.status_code == 422 and bad.json()["code"] == "INVALID_RULE_SET"
    new = client.post(f"{API}/rule-sets", headers=admin, json={"document": current["document"]}).json()
    assert (
        new["version"] > current["version"] and new["active"] is False and len(new["document_sha256"]) == 64
    )
    client.post(f"{API}/rule-sets/{new['id']}/activate", headers=admin)
    active = [r for r in client.get(f"{API}/rule-sets", headers=admin).json() if r["active"]]
    assert [r["id"] for r in active] == [new["id"]]
    client.post(f"{API}/rule-sets/{current['id']}/activate", headers=admin)  # restore
    assert (
        client.post(
            f"{API}/rule-sets/00000000-0000-0000-0000-000000000001/activate", headers=admin
        ).status_code
        == 404
    )


def test_user_administration(client, admin, analyst):
    r = client.post(
        f"{API}/users",
        headers=admin,
        json={
            "username": "new.analyst",
            "display_name": "New Analyst",
            "password": "a-long-enough-password",
            "role": "analyst",
        },
    )
    assert r.status_code == 201 and "password" not in r.text and r.json()["role"] == "analyst"
    assert (
        client.post(
            f"{API}/users",
            headers=admin,
            json={"username": "new.analyst", "display_name": "Again", "password": "a-long-enough-password"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{API}/users",
            headers=admin,
            json={"username": "x", "display_name": "Short", "password": "short"},
        ).status_code
        == 422
    )
    assert login(client, "new.analyst", "a-long-enough-password")
    assert client.get(f"{API}/users", headers=analyst).status_code == 403
    assert PASSWORD not in client.get(f"{API}/users", headers=admin).text
