"""HTTP routes: grounded answers plus read endpoints for the picker."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.answering import (
    AnswerModel,
    AnthropicAnswerModel,
    EpisodeNotFoundError,
    FakeAnswerModel,
    answer_question,
)
from app.config import get_settings
from app.db import get_db
from app.embeddings import Embedder, FakeEmbedder, VoyageEmbedder
from app.models import Season, Show
from app.retrieval import ShowNotFoundError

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


def get_embedder() -> Iterator[Embedder]:
    """Per-request Voyage client; overridden with a fake in tests."""
    if get_settings().fake_providers:
        yield FakeEmbedder()
        return
    try:
        embedder = VoyageEmbedder()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="embedding provider is not configured"
        ) from exc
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
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="answer provider is not configured"
        ) from exc
    try:
        yield model
    finally:
        model.close()


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    session: Annotated[Session, Depends(get_db)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    model: Annotated[AnswerModel, Depends(get_answer_model)],
) -> AskResponse:
    """Answer a question using only chunks allowed by the server cutoff."""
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
