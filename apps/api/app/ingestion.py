"""Idempotent per-episode subtitle ingestion.

For one (show, season, episode) the caller supplies parsed cues and an
:class:`~app.embeddings.Embedder`. Cues are stored in chronological order
(``idx`` follows ``start_sec``), not document order. The function embeds
chunks first, then upserts show/season/episode by slug and number and
replaces that episode's cues and chunks in a single database transaction.
Re-running the same subtitle file therefore updates rows instead of
duplicating them.

Seasons and episodes are always resolved through the show's slug, so the
same season/episode numbers on a different show never collide.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.chunking import DEFAULT_CHUNKING_CONFIG, ChunkingConfig, chunk_cues
from app.chunking import Chunk as ChunkDraft
from app.config import EMBEDDING_DIMENSIONS
from app.embeddings import Embedder
from app.models import Chunk, Cue, Episode, Season, Show
from app.subtitles import ParsedCue


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Row counts and identifiers produced by one ingestion run."""

    show_id: int
    season_id: int
    episode_id: int
    cue_count: int
    chunk_count: int


def ingest_episode(
    session: Session,
    cues: Sequence[ParsedCue],
    *,
    show_slug: str,
    show_title: str,
    season: int,
    episode: int,
    embedder: Embedder,
    episode_title: str | None = None,
    config: ChunkingConfig = DEFAULT_CHUNKING_CONFIG,
) -> IngestionResult:
    """Replace one episode's cues/chunks atomically and return the counts.

    The session may already have an active transaction; in that case this
    function leaves the commit to the caller. A session without one is
    committed here on success, so the whole delete-and-reinsert is atomic.
    """
    slug = show_slug.strip()
    title = show_title.strip()
    if not slug:
        raise ValueError("show_slug must not be empty")
    if not title:
        raise ValueError("show_title must not be empty")
    if season < 0:
        raise ValueError("season must be non-negative")
    if episode < 0:
        raise ValueError("episode must be non-negative")

    cue_list = sorted(cues, key=lambda cue: (cue.start_sec, cue.end_sec))
    if not cue_list:
        raise ValueError("cannot ingest an episode with no cues")
    _validate_cues(cue_list)
    clean_episode_title = episode_title.strip() if episode_title else None
    if clean_episode_title == "":
        clean_episode_title = None

    chunks = chunk_cues(cue_list, config)
    vectors = embedder.embed_documents([chunk.text for chunk in chunks])
    if len(vectors) != len(chunks):
        raise RuntimeError(
            f"embedder returned {len(vectors)} vectors for {len(chunks)} chunks"
        )
    for vector in vectors:
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise RuntimeError(
                f"embedder returned {len(vector)} dimensions; "
                f"expected {EMBEDDING_DIMENSIONS}"
            )

    owns_transaction = not session.in_transaction()
    try:
        show = session.scalar(select(Show).where(Show.slug == slug))
        if show is None:
            show = Show(slug=slug, title=title)
            session.add(show)
            session.flush()
        elif show.title != title:
            show.title = title

        season_row = session.scalar(
            select(Season).where(
                Season.show_id == show.id,
                Season.number == season,
            )
        )
        if season_row is None:
            season_row = Season(show_id=show.id, number=season)
            session.add(season_row)
            session.flush()

        episode_row = session.scalar(
            select(Episode).where(
                Episode.season_id == season_row.id,
                Episode.number == episode,
            )
        )
        if episode_row is None:
            episode_row = Episode(
                season_id=season_row.id,
                number=episode,
                title=clean_episode_title,
            )
            session.add(episode_row)
            session.flush()
        elif (
            clean_episode_title is not None and episode_row.title != clean_episode_title
        ):
            episode_row.title = clean_episode_title

        # Replace this episode only; other episodes and shows are untouched.
        # An explicit UPDATE, first: it also clears a summary this session has
        # not seen, and locks the episode against one being saved.
        session.execute(
            update(Episode).where(Episode.id == episode_row.id).values(summary=None)
        )
        session.execute(delete(Chunk).where(Chunk.episode_id == episode_row.id))
        session.execute(delete(Cue).where(Cue.episode_id == episode_row.id))

        session.add_all(
            Cue(
                episode_id=episode_row.id,
                idx=index,
                start_sec=cue.start_sec,
                end_sec=cue.end_sec,
                text=cue.text,
            )
            for index, cue in enumerate(cue_list)
        )
        session.add_all(
            _chunk_row(
                chunk=chunk,
                vector=vector,
                embedding_model=embedder.model,
                episode_id=episode_row.id,
                show_id=show.id,
                season=season,
                episode=episode,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
        session.flush()

        result = IngestionResult(
            show_id=show.id,
            season_id=season_row.id,
            episode_id=episode_row.id,
            cue_count=len(cue_list),
            chunk_count=len(chunks),
        )
        if owns_transaction:
            session.commit()
        return result
    except Exception:
        if owns_transaction:
            session.rollback()
        raise


def _validate_cues(cues: Sequence[ParsedCue]) -> None:
    for index, cue in enumerate(cues):
        if not math.isfinite(cue.start_sec) or not math.isfinite(cue.end_sec):
            raise ValueError(f"cue {index} has a non-finite timestamp")
        if cue.start_sec < 0:
            raise ValueError(f"cue {index} starts before zero")
        if cue.end_sec < cue.start_sec:
            raise ValueError(f"cue {index} ends before it starts")
        if not cue.text.strip():
            raise ValueError(f"cue {index} has no text")


def _chunk_row(
    *,
    chunk: ChunkDraft,
    vector: list[float],
    embedding_model: str,
    episode_id: int,
    show_id: int,
    season: int,
    episode: int,
) -> Chunk:
    return Chunk(
        episode_id=episode_id,
        show_id=show_id,
        season=season,
        episode=episode,
        start_sec=chunk.start_sec,
        end_sec=chunk.end_sec,
        text=chunk.text,
        embedding=vector,
        embedding_model=embedding_model,
    )
