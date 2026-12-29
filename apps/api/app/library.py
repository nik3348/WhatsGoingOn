"""Adding shows and fetching their subtitles when a viewer asks.

An episode starts as "wanted". ``/ask`` fetches the current one, or at 0:00 the
one before it, then ``catch_up`` fetches earlier ones after the answer. Nothing later than the
viewer's episode is ever fetched.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Final

from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.answering import AnswerModel, create_answer_model
from app.config import get_settings
from app.db import SessionLocal
from app.embeddings import Embedder, FakeEmbedder, VoyageEmbedder
from app.ingestion import ingest_episode
from app.models import Chunk, Episode, Season, Show
from app.opensubtitles import (
    FakeSubtitleSource,
    OpenSubtitlesClient,
    SubtitleSource,
)
from app.subtitles import ParsedCue, SubtitleParseError, parse_srt_lenient
from app.tvmaze import ShowDetails

logger = logging.getLogger(__name__)

MAX_TRIES: Final = 3
# Downloads catch-up leaves for the next episode the viewer starts today.
KEPT_DOWNLOADS: Final = 3
RETRY_MISSING_AFTER: Final = timedelta(days=1)


class NoSubtitlesError(LookupError):
    """No usable subtitle file exists for the episode."""


@dataclass(frozen=True)
class FetchTools:
    """How to open the provider clients; replaced with fakes in tests."""

    open_source: Callable[[], SubtitleSource]
    open_embedder: Callable[[], Embedder]
    open_summariser: Callable[[], AnswerModel]


def get_fetch_tools() -> FetchTools:
    settings = get_settings()

    def open_summariser() -> AnswerModel:
        return create_answer_model(settings.answer_model, fake=settings.fake_providers)

    if settings.fake_providers:
        return FetchTools(FakeSubtitleSource, FakeEmbedder, open_summariser)
    return FetchTools(OpenSubtitlesClient, VoyageEmbedder, open_summariser)


def add_show(session: Session, tvmaze_id: int, details: ShowDetails) -> Show:
    """Store a show and its episode numbers, or add newly aired ones."""
    slug = f"tvmaze-{tvmaze_id}"
    # Two taps on the same result must not collide.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(slug))))
    show = session.scalar(select(Show).where(Show.slug == slug))
    if show is None:
        show = Show(slug=slug)
        session.add(show)
    show.title = details.title[:300]
    show.imdb_id = details.imdb_id

    seasons = {season.number: season for season in show.seasons}
    for listed in details.episodes:
        season = seasons.get(listed.season)
        if season is None:
            season = seasons[listed.season] = Season(number=listed.season)
            show.seasons.append(season)
        if all(episode.number != listed.number for episode in season.episodes):
            season.episodes.append(
                Episode(
                    number=listed.number,
                    runtime_min=listed.runtime_min,
                    subtitles="wanted",
                    timing_confirmed=False,
                )
            )
    session.commit()
    return show


def ensure_episode(
    session: Session, tools: FetchTools, show_slug: str, season: int, episode: int
) -> None:
    """Fetch the viewer's episode if it has no subtitles yet.

    Unknown shows and episodes are left for ``answer_question`` to report.
    """
    row = session.scalar(
        select(Episode)
        .join(Season)
        .join(Show)
        .where(Show.slug == show_slug.strip())
        .where(Season.number == season, Episode.number == episode)
    )
    if row is None or row.subtitles == "ready":
        return
    if not _is_due(row):
        raise NoSubtitlesError
    with _open(tools) as (source, embedder):
        _fetch(session, row.id, source, embedder)


def ensure_previous_episode(
    session: Session, tools: FetchTools, show_slug: str, season: int, episode: int
) -> None:
    """Fetch the episode just before the viewer's, for a question at 0:00.

    Nothing in the viewer's own episode has been said yet, so it is not needed.
    A failure only matters when there is no other earlier episode to use.
    """
    rows = session.scalars(
        earlier_episodes(show_slug, season, episode).order_by(
            Season.number.desc(), Episode.number.desc()
        )
    ).all()
    if not rows or rows[0].subtitles == "ready" or not _is_due(rows[0]):
        return
    any_ready = any(row.subtitles == "ready" for row in rows)
    try:
        with _open(tools) as (source, embedder):
            _fetch(session, rows[0].id, source, embedder)
    except NoSubtitlesError:
        return
    except RuntimeError as exc:
        if not any_ready:
            raise
        logger.warning("fetching the previous episode failed: %s", exc)


# shortcut: one catch-up at a time in this process, and a restart drops it;
# the next question resumes it. Move to a job queue if there are more viewers.
_catching_up = Lock()


def catch_up(tools: FetchTools, show_slug: str, season: int, episode: int) -> None:
    """Fetch episodes before the viewer's, newest first. Runs after an answer."""
    if not _catching_up.acquire(blocking=False):
        return
    try:
        with SessionLocal() as session:
            rows = session.scalars(
                earlier_episodes(show_slug, season, episode)
                .where(Episode.subtitles != "ready")
                .order_by(Season.number.desc(), Episode.number.desc())
            ).all()
            due = [row.id for row in rows if _is_due(row)]
            session.commit()
            if not due:
                return
            with _open(tools) as (source, embedder):
                for episode_id in due:
                    if (
                        source.remaining is not None
                        and source.remaining <= KEPT_DOWNLOADS
                    ):
                        return
                    try:
                        _fetch(session, episode_id, source, embedder)
                    except NoSubtitlesError:
                        continue
    except RuntimeError as exc:
        logger.warning("catching up stopped: %s", exc)
    finally:
        _catching_up.release()


