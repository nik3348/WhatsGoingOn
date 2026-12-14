"""Spoiler-bounded retrieval over chunk embeddings.

The cutoff predicate is part of the same SQL statement as the vector
ranking and ``LIMIT``, so no chunk past the viewer's cutoff can reach
ranking. See AGENTS.md → "Spoiler invariant".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from app.config import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL
from app.embeddings import Embedder
from app.models import Chunk, Show

DEFAULT_LIMIT: Final = 8


class ShowNotFoundError(LookupError):
    """Raised when the requested show slug does not exist."""


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """One allowed chunk plus its cosine distance from the query."""

    id: int
    season: int
    episode: int
    start_sec: float
    end_sec: float
    text: str
    distance: float


def cutoff_predicate(
    *,
    show_id: int,
    season: int,
    episode: int,
    timestamp_sec: float,
) -> ColumnElement[bool]:
    """SQL predicate for the spoiler invariant, scoped to one show.

    Allowed: earlier seasons, earlier episodes in the same season, or the
    current episode with ``end_sec <= timestamp_sec``. The episode ordering
    is lexicographic on ``(season, episode)`` — never independent bounds.
    """
    earlier_episode = or_(
        Chunk.season < season,
        and_(Chunk.season == season, Chunk.episode < episode),
    )
    current_episode_up_to_cutoff = and_(
        Chunk.season == season,
        Chunk.episode == episode,
        Chunk.end_sec <= timestamp_sec,
    )
    return and_(
        Chunk.show_id == show_id,
        or_(earlier_episode, current_episode_up_to_cutoff),
    )


def retrieve_chunks(
    session: Session,
    *,
    show_slug: str,
    season: int,
    episode: int,
    timestamp_sec: float,
    query: str,
    embedder: Embedder,
    limit: int = DEFAULT_LIMIT,
) -> list[RetrievedChunk]:
    """Return the closest allowed chunks for ``query``, cutoff applied in SQL."""
    if season < 0 or episode < 0:
        raise ValueError("season and episode must be non-negative")
    if not math.isfinite(timestamp_sec) or timestamp_sec < 0:
        raise ValueError("timestamp_sec must be a finite, non-negative number")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if not query.strip():
        raise ValueError("query must not be empty")

    show = session.scalar(select(Show).where(Show.slug == show_slug.strip()))
    if show is None:
        raise ShowNotFoundError(f"unknown show: {show_slug!r}")

    query_vector = embedder.embed_query(query)
    if len(query_vector) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"query embedding has {len(query_vector)} dimensions; "
            f"expected {EMBEDDING_DIMENSIONS}"
        )

    distance = Chunk.embedding.cosine_distance(query_vector).label("distance")
    statement = (
        select(Chunk, distance)
        .where(
            cutoff_predicate(
                show_id=show.id,
                season=season,
                episode=episode,
                timestamp_sec=timestamp_sec,
            ),
            # Never mix vectors from another embedding model in one ranking.
            Chunk.embedding_model == EMBEDDING_MODEL,
        )
        .order_by(distance)
        .limit(limit)
    )

    return [
        RetrievedChunk(
            id=chunk.id,
            season=chunk.season,
            episode=chunk.episode,
            start_sec=chunk.start_sec,
            end_sec=chunk.end_sec,
            text=chunk.text,
            distance=float(chunk_distance),
        )
        for chunk, chunk_distance in session.execute(statement).all()
    ]
