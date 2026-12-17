"""Settings read plain environment overrides (and a root .env via dotenv)."""

from collections.abc import Iterator

import pytest

from app import config
from app.answering import FAKE_ANSWER_TEXT, FakeAnswerModel
from app.api import get_answer_models, get_embedder
from app.config import Settings
from app.embeddings import FakeEmbedder


class _CloseableEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.closed = False

    def close(self) -> None:
        self.closed = True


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


def test_answer_model_defaults_to_deepseek_flash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANSWER_MODEL", raising=False)

    assert Settings.from_env().answer_model == "deepseek-flash"


def test_answer_model_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANSWER_MODEL", "claude-haiku-5-5")

    assert Settings.from_env().answer_model == "claude-haiku-5-5"


def test_answer_model_blank_env_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANSWER_MODEL", "  ")

    assert Settings.from_env().answer_model == "deepseek-flash"


def test_max_context_distance_defaults_to_055(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MAX_CONTEXT_DISTANCE", raising=False)

    assert Settings.from_env().max_context_distance == 0.55


def test_max_context_distance_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_CONTEXT_DISTANCE", "0.35")

    assert Settings.from_env().max_context_distance == 0.35


@pytest.mark.parametrize("value", ["", "  ", "abc", "-0.1", "2.5", "nan"])
def test_max_context_distance_invalid_falls_back(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("MAX_CONTEXT_DISTANCE", value)

    assert Settings.from_env().max_context_distance == 0.55


def test_provider_dependencies_yield_fakes_when_enabled(
    fake_providers_env: None,
) -> None:
    embedder = next(get_embedder())
    resolver = next(get_answer_models())

    assert isinstance(embedder, FakeEmbedder)
    model_id, model = resolver.resolve(None)
    assert model_id == "fake"
    assert isinstance(model, FakeAnswerModel)
    assert model.answer == FAKE_ANSWER_TEXT
    assert model.complete(system="s", user="u") == FAKE_ANSWER_TEXT


def test_api_embedder_disables_voyage_rate_limit_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FAKE_PROVIDERS", raising=False)
    captured: dict[str, object] = {}
    dummy = _CloseableEmbedder()

    def fake_voyage(**kwargs: object) -> _CloseableEmbedder:
        captured.update(kwargs)
        return dummy

    monkeypatch.setattr("app.api.VoyageEmbedder", fake_voyage)
    config.get_settings.cache_clear()
    try:
        assert list(get_embedder()) == [dummy]
    finally:
        config.get_settings.cache_clear()

    assert captured == {"max_rate_limit_retries": 0}
    assert dummy.closed


def test_provider_dependencies_defer_missing_key_error_until_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Resolution must not fail: FastAPI resolves dependencies before the
    # handler validates the show/episode, so an eager 503 would mask the
    # 404 for an unknown show. The failure surfaces on first use instead,
    # where /ask maps it to 503 after validation has passed.
    monkeypatch.delenv("FAKE_PROVIDERS", raising=False)
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    config.get_settings.cache_clear()
    try:
        embedder = next(get_embedder())
        resolver = next(get_answer_models())
        with pytest.raises(RuntimeError, match="not configured"):
            embedder.embed_query("hello")
        _, model = resolver.resolve(None)
        with pytest.raises(RuntimeError, match="not configured"):
            model.complete(system="s", user="u")
    finally:
        config.get_settings.cache_clear()


@pytest.mark.parametrize(
    ("env", "field", "expected"),
    [
        ("GUEST_DAILY_ASKS", "guest_daily_asks", 3),
        ("USER_DAILY_ASKS", "user_daily_asks", 0),
        ("GLOBAL_DAILY_ASKS", "global_daily_asks", 2000),
        ("SESSION_TTL_DAYS", "session_ttl_days", 7),
    ],
)
def test_settings_read_auth_ints(
    monkeypatch: pytest.MonkeyPatch, env: str, field: str, expected: int
) -> None:
    monkeypatch.setenv(env, str(expected))

    assert getattr(Settings.from_env(), field) == expected


@pytest.mark.parametrize(
    ("env", "field", "default"),
    [
        ("GUEST_DAILY_ASKS", "guest_daily_asks", 5),
        ("SESSION_TTL_DAYS", "session_ttl_days", 30),
    ],
)
def test_settings_auth_ints_fall_back_on_garbage(
    monkeypatch: pytest.MonkeyPatch, env: str, field: str, default: int
) -> None:
    monkeypatch.setenv(env, "abc")

    assert getattr(Settings.from_env(), field) == default


def test_settings_defaults_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "GUEST_DAILY_ASKS",
        "USER_DAILY_ASKS",
        "GLOBAL_DAILY_ASKS",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
        "SESSION_TTL_DAYS",
        "TRUSTED_PROXY_IPS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_env()

    assert settings.guest_daily_asks == 5
    assert settings.user_daily_asks == 50
    assert settings.global_daily_asks == 2000
    assert settings.session_ttl_days == 30
    assert settings.google_client_id == ""
    assert settings.google_client_secret == ""
    assert settings.google_redirect_uri == "http://localhost:8000/auth/google/callback"
    assert settings.trusted_proxy_ips == ("127.0.0.1",)
    assert settings.google_configured is False


def test_settings_google_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "  abc  ")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", " xyz ")
    settings = Settings.from_env()
    assert settings.google_client_id == "abc"
    assert settings.google_client_secret == "xyz"
    assert settings.google_configured is True

    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    assert Settings.from_env().google_configured is False


def test_settings_trusted_proxy_ips_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "10.0.0.1, 172.18.0.1")
    assert Settings.from_env().trusted_proxy_ips == ("10.0.0.1", "172.18.0.1")

    monkeypatch.setenv("TRUSTED_PROXY_IPS", "")
    assert Settings.from_env().trusted_proxy_ips == ()