def count_unread(
    session: Session, show_slug: str, season: int, episode: int
) -> tuple[int, int]:
    """How many earlier episodes are (still to fetch, without subtitles)."""
    states = [
        row.subtitles
        for row in session.scalars(earlier_episodes(show_slug, season, episode))
    ]
    return states.count("wanted"), states.count("missing")


def set_timing(session: Session, chunk_id: int, heard_sec: float | None) -> bool:
    """Confirm a fetched episode's timing, moving it if a line was heard at
    another time. False if there is no such chunk.

    The move is measured from where the line is now, so a repeat is harmless.
    Clamping at zero can only delay a line, never reveal it early.
    """
    chunk = session.scalar(
        select(Chunk)
        .join(Show, Chunk.show_id == Show.id)
        .where(Chunk.id == chunk_id, Show.imdb_id.is_not(None))
    )
    if chunk is None:
        return False
    # Serialises two taps; the second then measures from the moved line.
    row = session.get_one(Episode, chunk.episode_id, with_for_update=True)
    session.refresh(chunk)
    if heard_sec is not None:
        shift = heard_sec - chunk.start_sec
        session.execute(
            update(Chunk)
            .where(Chunk.episode_id == row.id)
            .values(
                start_sec=func.greatest(Chunk.start_sec + shift, 0),
                end_sec=func.greatest(Chunk.end_sec + shift, 0),
            )
        )
    row.timing_confirmed = True
    session.commit()
    return True


@contextmanager
def _open(tools: FetchTools) -> Iterator[tuple[SubtitleSource, Embedder]]:
    with closing(tools.open_source()) as source:
        embedder = tools.open_embedder()
        try:
            yield source, embedder
        finally:
            if isinstance(embedder, VoyageEmbedder):
                embedder.close()


def _is_due(row: Episode) -> bool:
    return row.subtitles == "wanted" or (
        row.subtitles_checked_at is None
        or row.subtitles_checked_at < datetime.now(UTC) - RETRY_MISSING_AFTER
    )


def earlier_episodes(show_slug: str, season: int, episode: int) -> Select[Episode]:
    return (
        select(Episode)
        .join(Season)
        .join(Show)
        .where(
            Show.slug == show_slug.strip(),
            or_(
                Season.number < season,
                and_(Season.number == season, Episode.number < episode),
            ),
        )
    )


def _fetch(
    session: Session, episode_id: int, source: SubtitleSource, embedder: Embedder
) -> None:
    """Download and store one episode, or record that there is no file."""
    try:
        # The lock makes a second request wait, then see "ready".
        row = session.get_one(Episode, episode_id, with_for_update=True)
        if row.subtitles == "ready":
            session.commit()
            return
        show = row.season.show
        assert show.imdb_id is not None
        cues = _first_usable(source, show.imdb_id, row)
        row.subtitles_checked_at = datetime.now(UTC)
        if cues is None:
            row.subtitles = "missing"
            session.commit()
            raise NoSubtitlesError
        ingest_episode(
            session,
            cues,
            show_slug=show.slug,
            show_title=show.title,
            season=row.season.number,
            episode=row.number,
            embedder=embedder,
        )
        row.subtitles = "ready"
        session.commit()
    except Exception:
        session.rollback()
        raise


def _first_usable(
    source: SubtitleSource, imdb_id: int, row: Episode
) -> list[ParsedCue] | None:
    for file_id in source.find(imdb_id, row.season.number, row.number)[:MAX_TRIES]:
        try:
            cues = parse_srt_lenient(source.download(file_id))
        except SubtitleParseError:
            continue
        if _fits_runtime(cues, row.runtime_min):
            return cues
    return None


def _fits_runtime(cues: list[ParsedCue], runtime_min: int | None) -> bool:
    """Reject partial files, joined episodes and other shows' files."""
    if not runtime_min:
        return True
    last_sec = max(cue.end_sec for cue in cues)
    return 0.5 <= last_sec / (runtime_min * 60) <= 1.5
