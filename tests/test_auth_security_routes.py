"""Authentication requirements for password and session controls."""

from fastapi.testclient import TestClient

from app.api import dependencies
from app.main import app

client = TestClient(app)


def test_password_change_requires_authentication() -> None:
    response = client.post(
        "/auth/password/change",
        json={
            "current_password": "current-password-placeholder",
            "new_password": "replacement-password-placeholder",
        },
    )
    assert response.status_code == 401


def test_session_revocation_requires_authentication() -> None:
    response = client.post(
        "/auth/sessions/revoke",
        json={"current_password": "current-password-placeholder"},
    )
    assert response.status_code == 401


def test_logout_clears_secure_http_only_session_cookie() -> None:
    response = client.post("/auth/logout")

    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    assert "finance_access_token=" in cookie
    assert "max-age=0" in cookie
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=strict" in cookie


def test_cookie_authenticated_state_change_requires_same_origin() -> None:
    secure_client = TestClient(client.app, base_url="https://testserver")
    secure_client.cookies.set(
        "finance_access_token",
        "invalid-session-token",
    )

    response = secure_client.post(
        "/auth/password/change",
        json={
            "current_password": "current-password-placeholder",
            "new_password": "replacement-password-placeholder",
        },
    )

    assert response.status_code == 403


def test_cookie_authenticated_goal_creation_allows_loopback_http_origins(
    monkeypatch,
) -> None:
    monkeypatch.setattr(dependencies, "decode_access_token", lambda _token: None)

    for base_url in (
        "http://127.0.0.1:8080",
        "http://localhost:8080",
        "https://testserver",
    ):
        origin = base_url
        local_client = TestClient(client.app, base_url=base_url)
        local_client.cookies.set(
            "finance_access_token",
            "invalid-session-token",
        )

        response = local_client.post(
            "/api/v1/goals",
            headers={"Origin": origin},
            json={
                "name": "Origin validation",
                "target_amount": "100.00",
                "currency": "ZAR",
            },
        )

        assert response.status_code == 401


def test_cookie_authenticated_goal_creation_rejects_plain_http_remote_origins() -> None:
    remote_client = TestClient(client.app, base_url="http://example.test:8080")
    remote_client.cookies.set(
        "finance_access_token",
        "invalid-session-token",
    )

    response = remote_client.post(
        "/api/v1/goals",
        headers={"Origin": "http://example.test:8080"},
        json={
            "name": "Origin validation",
            "target_amount": "100.00",
            "currency": "ZAR",
        },
    )

    assert response.status_code == 403
