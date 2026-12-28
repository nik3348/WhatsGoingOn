"""PostgreSQL integration tests for idempotent per-episode ingestion.

These skip cleanly when the database is unreachable. Each test uses a fresh
show slug and deletes the show (and, by cascade, its rows) afterwards.
"""

from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import EMBEDDING_DIMENSIONS
from app.db import SessionLocal, ping_db
from app.embeddings import FAKE_EMBEDDING_MODEL, FakeEmbedder
from app.ingestion import IngestionResult, ingest_episode
from app.models import Chunk, Cue, Episode, Season, Show
from app.subtitles import ParsedCue, parse_file

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def db_session() -> Iterator[Session]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping ingestion tests")
    with SessionLocal() as session:
        yield session


@pytest.fixture
def make_show_slug(db_session: Session) -> Iterator[Callable[[], str]]:
    slugs: list[str] = []

    def factory() -> str:
        slug = f"ingest-test-{uuid4().hex}"
        slugs.append(slug)
        return slug

    yield factory

    db_session.rollback()
    if slugs:
        db_session.execute(delete(Show).where(Show.slug.in_(slugs)))
        db_session.commit()


def load_sample_cues() -> list[ParsedCue]:
    return parse_file(FIXTURES / "sample.srt")


def episode_for(
    session: Session,
    slug: str,
    *,
    season: int,
    episode: int,
) -> Episode:
    show = session.scalar(select(Show).where(Show.slug == slug))
    assert show is not None
    season_row = session.scalar(
        select(Season).where(Season.show_id == show.id, Season.number == season)
    )
    assert season_row is not None
    episode_row = session.scalar(
        select(Episode).where(
            Episode.season_id == season_row.id,
            Episode.number == episode,
        )
    )
    assert episode_row is not None
    return episode_row


def count_rows(
    session: Session, model: type[Cue] | type[Chunk], episode_id: int
) -> int:
    count = session.scalar(
        select(func.count()).select_from(model).where(model.episode_id == episode_id)
    )
    return int(count or 0)


def ingest_sample(
    session: Session,
    cues: list[ParsedCue],
    *,
    slug: str,
    season: int = 1,
    episode: int = 1,
    episode_title: str | None = "Pilot",
) -> IngestionResult:
    return ingest_episode(
        session,
        cues,
        show_slug=slug,
        show_title="Ingestion Test Show",
        season=season,
        episode=episode,
        episode_title=episode_title,
        embedder=FakeEmbedder(),
    )


def test_ingest_episode_stores_cues_and_chunk_metadata(
    db_session: Session,
    make_show_slug: Callable[[], str],
) -> None:
    slug = make_show_slug()
    cues = load_sample_cues()
    embedder = FakeEmbedder()

    result = ingest_episode(
        db_session,
        cues,
        show_slug=slug,
        show_title="Ingestion Test Show",
        season=1,
        episode=1,
        episode_title="Pilot",
        embedder=embedder,
    )

    assert (result.cue_count, result.chunk_count) == (3, 2)
    episode = episode_for(db_session, slug, season=1, episode=1)
    assert episode.id == result.episode_id
    assert episode.title == "Pilot"

    stored_cues = db_session.scalars(
        select(Cue).where(Cue.episode_id == episode.id).order_by(Cue.idx)
    ).all()
    assert [(cue.idx, cue.start_sec, cue.end_sec, cue.text) for cue in stored_cues] == [
        (0, 1.0, 3.25, "First line\nsecond line"),
        (1, 4.0, 6.5, "Hello & welcome"),
        (2, 3600.0, 3602.125, "Hour boundary"),
    ]

    chunks = db_session.scalars(
        select(Chunk).where(Chunk.episode_id == episode.id).order_by(Chunk.start_sec)
    ).all()
    assert len(chunks) == 2
    first, second = chunks

    assert first.show_id == result.show_id
    assert (first.season, first.episode) == (1, 1)
    assert first.start_sec == 1.0
    assert first.end_sec == 6.5
    assert first.text == "First line\nsecond line\nHello & welcome"
    assert len(first.embedding) == EMBEDDING_DIMENSIONS
    assert list(first.embedding) == pytest.approx(
        embedder.embed_documents([first.text])[0],
        rel=1e-6,
        abs=1e-6,
    )
    # Never the real model name: fake vectors must not match real queries.
    assert first.embedding_model == FAKE_EMBEDDING_MODEL

    assert second.start_sec == 3600.0
    assert second.end_sec == 3602.125
    assert second.text == "Hour boundary"


def test_reingesting_the_same_file_replaces_rows_without_duplicates(
    db_session: Session,
    make_show_slug: Callable[[], str],
) -> None:
    slug = make_show_slug()
    cues = load_sample_cues()

    first = ingest_sample(db_session, cues, slug=slug)
    first_chunk_ids = set(
        db_session.scalars(
            select(Chunk.id).where(Chunk.episode_id == first.episode_id)
        ).all()
    )
    db_session.rollback()

    second = ingest_sample(db_session, cues, slug=slug)

    assert second.show_id == first.show_id
    assert second.episode_id == first.episode_id
    assert (second.cue_count, second.chunk_count) == (3, 2)
    assert count_rows(db_session, Cue, second.episode_id) == 3
    assert count_rows(db_session, Chunk, second.episode_id) == 2

    second_chunk_ids = set(
        db_session.scalars(
            select(Chunk.id).where(Chunk.episode_id == second.episode_id)
        ).all()
    )
    assert len(second_chunk_ids) == 2
    assert first_chunk_ids.isdisjoint(second_chunk_ids)


def test_same_season_and_episode_numbers_are_scoped_by_show(
    db_session: Session,
    make_show_slug: Callable[[], str],
) -> None:
    slug_a = make_show_slug()
    slug_b = make_show_slug()
    cues = load_sample_cues()

    result_a = ingest_sample(db_session, cues, slug=slug_a)
    db_session.rollback()
    result_b = ingest_sample(db_session, cues, slug=slug_b)

    assert result_a.show_id != result_b.show_id
    assert result_a.episode_id != result_b.episode_id
    assert count_rows(db_session, Cue, result_a.episode_id) == 3
    assert count_rows(db_session, Cue, result_b.episode_id) == 3
    assert count_rows(db_session, Chunk, result_a.episode_id) == 2
    assert count_rows(db_session, Chunk, result_b.episode_id) == 2


def test_reingesting_one_episode_leaves_its_sibling_episode_intact(
    db_session: Session,
    make_show_slug: Callable[[], str],
) -> None:
    slug = make_show_slug()
    cues = load_sample_cues()

    first = ingest_sample(db_session, cues, slug=slug, episode=1)
    db_session.rollback()
    second = ingest_sample(db_session, cues, slug=slug, episode=2)
    db_session.rollback()

    second_chunk_ids = set(
        db_session.scalars(
            select(Chunk.id).where(Chunk.episode_id == second.episode_id)
        ).all()
    )
    db_session.rollback()

    ingest_sample(db_session, cues, slug=slug, episode=1)

    assert count_rows(db_session, Chunk, first.episode_id) == 2
    assert count_rows(db_session, Chunk, second.episode_id) == 2
    assert (
        set(
            db_session.scalars(
                select(Chunk.id).where(Chunk.episode_id == second.episode_id)
            ).all()
        )
        == second_chunk_ids
    )

    first_chunks = db_session.scalars(
        select(Chunk).where(Chunk.episode_id == first.episode_id)
    ).all()
    assert all(chunk.season == 1 for chunk in first_chunks)
    assert all(chunk.episode == 1 for chunk in first_chunks)
