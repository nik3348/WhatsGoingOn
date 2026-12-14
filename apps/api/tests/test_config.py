"""Settings read plain environment overrides (and a root .env via dotenv)."""

import pytest

from app.config import Settings


def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_DB", "cutoff_test")
    monkeypatch.setenv("WEB_ORIGIN", "http://example.test")

    settings = Settings.from_env()

    assert settings.database_url.endswith("/cutoff_test")
    assert settings.web_origin == "http://example.test"


def test_settings_have_local_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEB_ORIGIN", raising=False)

    assert Settings.from_env().web_origin == "http://localhost:3000"
