"""HTTP routes: grounded answers plus read endpoints for the picker."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.answering import (
    AnswerModel,
    AnthropicAnswerModel,
    EpisodeNotFoundError,
    FakeAnswerModel,
    ShowNotFoundError,
    answer_question,
)
from app.auth import COOKIE_NAME, require_trusted_origin, resolve_identity
from app.config import get_settings
from app.db import get_db
from app.embeddings import Embedder, FakeEmbedder, VoyageEmbedder
from app.models import Season, Show
from app.usage import check_and_record, resolve_client_ip, seconds_until_midnight

router = APIRouter()


class AskRequest(BaseModel):
    show_slug: str = Field(min_length=1, max_length=120)
    season: int = Field(ge=0)
    episode: int = Field(ge=0)
    timestamp_sec: float = Field(ge=0, allow_inf_nan=False)
    question: str = Field(min_length=1, max_length=500)


class CitationResponse(BaseModel):
    season: int
    episode: int
    start_sec: float
    end_sec: float


class CutoffResponse(BaseModel):
    show_slug: str
    season: int
    episode: int
    timestamp_sec: float


class AskResponse(BaseModel):
    answer: str
    insufficient_context: bool
    citations: list[CitationResponse]
    cutoff: CutoffResponse


class EpisodeSummary(BaseModel):
    # Numbers only: episode titles can spoil later episodes.
    number: int


class SeasonSummary(BaseModel):
    number: int
    episodes: list[EpisodeSummary]


class ShowSummary(BaseModel):
    slug: str
    title: str
    seasons: list[SeasonSummary]


FAKE_ANSWER_TEXT = "Fake answer: the retrieved context answers the question."

LIMIT_DETAILS = {
    "guest_limit": "today's free questions are used up",
    "user_limit": "daily limit reached",
    "global_limit": "today's questions are used up",
    "account_disabled": "this account is disabled",
}


def _limit_response(reason: str, retry_after_seconds: int) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": LIMIT_DETAILS[reason], "reason": reason},
        headers={"Retry-After": str(retry_after_seconds)},
    )


class _UnconfiguredEmbedder:
    """Embedder placeholder used when no Voyage key is set.

    Dependencies resolve before the handler runs, so failing here would
    return 503 even for an unknown show (which must be 404). Raising on
    first use lets show/episode validation in ``answer_question`` run
    first; ``ask`` maps the ``RuntimeError`` to 503.
    """

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding provider is not configured")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embedding provider is not configured")


class _UnconfiguredAnswerModel:
    """Answer-model placeholder used when no Anthropic key is set."""

    def complete(self, *, system: str, user: str) -> str:
        raise RuntimeError("answer provider is not configured")


def get_embedder() -> Iterator[Embedder]:
    """Per-request Voyage client; overridden with a fake in tests."""
    if get_settings().fake_providers:
        yield FakeEmbedder()
        return
    try:
        embedder = VoyageEmbedder()
    except RuntimeError:
        yield _UnconfiguredEmbedder()
        return
    try:
        yield embedder
    finally:
        embedder.close()


def get_answer_model() -> Iterator[AnswerModel]:
    """Per-request Claude client; overridden with a fake in tests."""
    if get_settings().fake_providers:
        yield FakeAnswerModel(answer=FAKE_ANSWER_TEXT)
        return
    try:
        model = AnthropicAnswerModel()
    except RuntimeError:
        yield _UnconfiguredAnswerModel()
        return
    try:
        yield model
    finally:
        model.close()


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    http_request: Request,
    session: Annotated[Session, Depends(get_db)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    model: Annotated[AnswerModel, Depends(get_answer_model)],
    session_cookie: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> AskResponse | JSONResponse:
    """Answer a question using only chunks allowed by the server cutoff."""
    # Allowance enforcement runs before show/episode validation: every
    # accepted ask is provider spend, and denied asks must make no provider call.
    require_trusted_origin(http_request)
    settings = get_settings()
    now = datetime.now(UTC)
    client_ip = resolve_client_ip(
        http_request.client.host if http_request.client is not None else None,
        http_request.headers,
        settings.trusted_proxy_ips,
    )
    identity = resolve_identity(session, session_cookie, client_ip, now=now)
    if identity.user is not None and identity.user.disabled_at is not None:
        session.commit()
        return _limit_response("account_disabled", seconds_until_midnight(now))

    decision = check_and_record(
        session,
        identity_kind=identity.kind,
        identity_key=identity.key,
        identity_limit=(
            settings.user_daily_asks
            if identity.kind == "user"
            else settings.guest_daily_asks
        ),
        global_limit=settings.global_daily_asks,
        now=now,
    )
    session.commit()
    if not decision.allowed:
        assert decision.reason is not None
        return _limit_response(decision.reason, decision.retry_after_seconds)

    try:
        result = answer_question(
            session,
            show_slug=request.show_slug,
            season=request.season,
            episode=request.episode,
            timestamp_sec=request.timestamp_sec,
            question=request.question,
            embedder=embedder,
            model=model,
        )
    except ShowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="show not found") from exc
    except EpisodeNotFoundError as exc:
        raise HTTPException(status_code=404, detail="episode not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="AI provider unavailable") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return AskResponse(
        answer=result.answer,
        insufficient_context=result.insufficient_context,
        citations=[
            CitationResponse(
                season=citation.season,
                episode=citation.episode,
                start_sec=citation.start_sec,
                end_sec=citation.end_sec,
            )
            for citation in result.citations
        ],
        cutoff=CutoffResponse(
            show_slug=result.cutoff.show_slug,
            season=result.cutoff.season,
            episode=result.cutoff.episode,
            timestamp_sec=result.cutoff.timestamp_sec,
        ),
    )


@router.get("/shows", response_model=list[ShowSummary])
def list_shows(
    session: Annotated[Session, Depends(get_db)],
) -> list[ShowSummary]:
    """Shows, seasons, and episodes for the picker (no chunk text)."""
    shows = session.scalars(
        select(Show)
        .options(selectinload(Show.seasons).selectinload(Season.episodes))
        .order_by(Show.title, Show.slug)
    ).all()
    return [
        ShowSummary(
            slug=show.slug,
            title=show.title,
            seasons=[
                SeasonSummary(
                    number=season.number,
                    episodes=[
                        EpisodeSummary(number=episode.number)
                        for episode in sorted(
                            season.episodes, key=lambda item: item.number
                        )
                    ],
                )
                for season in sorted(show.seasons, key=lambda item: item.number)
            ],
        )
        for show in shows
    ]
