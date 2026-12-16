"""Google OAuth client, session helpers, and auth route tests."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import config
from app.auth import (
    GoogleOAuthClient,
    create_oauth_state,
    create_session,
    get_google_client,
    get_session_user,
    hash_token,
)
from app.db import SessionLocal, ping_db
from app.main import app as fastapi_app
from app.models import AuthSession, OAuthState, User

REDIRECT_URI = "http://localhost:8000/auth/google/callback"
WEB_ORIGIN = "http://localhost:3000"


def _google_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> GoogleOAuthClient:
    return GoogleOAuthClient(
        client_id="cid",
        client_secret="secret",
        redirect_uri=REDIRECT_URI,
        transport=httpx.MockTransport(handler),
    )


def _google_handler(
    *,
    sub: str = "g-123",
    email: str | None = "ada@example.com",
    name: str | None = "Ada",
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "tok123"})
        if request.url.path == "/v1/userinfo":
            body: dict[str, object] = {"sub": sub}
            if email is not None:
                body["email"] = email
            if name is not None:
                body["name"] = name
            return httpx.Response(200, json=body)
        raise AssertionError(f"unexpected Google path: {request.url.path}")

    return handler


# --- GoogleOAuthClient (offline) -------------------------------------------


def test_authorization_url_params() -> None:
    client = _google_client(_google_handler())
    try:
        url = client.authorization_url("state-xyz")
    finally:
        client.close()

    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert parsed.hostname == "accounts.google.com"
    assert params["client_id"] == ["cid"]
    assert params["redirect_uri"] == [REDIRECT_URI]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["openid email profile"]
    assert params["state"] == ["state-xyz"]


def test_exchange_code_posts_form_and_returns_token() -> None:
    seen: dict[str, list[str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "tok123"})

    client = _google_client(handler)
    try:
        token = client.exchange_code("code-abc")
    finally:
        client.close()

    assert token == "tok123"
    assert seen["grant_type"] == ["authorization_code"]
    assert seen["code"] == ["code-abc"]
    assert seen["client_id"] == ["cid"]
    assert seen["client_secret"] == ["secret"]
    assert seen["redirect_uri"] == [REDIRECT_URI]


def test_fetch_profile_maps_userinfo() -> None:
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        return httpx.Response(
            200,
            json={"sub": "g-123", "email": "ada@example.com", "name": "Ada"},
        )

    client = _google_client(handler)
    try:
        profile = client.fetch_profile("tok123")
    finally:
        client.close()

    assert profile.sub == "g-123"
    assert profile.email == "ada@example.com"
    assert profile.name == "Ada"
    assert seen_auth == ["Bearer tok123"]


def test_fetch_profile_missing_sub_raises_runtime_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"email": "ada@example.com"})

    client = _google_client(handler)
    try:
        with pytest.raises(RuntimeError, match="sub"):
            client.fetch_profile("tok123")
    finally:
        client.close()


def test_exchange_code_http_error_raises_runtime_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    client = _google_client(handler)
    try:
        with pytest.raises(RuntimeError):
            client.exchange_code("code-abc")
    finally:
        client.close()


# --- Auth routes (DB-gated) --------------------------------------------------


@pytest.fixture
def db_session() -> Iterator[Session]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping auth tests")
    with SessionLocal() as session:
        yield session


@pytest.fixture
def made_users(db_session: Session) -> Iterator[list[str]]:
    subs: list[str] = []
    yield subs
    db_session.rollback()
    if subs:
        db_session.execute(delete(User).where(User.google_sub.in_(subs)))
    db_session.execute(delete(OAuthState))
    db_session.commit()


@pytest.fixture
def auth_client() -> Iterator[TestClient]:
    try:
        with TestClient(fastapi_app) as client:
            yield client
    finally:
        fastapi_app.dependency_overrides.pop(get_google_client, None)


def _override_google(handler: Callable[[httpx.Request], httpx.Response]) -> None:
    fastapi_app.dependency_overrides[get_google_client] = lambda: _google_client(
        handler
    )


def _cookie_value(set_cookie: str) -> str:
    first = set_cookie.split(";", 1)[0]
    return first.split("=", 1)[1]


def test_me_signed_out_when_google_unconfigured(auth_client: TestClient) -> None:
    fastapi_app.dependency_overrides[get_google_client] = lambda: None

    me = auth_client.get("/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "signed_in": False,
        "sign_in_available": False,
        "email": None,
        "display_name": None,
    }

    login = auth_client.get("/auth/google/login", follow_redirects=False)
    assert login.status_code == 404


def test_login_redirects_and_stores_state(
    auth_client: TestClient, db_session: Session, made_users: list[str]
) -> None:
    _override_google(_google_handler())

    response = auth_client.get("/auth/google/login", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["location"]
    assert "accounts.google.com" in location
    state = parse_qs(urlparse(location).query)["state"][0]
    row = db_session.scalar(
        select(OAuthState).where(OAuthState.state_hash == hash_token(state))
    )
    assert row is not None
    # State is bound to this browser via a short-lived cookie.
    assert response.cookies.get("wgo_oauth_state") == state


def test_callback_creates_user_session_and_cookie(
    auth_client: TestClient, db_session: Session, made_users: list[str]
) -> None:
    sub = f"g-{uuid4().hex}"
    made_users.append(sub)
    _override_google(_google_handler(sub=sub))
    now = datetime.now(UTC)
    state = create_oauth_state(db_session, now=now)
    db_session.commit()

    response = auth_client.get(
        f"/auth/google/callback?code=code-1&state={state}",
        headers={"Cookie": f"wgo_oauth_state={state}"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_ORIGIN}/"
    set_cookies = "; ".join(response.headers.get_list("set-cookie"))
    assert "wgo_session=" in set_cookies
    assert "HttpOnly" in set_cookies
    assert "samesite=none" in set_cookies.lower()
    assert "Secure" in set_cookies

    raw_token = response.cookies.get("wgo_session")
    assert raw_token
    user = db_session.scalar(select(User).where(User.google_sub == sub))
    assert user is not None
    assert user.email == "ada@example.com"
    session_row = db_session.scalar(
        select(AuthSession).where(AuthSession.user_id == user.id)
    )
    assert session_row is not None
    assert session_row.token_hash == hash_token(raw_token)
    assert session_row.token_hash != raw_token

    # Replaying the same state must fail: no second session is created.
    replay = auth_client.get(
        f"/auth/google/callback?code=code-1&state={state}",
        headers={"Cookie": f"wgo_oauth_state={state}"},
        follow_redirects=False,
    )
    assert "auth_error=sign_in_failed" in replay.headers["location"]
    sessions = db_session.scalars(
        select(AuthSession).where(AuthSession.user_id == user.id)
    ).all()
    assert len(sessions) == 1


def test_callback_bad_state_redirects_auth_error_without_cookie(
    auth_client: TestClient, db_session: Session, made_users: list[str]
) -> None:
    sub = f"g-{uuid4().hex}"
    _override_google(_google_handler(sub=sub))

    response = auth_client.get(
        "/auth/google/callback?code=code-1&state=bogus",
        headers={"Cookie": "wgo_oauth_state=bogus"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert "auth_error=sign_in_failed" in response.headers["location"]
    assert "wgo_session=" not in response.headers.get("set-cookie", "")
    user = db_session.scalar(select(User).where(User.google_sub == sub))
    assert user is None


def test_callback_without_state_cookie_fails_and_preserves_state(
    auth_client: TestClient, db_session: Session, made_users: list[str]
) -> None:
    # Login CSRF defence: a callback whose browser never initiated login
    # (no matching state cookie) must not create a session, even when the
    # code+state pair is otherwise valid.
    sub = f"g-{uuid4().hex}"
    made_users.append(sub)
    _override_google(_google_handler(sub=sub))
    state = create_oauth_state(db_session, now=datetime.now(UTC))
    db_session.commit()

    response = auth_client.get(
        f"/auth/google/callback?code=code-1&state={state}", follow_redirects=False
    )

    assert response.status_code == 302
    assert "auth_error=sign_in_failed" in response.headers["location"]
    assert response.cookies.get("wgo_session") is None
    user = db_session.scalar(select(User).where(User.google_sub == sub))
    assert user is None
    # The state row was not consumed: the initiating browser can still retry.
    row = db_session.scalar(
        select(OAuthState).where(OAuthState.state_hash == hash_token(state))
    )
    assert row is not None


def test_logout_requires_trusted_origin_and_deletes_session(
    auth_client: TestClient, db_session: Session, made_users: list[str]
) -> None:
    sub = f"g-{uuid4().hex}"
    made_users.append(sub)
    now = datetime.now(UTC)
    user = User(google_sub=sub, email="ada@example.com", display_name="Ada")
    db_session.add(user)
    db_session.commit()
    raw_token = create_session(db_session, user.id, now=now, ttl_days=30)
    db_session.commit()

    evil = auth_client.post(
        "/auth/logout",
        headers={
            "Cookie": f"wgo_session={raw_token}",
            "Origin": "https://evil.example",
        },
    )
    assert evil.status_code == 403
    assert get_session_user(db_session, raw_token, now=now) is not None

    ok = auth_client.post(
        "/auth/logout",
        headers={"Cookie": f"wgo_session={raw_token}", "Origin": WEB_ORIGIN},
    )
    assert ok.status_code == 204
    assert get_session_user(db_session, raw_token, now=now) is None


@pytest.fixture
def google_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    config.get_settings.cache_clear()
    try:
        yield
    finally:
        config.get_settings.cache_clear()


def test_me_signed_out_even_with_live_session_when_unconfigured(
    auth_client: TestClient,
    db_session: Session,
    made_users: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sub = f"g-{uuid4().hex}"
    made_users.append(sub)
    now = datetime.now(UTC)
    user = User(google_sub=sub, email="ada@example.com", display_name="Ada")
    db_session.add(user)
    db_session.commit()
    raw_token = create_session(db_session, user.id, now=now, ttl_days=30)
    db_session.commit()
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    config.get_settings.cache_clear()
    try:
        response = auth_client.get(
            "/auth/me", headers={"Cookie": f"wgo_session={raw_token}"}
        )
        assert response.json() == {
            "signed_in": False,
            "sign_in_available": False,
            "email": None,
            "display_name": None,
        }
    finally:
        config.get_settings.cache_clear()


def test_me_signed_in_includes_profile_even_when_disabled(
    auth_client: TestClient,
    db_session: Session,
    made_users: list[str],
    google_env: None,
) -> None:
    sub = f"g-{uuid4().hex}"
    made_users.append(sub)
    now = datetime.now(UTC)
    user = User(
        google_sub=sub,
        email="ada@example.com",
        display_name="Ada",
        disabled_at=now,
    )
    db_session.add(user)
    db_session.commit()
    raw_token = create_session(db_session, user.id, now=now, ttl_days=30)
    db_session.commit()

    response = auth_client.get(
        "/auth/me", headers={"Cookie": f"wgo_session={raw_token}"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["signed_in"] is True
    assert body["email"] == "ada@example.com"
    assert body["display_name"] == "Ada"

    # Expired sessions are treated as signed out.
    expired = create_session(
        db_session, user.id, now=now - timedelta(days=31), ttl_days=30
    )
    db_session.commit()
    response2 = auth_client.get(
        "/auth/me", headers={"Cookie": f"wgo_session={expired}"}
    )
    assert response2.json()["signed_in"] is False
