"""Authentication and role checks for every route."""

import pytest

from conftest import PASSWORD, login

API = "/api/v1"
ID = "00000000-0000-0000-0000-000000000001"

# (method, path, body, roles allowed). 404/422 still prove the role was let through.
ROUTES = [
    ("GET", "/me", None, {"analyst", "administrator"}),
    ("GET", "/demo/history-profiles", None, {"analyst", "administrator"}),
    ("GET", "/override-reasons", None, {"analyst", "administrator"}),
    ("POST", "/applications", {}, {"analyst"}),
    ("GET", "/applications", None, {"analyst", "administrator"}),
    ("GET", f"/applications/{ID}", None, {"analyst", "administrator"}),
    ("PUT", f"/applications/{ID}/details", {"reason": "abc"}, {"analyst"}),
    ("POST", f"/applications/{ID}/assessments", None, {"analyst"}),
    ("GET", f"/applications/{ID}/assessments", None, {"analyst", "administrator"}),
    ("POST", f"/applications/{ID}/take", None, {"analyst"}),
    ("POST", f"/applications/{ID}/release", None, {"analyst"}),
    ("POST", f"/applications/{ID}/notes", {"text": "x"}, {"analyst"}),
    ("POST", f"/applications/{ID}/recommendations", {}, {"analyst"}),
    ("GET", f"/applications/{ID}/history", None, {"analyst", "administrator"}),
    ("GET", f"/assessments/{ID}", None, {"analyst", "administrator"}),
    ("GET", f"/assessments/{ID}/explanation", None, {"analyst", "administrator"}),
    ("GET", "/review-queue", None, {"analyst", "administrator"}),
    ("GET", "/dashboard/summary", None, {"analyst", "administrator"}),
    ("GET", "/portfolio/summary", None, {"analyst", "administrator"}),
    ("GET", "/portfolio/risk-distribution", None, {"analyst", "administrator"}),
    ("GET", "/portfolio/trends", None, {"analyst", "administrator"}),
    ("GET", "/portfolio/segments", None, {"analyst", "administrator"}),
    ("GET", "/portfolio/overrides", None, {"analyst", "administrator"}),
    ("GET", "/models", None, {"analyst", "administrator"}),
    ("GET", f"/models/{ID}", None, {"analyst", "administrator"}),
    ("POST", "/models", {}, {"administrator"}),
    ("GET", "/rule-sets", None, {"analyst", "administrator"}),
    ("POST", "/rule-sets", {}, {"administrator"}),
    ("POST", f"/rule-sets/{ID}/activate", None, {"administrator"}),
    ("GET", "/users", None, {"administrator"}),
    ("POST", "/users", {}, {"administrator"}),
]


def test_login_success_and_failure(client):
    ok = client.post(f"{API}/auth/token", json={"username": "analyst", "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["token_type"] == "bearer" and ok.json()["expires_in"] > 0
    for body in (
        {"username": "analyst", "password": "wrong-password"},
        {"username": "nobody", "password": PASSWORD},
    ):
        bad = client.post(f"{API}/auth/token", json=body)
        assert bad.status_code == 401 and bad.json()["code"] == "INVALID_CREDENTIALS"
        assert bad.headers["content-type"].startswith("application/problem+json")
    # The same message for a wrong password and an unknown user: no account enumeration.
    assert (
        client.post(f"{API}/auth/token", json={"username": "nobody", "password": "x"}).json()["detail"]
        == client.post(f"{API}/auth/token", json={"username": "analyst", "password": "x"}).json()["detail"]
    )


def test_me_reports_role(client, analyst, admin):
    assert client.get(f"{API}/me", headers=analyst).json()["role"] == "analyst"
    assert client.get(f"{API}/me", headers=admin).json()["role"] == "administrator"


@pytest.mark.parametrize("method,path,body,roles", ROUTES)
def test_unauthenticated_is_rejected(client, method, path, body, roles):
    response = client.request(method, API + path, json=body)
    assert response.status_code == 401, (method, path)
    assert response.json()["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("method,path,body,roles", ROUTES)
@pytest.mark.parametrize("role", ["analyst", "administrator"])
def test_role_access(client, analyst, admin, method, path, body, roles, role):
    headers = analyst if role == "analyst" else admin
    response = client.request(method, API + path, json=body, headers=headers)
    if role in roles:
        assert response.status_code not in (401, 403), (method, path, role, response.text)
    else:
        assert response.status_code == 403, (method, path, role)
        assert response.json()["code"] == "FORBIDDEN"


def test_bad_and_expired_tokens(client, settings):
    assert client.get(f"{API}/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    import jwt
    import uuid
    from datetime import datetime, timedelta, timezone

    expired = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        settings.jwt_secret,
        algorithm="HS256",
    )
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        "another-secret-0123456789abcdef-long",
        algorithm="HS256",
    )
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_inactive_user_cannot_use_an_existing_token(client, factory):
    headers = login(client, "analyst2")
    from sqlalchemy import text

    with factory() as session:
        session.execute(text("update users set active = false where username = 'analyst2'"))
        session.commit()
    try:
        assert client.get(f"{API}/me", headers=headers).status_code == 401
        assert (
            client.post(f"{API}/auth/token", json={"username": "analyst2", "password": PASSWORD}).status_code
            == 401
        )
    finally:
        with factory() as session:
            session.execute(text("update users set active = true where username = 'analyst2'"))
            session.commit()


def test_placeholder_secret_refused_outside_development():
    from app.config import Settings

    with pytest.raises(RuntimeError):
        Settings(env="production", jwt_secret="change-me").check_secrets()
    Settings(env="production", jwt_secret="x" * 40).check_secrets()


def test_errors_are_problem_json_without_internals(client, analyst):
    r = client.get(f"{API}/applications/not-a-uuid", headers=analyst)
    assert r.status_code == 422 and r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == "VALIDATION_ERROR" and "Traceback" not in r.text and body["request_id"]
