"""Transactional email configuration validation tests."""

import pytest

from app.integrations import email


def test_https_public_url_is_allowed_in_production(monkeypatch) -> None:
    settings = {
        "APP_ENV": "production",
        "APP_PUBLIC_URL": "https://finance.example.com",
    }
    monkeypatch.setattr(
        email,
        "get_setting",
        lambda name, default=None: settings.get(name, default),
    )

    assert email.get_account_action_base_url() == "https://finance.example.com"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080",
        "http://localhost:8080",
        "http://[::1]:8080",
    ],
)
def test_loopback_http_url_is_allowed_only_in_development(monkeypatch, url: str) -> None:
    settings = {"APP_ENV": "development", "APP_PUBLIC_URL": url}
    monkeypatch.setattr(
        email,
        "get_setting",
        lambda name, default=None: settings.get(name, default),
    )

    assert email.get_account_action_base_url() == url


@pytest.mark.parametrize(
    ("environment", "url"),
    [
        ("production", "http://127.0.0.1:8080"),
        ("development", "http://192.168.1.20:8080"),
        ("development", "http://example.com"),
        ("development", "https://user:password@example.com"),
        ("development", "https://example.com/path?next=other"),
    ],
)
def test_unsafe_public_urls_are_rejected(monkeypatch, environment: str, url: str) -> None:
    settings = {"APP_ENV": environment, "APP_PUBLIC_URL": url}
    monkeypatch.setattr(
        email,
        "get_setting",
        lambda name, default=None: settings.get(name, default),
    )

    with pytest.raises(email.EmailConfigurationError):
        email.get_account_action_base_url()


def test_missing_environment_defaults_to_production(monkeypatch) -> None:
    monkeypatch.setattr(
        email,
        "get_setting",
        lambda name, default=None: {"APP_PUBLIC_URL": "http://localhost:8080"}.get(name, default),
    )

    with pytest.raises(email.EmailConfigurationError):
        email.get_account_action_base_url()
