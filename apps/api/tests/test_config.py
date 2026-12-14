"""Settings read plain environment overrides (and a root .env via dotenv)."""

from collections.abc import Iterator

import pytest
from fastapi import HTTPException

from app import config
from app.answering import FakeAnswerModel
from app.api import FAKE_ANSWER_TEXT, get_answer_model, get_embedder
from app.config import Settings
from app.embeddings import FakeEmbedder


def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_DB", "cutoff_test")
    monkeypatch.setenv("WEB_ORIGIN", "http://example.test")

    settings = Settings.from_env()

    assert settings.database_url.endswith("/cutoff_test")
    assert settings.web_origin == "http://example.test"


def test_settings_have_local_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEB_ORIGIN", raising=False)

    assert Settings.from_env().web_origin == "http://localhost:3000"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), (" 1 ", False), ("0", False), ("true", False), ("", False)],
)
def test_fake_providers_only_exact_one_enables(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    monkeypatch.setenv("FAKE_PROVIDERS", value)

    assert Settings.from_env().fake_providers is expected


def test_fake_providers_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FAKE_PROVIDERS", raising=False)

    assert Settings.from_env().fake_providers is False


@pytest.fixture
def fake_providers_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FAKE_PROVIDERS", "1")
    config.get_settings.cache_clear()
    try:
        yield
    finally:
        config.get_settings.cache_clear()


def test_provider_dependencies_yield_fakes_when_enabled(
    fake_providers_env: None,
) -> None:
    embedder = next(get_embedder())
    model = next(get_answer_model())

    assert isinstance(embedder, FakeEmbedder)
    assert isinstance(model, FakeAnswerModel)
    assert model.answer == FAKE_ANSWER_TEXT
    assert model.complete(system="s", user="u") == FAKE_ANSWER_TEXT


def test_provider_dependencies_503_without_keys_or_fake_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FAKE_PROVIDERS", raising=False)
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    config.get_settings.cache_clear()
    try:
        with pytest.raises(HTTPException) as embedder_exc:
            next(get_embedder())
        with pytest.raises(HTTPException) as model_exc:
            next(get_answer_model())
    finally:
        config.get_settings.cache_clear()

    assert embedder_exc.value.status_code == 503
    assert model_exc.value.status_code == 503
