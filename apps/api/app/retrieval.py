"""Spoiler-bounded reads of chunks: the recent transcript and vector search.

The cutoff predicate is part of the same SQL statement as the transcript
budget, vector ranking, and ``LIMIT``, so no chunk past the viewer's cutoff
can reach any of them. See AGENTS.md → "Spoiler invariant".
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass
from typing import Final

from sqlalchemy import ColumnElement, and_, func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.config import EMBEDDING_DIMENSIONS
from app.embeddings import Embedder
from app.models import Chunk, Episode, Season

DEFAULT_LIMIT: Final = 8

# Prompt characters each excerpt adds around its text (number, position).
_CHUNK_OVERHEAD_CHARS: Final = 40


@dataclass(frozen=True, slots=True)
class AllowedChunk:
    """One chunk the viewer has already reached."""

    id: int
    season: int
    episode: int
    start_sec: float
    end_sec: float
    text: str


@dataclass(frozen=True, slots=True)
class RetrievedChunk(AllowedChunk):
    """An allowed chunk plus its cosine distance from the query."""

    distance: float


@dataclass(frozen=True, slots=True)
class Transcript:
    """The most recent allowed chunks, in story order."""

    chunks: tuple[AllowedChunk, ...]
    # False when older allowed chunks were left out to stay within budget.
    complete: bool


@dataclass(frozen=True, slots=True)
class EpisodeSummary:
    """A whole earlier episode in short; no text if not written yet."""

    season: int
    episode: int
    text: str | None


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


def _validate_position(season: int, episode: int, timestamp_sec: float) -> None:
    if season < 0 or episode < 0:
        raise ValueError("season and episode must be non-negative")
    if not math.isfinite(timestamp_sec) or timestamp_sec < 0:
        raise ValueError("timestamp_sec must be a finite, non-negative number")


def load_transcript(
    session: Session,
    *,
    show_id: int,
    season: int,
    episode: int,
    timestamp_sec: float,
    max_chars: int,
) -> Transcript:
    """Return the newest allowed chunks up to about ``max_chars``.

    A chunk is kept while the chunks newer than it are under budget, so the
    current scene is always included and the total overshoots by at most one
    chunk.
    """
    _validate_position(season, episode, timestamp_sec)
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")

    size = func.length(Chunk.text) + _CHUNK_OVERHEAD_CHARS
    newest_first = (
        Chunk.season.desc(),
        Chunk.episode.desc(),
        Chunk.start_sec.desc(),
        Chunk.id.desc(),
    )
    allowed = (
        select(
            Chunk.id,
            Chunk.season,
            Chunk.episode,
            Chunk.start_sec,
            Chunk.end_sec,
            Chunk.text,
            (func.sum(size).over(order_by=newest_first) - size).label("newer_chars"),
            func.count().over().label("allowed_count"),
        )
        .where(
            cutoff_predicate(
                show_id=show_id,
                season=season,
                episode=episode,
                timestamp_sec=timestamp_sec,
            )
        )
        .subquery()
    )
    rows = session.execute(
        select(allowed)
        .where(allowed.c.newer_chars < max_chars)
        .order_by(
            allowed.c.season, allowed.c.episode, allowed.c.start_sec, allowed.c.id
        )
    ).all()
    return Transcript(
        chunks=tuple(
            AllowedChunk(
                id=row.id,
                season=row.season,
                episode=row.episode,
                start_sec=row.start_sec,
                end_sec=row.end_sec,
                text=row.text,
            )
            for row in rows
        ),
        complete=not rows or len(rows) == rows[0].allowed_count,
    )


def load_summaries(
    session: Session,
    *,
    show_id: int,
    season: int,
    episode: int,
    through: tuple[int, int],
) -> list[EpisodeSummary]:
    """Read episodes up to ``through``, in story order.

    A summary covers a whole episode, so only episodes strictly before the
    viewer's are allowed, whatever ``through`` says.
    """
    place = tuple_(Season.number, Episode.number)
    rows = session.execute(
        select(Season.number, Episode.number, Episode.summary)
        .join(Episode)
        .where(
            Season.show_id == show_id,
            place < (season, episode),
            place <= through,
            Episode.subtitles == "ready",
        )
        .order_by(Season.number, Episode.number)
    )
    return [EpisodeSummary(*row) for row in rows]


def retrieve_chunks(
    session: Session,
    *,
    show_id: int,
    season: int,
    episode: int,
    timestamp_sec: float,
    query: str,
    embedder: Embedder,
    limit: int = DEFAULT_LIMIT,
    exclude_ids: Collection[int] = (),
) -> list[RetrievedChunk]:
    """Return the closest allowed chunks for ``query``, cutoff applied in SQL.

    The caller resolves and validates the show (``answer_question`` does);
    ``show_id`` is the denormalised scope of the cutoff predicate.
    """
    _validate_position(season, episode, timestamp_sec)
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if not query.strip():
        raise ValueError("query must not be empty")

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
                show_id=show_id,
                season=season,
                episode=episode,
                timestamp_sec=timestamp_sec,
            ),
            # Never mix vectors from another embedding model in one ranking.
            Chunk.embedding_model == embedder.model,
            Chunk.id.not_in(exclude_ids),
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
