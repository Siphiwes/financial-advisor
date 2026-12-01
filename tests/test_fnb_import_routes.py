"""Authentication checks for statement-import preview."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.api.routes import imports
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.services import finance as finance_service
from app.services.finance import FinanceValidationError

client = TestClient(app)


def test_fnb_csv_preview_requires_authentication() -> None:
    response = client.post(
        "/imports/fnb/csv/preview",
        files={"file": ("statement.csv", b"", "text/csv")},
    )

    assert response.status_code == 401



def test_fnb_confirmation_requires_authentication() -> None:
    response = client.post(
        "/imports/fnb/csv/confirm",
        data={
            "account_id": "0123456789abcdef0123456789abcdef",
            "consent": "true",
        },
        files={"file": ("statement.csv", b"", "text/csv")},
    )

    assert response.status_code == 401


def test_fnb_confirmation_stays_disabled_by_default(monkeypatch) -> None:
    monkeypatch.setenv("FINANCIAL_DATA_ENABLED", "false")
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id=str(uuid4()),
        email="owner@example.com",
        created_at=datetime.now(UTC),
    )
    try:
        response = client.post(
            "/imports/fnb/csv/confirm",
            data={
                "account_id": "0123456789abcdef0123456789abcdef",
                "consent": "true",
            },
            files={"file": ("statement.csv", b"", "text/csv")},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 503
    payload = response.json()
    assert (
        "Financial data storage is disabled until release safeguards are completed."
        in payload["detail"]
    )
    assert payload["error"]["category"] == "server_error"
    assert "account_id" not in str(payload)
    assert "statement.csv" not in str(payload)


def test_fnb_csv_preview_returns_parse_errors_to_the_user(monkeypatch) -> None:
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id=str(uuid4()),
        email="owner@example.com",
        created_at=datetime.now(UTC),
    )
    monkeypatch.setattr(imports.finance, "record_sensitive_access", lambda *_: None)
    try:
        response = client.post(
            "/imports/fnb/csv/preview",
            files={"file": ("statement.csv", b"Date,Merchant,Debit,Credit\n", "text/csv")},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert "FNB" in response.json()["detail"]


def test_fnb_import_rejects_account_mismatch_before_storage(monkeypatch) -> None:
    user = AuthenticatedUser(
        id=str(uuid4()),
        email="owner@example.com",
        created_at=datetime.now(UTC),
    )
    monkeypatch.setattr(
        finance_service,
        "get_financial_account",
        lambda user_id, account_id: {
            "institution": "FNB",
            "account_last_four": "5678",
        },
    )
    monkeypatch.setattr(
        finance_service,
        "_connection",
        lambda: pytest.fail("Storage must not be accessed before account matching."),
    )

    with pytest.raises(FinanceValidationError, match="does not match"):
        finance_service.commit_fnb_import(
            user,
            "0123456789abcdef0123456789abcdef",
            SimpleNamespace(account_last_four="1234", transactions=[]),
            b"statement",
        )
