"""Google sign-in, server-side sessions, and identity resolution.

Hand-rolled authorization-code flow on httpx against Google's endpoints
(design §6.5): Google proves identity, we store only the stable `sub`,
a hashed opaque session token, and display fields. No passwords exist.
Counters/bans live in our own tables (`app.usage`, `users.disabled_at`).
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import AuthSession, OAuthState, User

COOKIE_NAME = "wgo_session"
STATE_COOKIE_NAME = "wgo_oauth_state"
_STATE_COOKIE_PATH = "/auth/google"
GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

_STATE_TTL = timedelta(minutes=10)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --- Google OAuth client -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class GoogleProfile:
    sub: str
    email: str | None
    name: str | None


class GoogleOAuthClient:
    """Google authorization-code client (token exchange + userinfo)."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def authorization_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
            }
        )
        return f"{GOOGLE_AUTHORIZE_URL}?{query}"

    def exchange_code(self, code: str) -> str:
        try:
            response = self._client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "redirect_uri": self._redirect_uri,
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Google token exchange failed: {exc}") from exc

        try:
            body: Any = response.json()
        except ValueError as exc:
            raise RuntimeError("Google token response was not valid JSON") from exc
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise RuntimeError("Google token response missing access_token")
        return token

    def fetch_profile(self, access_token: str) -> GoogleProfile:
        try:
            response = self._client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Google userinfo request failed: {exc}") from exc

        try:
            body: Any = response.json()
        except ValueError as exc:
            raise RuntimeError("Google userinfo response was not valid JSON") from exc
        sub = body.get("sub") if isinstance(body, dict) else None
        if not isinstance(sub, str) or not sub:
            raise RuntimeError("Google userinfo missing sub")
        email = body.get("email")
        name = body.get("name")
        return GoogleProfile(
            sub=sub,
            email=email if isinstance(email, str) else None,
            name=name if isinstance(name, str) else None,
        )

    def close(self) -> None:
        self._client.close()


def get_google_client() -> Iterator[GoogleOAuthClient | None]:
    """Per-request Google client; yields None when sign-in is unconfigured."""
    settings = get_settings()
    if not settings.google_configured:
        yield None
        return
    client = GoogleOAuthClient(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
    )
    try:
        yield client
    finally:
        client.close()


# --- Sessions and OAuth state -------------------------------------------------


def create_session(
    session: Session, user_id: int, *, now: datetime, ttl_days: int
) -> str:
    """Create a session row and return the raw cookie token (never stored)."""
    token = secrets.token_urlsafe(32)
    session.add(
        AuthSession(
            user_id=user_id,
            token_hash=hash_token(token),
            expires_at=now + timedelta(days=ttl_days),
        )
    )
    session.flush()
    return token


def get_session_user(
    session: Session, token: str | None, *, now: datetime
) -> User | None:
    if not token:
        return None
    row = session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(token))
    )
    if row is None:
        return None
    if row.expires_at <= now:
        session.delete(row)
        session.flush()
        return None
    return session.get(User, row.user_id)


def delete_session(session: Session, token: str | None) -> None:
    if not token:
        return
    session.execute(
        delete(AuthSession).where(AuthSession.token_hash == hash_token(token))
    )
    session.flush()


def create_oauth_state(session: Session, *, now: datetime) -> str:
    state = secrets.token_urlsafe(32)
    session.add(OAuthState(state_hash=hash_token(state), expires_at=now + _STATE_TTL))
    session.flush()
    return state


def consume_oauth_state(session: Session, state: str, *, now: datetime) -> bool:
    """Validate and destroy a state value; True iff it existed unexpired."""
    row = session.scalar(
        select(OAuthState).where(OAuthState.state_hash == hash_token(state))
    )
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return row.expires_at > now


# --- Identity and CSRF ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Identity:
    kind: str
    key: str
    user: User | None


def resolve_identity(
    session: Session,
    cookie_token: str | None,
    client_ip: str,
    *,
    now: datetime,
) -> Identity:
    # Unconfigured Google = guest-only mode: live session rows stop
    # conferring identity immediately (incident-response lever, §6.6).
    if not get_settings().google_configured:
        return Identity(kind="guest_ip", key=client_ip, user=None)
    user = get_session_user(session, cookie_token, now=now)
    if user is not None:
        return Identity(kind="user", key=str(user.id), user=user)
    return Identity(kind="guest_ip", key=client_ip, user=None)


