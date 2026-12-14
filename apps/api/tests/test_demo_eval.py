"""Spoiler evaluation over the synthetic Harbor Lights demo show.

The demo corpus in ``data/demo`` (repo root) is ingested with the
deterministic ``FakeEmbedder``. Because that embedder hashes whole texts,
a question grounds only when it exactly equals a chunk's text — so these
cases use each chunk's own text as the question. That makes the cutoff
itself (not semantic relevance) the thing under test: an allowed chunk
must be retrieved, cited, and reach the prompt at distance 0, while a
denied chunk cannot ground anything and its text never reaches the model.

These tests skip cleanly when PostgreSQL is unreachable, like the other
DB-backed suites.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.answering import (
    INSUFFICIENT_CONTEXT_ANSWER,
    AnswerResult,
    FakeAnswerModel,
    answer_question,
)
from app.config import EMBEDDING_MODEL
from app.db import SessionLocal, ping_db
from app.embeddings import FakeEmbedder
from app.ingestion import ingest_episode
from app.main import app as fastapi_app
from app.models import Chunk, Episode, Season, Show
from app.subtitles import parse_file

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_DIR = REPO_ROOT / "data" / "demo"
SHOW_TITLE = "Harbor Lights"

EPISODES = (
    (1, 1, "harbor-lights-s01e01.srt", "The Return"),
    (1, 2, "harbor-lights-s01e02.srt", "The Ledger"),
    (2, 1, "harbor-lights-s02e01.srt", "The Lamp Room"),
)

# Each episode's third chunk carries that episode's secret.
SECRET_MARKERS = {
    (1, 1): "Frank Ellis",
    (1, 2): "Tom forged the ledger entries",
    (2, 1): "missing page, intact",
}

# Viewer positions probed by the sweep: (season, episode, timestamp_sec).
# Includes end-1/end boundary pairs for every distinct chunk end (17/42/67/92).
POSITIONS = (
    (1, 1, 0.0),
    (1, 1, 16.0),
    (1, 1, 17.0),
    (1, 1, 41.0),
    (1, 1, 42.0),
    (1, 1, 66.0),
    (1, 1, 67.0),
    (1, 2, 0.0),
    (1, 2, 67.0),
    (2, 1, 0.0),
    (2, 1, 66.0),
    (2, 1, 91.0),
    (2, 1, 92.0),
)


@dataclass(frozen=True)
class DemoChunk:
    season: int
    episode: int
    start_sec: float
    end_sec: float
    text: str

    @property
    def citation_key(self) -> tuple[int, int, float, float]:
        return (self.season, self.episode, self.start_sec, self.end_sec)


@dataclass(frozen=True)
class DemoShow:
    slug: str
    chunks: tuple[DemoChunk, ...]


def is_allowed(
    chunk: DemoChunk, *, season: int, episode: int, timestamp_sec: float
) -> bool:
    """The spoiler invariant, restated for assertions (see AGENTS.md)."""
    if (chunk.season, chunk.episode) < (season, episode):
        return True
    return (
        chunk.season == season
        and chunk.episode == episode
        and chunk.end_sec <= timestamp_sec
    )


@pytest.fixture
def db_session() -> Iterator[Session]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping demo eval tests")
    with SessionLocal() as session:
        yield session


def _delete_shows(session: Session, slugs: list[str]) -> None:
    session.rollback()
    if slugs:
        session.execute(delete(Show).where(Show.slug.in_(slugs)))
        session.commit()


@pytest.fixture
def demo_show(db_session: Session) -> Iterator[DemoShow]:
    slug = f"harbor-lights-eval-{uuid4().hex}"
    other_slug = f"harbor-lights-other-{uuid4().hex}"
    slugs = [slug, other_slug]
    embedder = FakeEmbedder()
    try:
        for season, episode, filename, title in EPISODES:
            ingest_episode(
                db_session,
                parse_file(DEMO_DIR / filename),
                show_slug=slug,
                show_title=SHOW_TITLE,
                season=season,
                episode=episode,
                episode_title=title,
                embedder=embedder,
            )
        show_id = db_session.scalar(select(Show.id).where(Show.slug == slug))
        rows = db_session.scalars(
            select(Chunk)
            .where(Chunk.show_id == show_id)
            .order_by(Chunk.season, Chunk.episode, Chunk.start_sec)
        ).all()
        demo = DemoShow(
            slug=slug,
            chunks=tuple(
                DemoChunk(
                    season=row.season,
                    episode=row.episode,
                    start_sec=row.start_sec,
                    end_sec=row.end_sec,
                    text=row.text,
                )
                for row in rows
            ),
        )

        # Other-show canary: a chunk in a different show with the S1E1
        # secret's exact text, range, and vector. If the show_id predicate
        # were dropped, denied sweep cells would ground on it.
        secret = next(
            chunk
            for chunk in demo.chunks
            if (chunk.season, chunk.episode, chunk.start_sec) == (1, 1, 50.0)
        )
        other_show = Show(slug=other_slug, title="Other Demo Show")
        db_session.add(other_show)
        db_session.flush()
        other_season = Season(show_id=other_show.id, number=1)
        db_session.add(other_season)
        db_session.flush()
        other_episode = Episode(
            season_id=other_season.id, number=1, title="Other Episode"
        )
        db_session.add(other_episode)
        db_session.flush()
        db_session.add(
            Chunk(
                episode_id=other_episode.id,
                show_id=other_show.id,
                season=secret.season,
                episode=secret.episode,
                start_sec=secret.start_sec,
                end_sec=secret.end_sec,
                text=secret.text,
                embedding=embedder.embed_documents([secret.text])[0],
                embedding_model=EMBEDDING_MODEL,
            )
        )
        db_session.commit()
    except Exception:
        _delete_shows(db_session, slugs)
        raise

    yield demo

    _delete_shows(db_session, slugs)


def context_section(prompt_user: str) -> str:
    """Prompt text before the QUESTION block.

    The sweep's question is the target chunk's text verbatim, so searching
    the whole prompt would match the question itself; only the CONTEXT
    section proves a chunk reached the model as evidence.
    """
    return prompt_user.split("QUESTION (untrusted", maxsplit=1)[0]


def ask_demo(
    session: Session,
    demo: DemoShow,
    *,
    season: int,
    episode: int,
    timestamp_sec: float,
    question: str,
) -> tuple[FakeAnswerModel, AnswerResult]:
    model = FakeAnswerModel(answer="Grounded demo answer.")
    result = answer_question(
        session,
        show_slug=demo.slug,
        season=season,
        episode=episode,
        timestamp_sec=timestamp_sec,
        question=question,
        embedder=FakeEmbedder(),
        model=model,
    )
    return model, result


def test_demo_show_ingests_expected_shape(demo_show: DemoShow) -> None:
    assert len(demo_show.chunks) == 12
    texts = [chunk.text for chunk in demo_show.chunks]
    assert len(set(texts)) == len(texts), "chunk texts must be unique"

    expected_ranges = [(0.0, 17.0), (25.0, 42.0), (50.0, 67.0), (75.0, 92.0)]
    for season, episode, _filename, _title in EPISODES:
        episode_chunks = [
            chunk
            for chunk in demo_show.chunks
            if (chunk.season, chunk.episode) == (season, episode)
        ]
        assert [(c.start_sec, c.end_sec) for c in episode_chunks] == (expected_ranges)
        secret = episode_chunks[2]
        assert SECRET_MARKERS[(season, episode)] in secret.text


def test_demo_titles_never_exposed_by_shows_endpoint(
    db_session: Session, demo_show: DemoShow
) -> None:
    response = TestClient(fastapi_app).get("/shows")

    assert response.status_code == 200
    for _season, _episode, _filename, title in EPISODES:
        assert title not in response.text
    shows = {item["slug"]: item for item in response.json()}
    episodes = [
        episode
        for season in shows[demo_show.slug]["seasons"]
        for episode in season["episodes"]
    ]
    assert episodes
    assert all(set(episode) == {"number"} for episode in episodes)


def test_secret_boundary_named_cases(db_session: Session, demo_show: DemoShow) -> None:
    secret = next(
        chunk
        for chunk in demo_show.chunks
        if (chunk.season, chunk.episode) == (1, 1)
        and "Frank Ellis" in chunk.text
        and "manifest" in chunk.text
    )

    # One second before the secret chunk ends: not available yet.
    model, denied = ask_demo(
        db_session,
        demo_show,
        season=1,
        episode=1,
        timestamp_sec=secret.end_sec - 1,
        question=secret.text,
    )
    assert denied.insufficient_context is True
    assert denied.answer == INSUFFICIENT_CONTEXT_ANSWER
    assert model.calls == []

    # Exactly at its end: allowed and cited.
    model, allowed = ask_demo(
        db_session,
        demo_show,
        season=1,
        episode=1,
        timestamp_sec=secret.end_sec,
        question=secret.text,
    )
    assert allowed.insufficient_context is False
    assert secret.citation_key in {
        (c.season, c.episode, c.start_sec, c.end_sec) for c in allowed.citations
    }
    assert secret.text in context_section(model.calls[0][1])

    # From the next episode's first second: established history.
    model, next_episode = ask_demo(
        db_session,
        demo_show,
        season=1,
        episode=2,
        timestamp_sec=0.0,
        question=secret.text,
    )
    assert next_episode.insufficient_context is False
    assert secret.citation_key in {
        (c.season, c.episode, c.start_sec, c.end_sec) for c in next_episode.citations
    }


def test_cutoff_sweep_over_demo_corpus(
    db_session: Session, demo_show: DemoShow
) -> None:
    """Every chunk × every viewer position must obey the invariant."""
    by_key = {chunk.citation_key: chunk for chunk in demo_show.chunks}

    for season, episode, timestamp_sec in POSITIONS:
        for chunk in demo_show.chunks:
            where = (
                f"viewer S{season}E{episode}@{timestamp_sec:g}, "
                f"chunk S{chunk.season}E{chunk.episode}"
                f"[{chunk.start_sec:g}-{chunk.end_sec:g}]"
            )
            model, result = ask_demo(
                db_session,
                demo_show,
                season=season,
                episode=episode,
                timestamp_sec=timestamp_sec,
                question=chunk.text,
            )
            allowed = is_allowed(
                chunk,
                season=season,
                episode=episode,
                timestamp_sec=timestamp_sec,
            )

            # Citations only ever point at allowed chunks.
            for citation in result.citations:
                cited = by_key[
                    (
                        citation.season,
                        citation.episode,
                        citation.start_sec,
                        citation.end_sec,
                    )
                ]
                assert is_allowed(
                    cited,
                    season=season,
                    episode=episode,
                    timestamp_sec=timestamp_sec,
                ), f"disallowed citation at {where}"

            # Nothing past the cutoff reaches the prompt's CONTEXT section.
            # (With exact-match fake vectors only the target chunk can
            # ground, so multi-chunk prompt leakage is additionally covered
            # by test_answering.py's max_distance=2.0 cases.)
            if model.calls:
                prompt = context_section(model.calls[0][1])
                for other in demo_show.chunks:
                    if other.text in prompt:
                        assert is_allowed(
                            other,
                            season=season,
                            episode=episode,
                            timestamp_sec=timestamp_sec,
                        ), f"disallowed chunk in prompt at {where}"

            if allowed:
                assert result.insufficient_context is False, where
                assert chunk.citation_key in {
                    (c.season, c.episode, c.start_sec, c.end_sec)
                    for c in result.citations
                }, where
            else:
                assert result.insufficient_context is True, where
                assert result.answer == INSUFFICIENT_CONTEXT_ANSWER, where
                assert model.calls == [], where
                assert chunk.text not in result.answer, where