def require_trusted_origin(request: Request) -> None:
    """Reject cross-origin browser POSTs (CSRF defence for cookie auth).

    Browsers always send `Origin` on POST fetch/form requests; non-browser
    clients without the header are unaffected.
    """
    origin = request.headers.get("origin")
    if origin is not None and origin.rstrip("/") != get_settings().web_origin.rstrip(
        "/"
    ):
        raise HTTPException(status_code=403, detail="forbidden origin")


# --- Routes --------------------------------------------------------------------


class MeResponse(BaseModel):
    signed_in: bool
    sign_in_available: bool
    email: str | None
    display_name: str | None


router = APIRouter(prefix="/auth")


def _clear_state_cookie(response: RedirectResponse) -> RedirectResponse:
    response.delete_cookie(
        STATE_COOKIE_NAME,
        path=_STATE_COOKIE_PATH,
        httponly=True,
        secure=True,
        samesite="none",
    )
    return response


def _auth_failed_redirect(web_origin: str) -> RedirectResponse:
    return _clear_state_cookie(
        RedirectResponse(f"{web_origin}/?auth_error=sign_in_failed", status_code=302)
    )


@router.get("/google/login")
def google_login(
    session: Annotated[Session, Depends(get_db)],
    client: Annotated[GoogleOAuthClient | None, Depends(get_google_client)],
) -> RedirectResponse:
    if client is None:
        raise HTTPException(status_code=404, detail="sign-in not configured")
    state = create_oauth_state(session, now=datetime.now(UTC))
    session.commit()
    response = RedirectResponse(client.authorization_url(state), status_code=302)
    # Bind the state to this browser (login-CSRF defence, design §6.10):
    # the callback must present this cookie matching the state parameter.
    response.set_cookie(
        STATE_COOKIE_NAME,
        state,
        httponly=True,
        secure=True,
        samesite="none",
        path=_STATE_COOKIE_PATH,
        max_age=600,
    )
    return response


@router.get("/google/callback")
def google_callback(
    session: Annotated[Session, Depends(get_db)],
    client: Annotated[GoogleOAuthClient | None, Depends(get_google_client)],
    cookie_token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    state_cookie: Annotated[str | None, Cookie(alias=STATE_COOKIE_NAME)] = None,
    code: str | None = None,
    state: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    web_origin = settings.web_origin.rstrip("/")
    now = datetime.now(UTC)

    if client is None or not code or not state:
        session.rollback()
        return _auth_failed_redirect(web_origin)
    # The initiating browser must present the state cookie set at login;
    # check before consuming the state row so a mismatch leaves it intact.
    if not state_cookie or not secrets.compare_digest(
        hash_token(state_cookie), hash_token(state)
    ):
        session.rollback()
        return _auth_failed_redirect(web_origin)
    if not consume_oauth_state(session, state, now=now):
        session.commit()
        return _auth_failed_redirect(web_origin)

    try:
        profile = client.fetch_profile(client.exchange_code(code))
    except RuntimeError:
        session.commit()
        return _auth_failed_redirect(web_origin)

    user = session.scalar(select(User).where(User.google_sub == profile.sub))
    if user is None:
        user = User(
            google_sub=profile.sub, email=profile.email, display_name=profile.name
        )
        session.add(user)
        session.flush()
    else:
        if profile.email is not None and profile.email != user.email:
            user.email = profile.email
        if profile.name is not None and profile.name != user.display_name:
            user.display_name = profile.name

    # Rotation: any session the browser held before login is discarded.
    delete_session(session, cookie_token)
    token = create_session(
        session, user.id, now=now, ttl_days=settings.session_ttl_days
    )
    session.commit()

    response = _clear_state_cookie(RedirectResponse(f"{web_origin}/", status_code=302))
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/",
        max_age=settings.session_ttl_days * 86400,
    )
    return response


@router.post("/logout", dependencies=[Depends(require_trusted_origin)])
def logout(
    session: Annotated[Session, Depends(get_db)],
    cookie_token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> Response:
    delete_session(session, cookie_token)
    session.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, secure=True, samesite="none"
    )
    return response


@router.get("/me", response_model=MeResponse)
def me(
    session: Annotated[Session, Depends(get_db)],
    cookie_token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> MeResponse:
    settings = get_settings()
    user = (
        get_session_user(session, cookie_token, now=datetime.now(UTC))
        if settings.google_configured
        else None
    )
    return MeResponse(
        signed_in=user is not None,
        sign_in_available=settings.google_configured,
        email=user.email if user is not None else None,
        display_name=user.display_name if user is not None else None,
    )
