"""Spoiler-boundary tests for retrieval, written before the query exists.

Canary chunks sit just past the cutoff and must never appear in results:
same-episode end_sec > now, next episode from second 0, next season, and a
chunk from another show. Allowed canaries must appear: same-episode
end_sec == now, earlier in the same episode, previous episode, previous
season.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import SessionLocal, ping_db
from app.embeddings import FAKE_EMBEDDING_MODEL, FakeEmbedder
from app.models import Chunk, Episode, Season, Show
from app.retrieval import (
    RetrievedChunk,
    Transcript,
    load_transcript,
    retrieve_chunks,
)

NOW = 600.0

CANARIES = {
    "CANARY-SPANS-NOW",
    "CANARY-ONE-MILLI-AFTER",
    "CANARY-PLUS-ONE-SECOND",
    "CANARY-NEXT-EPISODE",
    "CANARY-NEXT-SEASON",
    "CANARY-OTHER-SHOW",
    "CANARY-WRONG-MODEL",
}

ALLOWED = {
    "allowed-earlier-this-episode",
    "allowed-at-cutoff",
    "allowed-previous-episode",
    "allowed-previous-season",
}


@pytest.fixture
def db_session() -> Iterator[Session]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping retrieval tests")
    with SessionLocal() as session:
        yield session


@pytest.fixture
def make_show(db_session: Session) -> Iterator[Callable[..., Show]]:
    show_ids: list[int] = []

    def factory(title: str = "Retrieval Test Show") -> Show:
        show = Show(slug=f"retrieval-test-{uuid4().hex}", title=title)
        db_session.add(show)
        db_session.flush()
        show_ids.append(show.id)
        return show

    yield factory

    db_session.rollback()
    if show_ids:
        db_session.execute(delete(Show).where(Show.id.in_(show_ids)))
        db_session.commit()


def episode_row(
    session: Session, show: Show, season_number: int, episode_number: int
) -> Episode:
    season = session.scalar(
        select(Season).where(Season.show_id == show.id, Season.number == season_number)
    )
    if season is None:
        season = Season(show_id=show.id, number=season_number)
        session.add(season)
        session.flush()
    episode = session.scalar(
        select(Episode).where(
            Episode.season_id == season.id, Episode.number == episode_number
        )
    )
    if episode is None:
        episode = Episode(season_id=season.id, number=episode_number)
        session.add(episode)
        session.flush()
    return episode


def add_chunk(
    session: Session,
    *,
    show: Show,
    season: int,
    episode: int,
    start_sec: float,
    end_sec: float,
    text: str,
    embedder: FakeEmbedder,
    embedding_model: str = FAKE_EMBEDDING_MODEL,
    embedding: list[float] | None = None,
) -> Chunk:
    episode_row_id = episode_row(session, show, season, episode).id
    chunk = Chunk(
        episode_id=episode_row_id,
        show_id=show.id,
        season=season,
        episode=episode,
        start_sec=start_sec,
        end_sec=end_sec,
        text=text,
        embedding=(
            embedding if embedding is not None else embedder.embed_documents([text])[0]
        ),
        embedding_model=embedding_model,
    )
    session.add(chunk)
    session.flush()
    return chunk


@dataclass(frozen=True)
class Seeded:
    show: Show
    other_show: Show
    embedder: FakeEmbedder


@pytest.fixture
def seeded(db_session: Session, make_show: Callable[..., Show]) -> Seeded:
    embedder = FakeEmbedder()
    show = make_show()
    other_show = make_show(title="Other Show")

    for season, episode, start, end, text in [
        # Allowed: earlier in the same episode, and exactly at the cutoff.
        (1, 1, 0.0, 100.0, "allowed-earlier-this-episode"),
        (1, 1, 590.0, NOW, "allowed-at-cutoff"),
        # Allowed: lexicographically earlier than S1E1.
        (1, 0, 0.0, 5.0, "allowed-previous-episode"),
        (0, 1, 0.0, 5.0, "allowed-previous-season"),
        # Denied: same episode, past the cutoff (spanning, +1ms, +1s).
        (1, 1, 590.0, 630.0, "CANARY-SPANS-NOW"),
        (1, 1, 600.0, 600.001, "CANARY-ONE-MILLI-AFTER"),
        (1, 1, 600.0, NOW + 1.0, "CANARY-PLUS-ONE-SECOND"),
        # Denied: later episodes/seasons from their first second.
        (1, 2, 0.0, 5.0, "CANARY-NEXT-EPISODE"),
        (2, 1, 0.0, 5.0, "CANARY-NEXT-SEASON"),
    ]:
        add_chunk(
            db_session,
            show=show,
            season=season,
            episode=episode,
            start_sec=start,
            end_sec=end,
            text=text,
            embedder=embedder,
        )

    add_chunk(
        db_session,
        show=other_show,
        season=1,
        episode=1,
        start_sec=0.0,
        end_sec=5.0,
        text="CANARY-OTHER-SHOW",
        embedder=embedder,
    )
    add_chunk(
        db_session,
        show=show,
        season=1,
        episode=1,
        start_sec=0.0,
        end_sec=5.0,
        text="CANARY-WRONG-MODEL",
        embedder=embedder,
        embedding_model="some-other-model",
    )
    db_session.commit()
    return Seeded(show=show, other_show=other_show, embedder=embedder)


def retrieve(
    session: Session,
    seeded: Seeded,
    *,
    query: str = "what is happening?",
    limit: int = 50,
) -> list[RetrievedChunk]:
    return retrieve_chunks(
        session,
        show_id=seeded.show.id,
        season=1,
        episode=1,
        timestamp_sec=NOW,
        query=query,
        embedder=seeded.embedder,
        limit=limit,
    )


def test_cutoff_returns_only_allowed_chunks(
    seeded: Seeded, db_session: Session
) -> None:
    results = retrieve(db_session, seeded)

    texts = {result.text for result in results}
    assert texts == ALLOWED
    assert texts.isdisjoint(CANARIES)


def test_same_episode_end_sec_at_now_is_allowed(
    seeded: Seeded, db_session: Session
) -> None:
    results = retrieve(db_session, seeded)

    assert [result.text for result in results if result.text == "allowed-at-cutoff"]
    at_cutoff = next(result for result in results if result.text == "allowed-at-cutoff")
    assert at_cutoff.end_sec == NOW
    assert at_cutoff.season == 1
    assert at_cutoff.episode == 1


@pytest.mark.parametrize(
    "canary",
    [
        "CANARY-SPANS-NOW",
        "CANARY-ONE-MILLI-AFTER",
        "CANARY-PLUS-ONE-SECOND",
        "CANARY-NEXT-EPISODE",
        "CANARY-NEXT-SEASON",
        "CANARY-OTHER-SHOW",
        "CANARY-WRONG-MODEL",
    ],
)
def test_canary_never_reaches_retrieved_context(
    seeded: Seeded, db_session: Session, canary: str
) -> None:
    results = retrieve(db_session, seeded, query=canary)

    assert canary not in {result.text for result in results}


def test_filter_runs_before_ranking_and_limit(
    seeded: Seeded, db_session: Session
) -> None:
    # The denied canary's embedding is identical to the query, so an
    # unfiltered ORDER BY + LIMIT 1 would return it with distance 0.
    query = "CANARY-SPANS-NOW"
    canary_distance = db_session.scalar(
        select(
            Chunk.embedding.cosine_distance(seeded.embedder.embed_query(query))
        ).where(Chunk.text == query)
    )
    assert canary_distance == pytest.approx(0.0, abs=1e-6)

    results = retrieve(db_session, seeded, query=query, limit=1)

    assert len(results) == 1
    assert results[0].text not in CANARIES


def test_earlier_season_with_later_episode_number_is_allowed(
    db_session: Session, make_show: Callable[..., Show]
) -> None:
    # (season, episode) must be compared lexicographically: a viewer at
    # S2E1 has finished S1E5, even though 5 > 1.
    embedder = FakeEmbedder()
    show = make_show()
    add_chunk(
        db_session,
        show=show,
        season=1,
        episode=5,
        start_sec=0.0,
        end_sec=9999.0,
        text="allowed-earlier-season",
        embedder=embedder,
    )
    add_chunk(
        db_session,
        show=show,
        season=2,
        episode=2,
        start_sec=0.0,
        end_sec=5.0,
        text="CANARY-LATER-EPISODE",
        embedder=embedder,
    )
    db_session.commit()

    results = retrieve_chunks(
        db_session,
        show_id=show.id,
        season=2,
        episode=1,
        timestamp_sec=NOW,
        query="anything",
        embedder=embedder,
        limit=50,
    )

    texts = {result.text for result in results}
    assert "allowed-earlier-season" in texts
    assert "CANARY-LATER-EPISODE" not in texts


def test_later_season_with_lower_episode_number_is_denied(
    db_session: Session, make_show: Callable[..., Show]
) -> None:
    # Catches an independent per-field comparison (season < now OR
    # episode < now): a viewer at S2E5 must never receive S3E1 merely
    # because 1 < 5.
    embedder = FakeEmbedder()
    show = make_show()
    add_chunk(
        db_session,
        show=show,
        season=1,
        episode=9,
        start_sec=0.0,
        end_sec=5.0,
        text="allowed-earlier-season-high-episode",
        embedder=embedder,
    )
    add_chunk(
        db_session,
        show=show,
        season=2,
        episode=5,
        start_sec=0.0,
        end_sec=5.0,
        text="allowed-current-episode",
        embedder=embedder,
    )
    add_chunk(
        db_session,
        show=show,
        season=3,
        episode=1,
        start_sec=0.0,
        end_sec=5.0,
        text="CANARY-NEXT-SEASON-LOW-EPISODE",
        embedder=embedder,
    )
    db_session.commit()

    results = retrieve_chunks(
        db_session,
        show_id=show.id,
        season=2,
        episode=5,
        timestamp_sec=NOW,
        query="anything",
        embedder=embedder,
        limit=50,
    )

    texts = {result.text for result in results}
    assert "allowed-earlier-season-high-episode" in texts
    assert "allowed-current-episode" in texts
    assert "CANARY-NEXT-SEASON-LOW-EPISODE" not in texts


def test_limit_is_filled_only_with_allowed_chunks(
    db_session: Session, make_show: Callable[..., Show]
) -> None:
    # An over-fetch-then-filter implementation with a buffer smaller than
    # the number of denied canaries returns zero rows here: every
    # top-ranked chunk is a denied canary with distance 0.
    embedder = FakeEmbedder()
    query = "perfect match for every denied canary"
    denied_vector = embedder.embed_documents([query])[0]
    show = make_show()

    for index in range(8):
        add_chunk(
            db_session,
            show=show,
            season=1,
            episode=1,
            start_sec=0.0,
            end_sec=10.0,
            text=f"allowed-{index}",
            embedder=embedder,
        )
    for index in range(100):
        add_chunk(
            db_session,
            show=show,
            season=1,
            episode=1,
            start_sec=600.0,
            end_sec=601.0 + index,
            text=f"CANARY-DENIED-{index}",
            embedder=embedder,
            embedding=denied_vector,
        )
    db_session.commit()

    results = retrieve_chunks(
        db_session,
        show_id=show.id,
        season=1,
        episode=1,
        timestamp_sec=NOW,
        query=query,
        embedder=embedder,
        limit=8,
    )

    assert len(results) == 8
    assert {result.text for result in results} == {
        f"allowed-{index}" for index in range(8)
    }
    assert not any(result.text.startswith("CANARY") for result in results)


def test_previous_episode_is_allowed(seeded: Seeded, db_session: Session) -> None:
    results = retrieve(db_session, seeded)

    texts = {result.text for result in results}
    assert "allowed-previous-episode" in texts
    assert "allowed-previous-season" in texts


def test_results_carry_cutoff_metadata(seeded: Seeded, db_session: Session) -> None:
    results = retrieve(db_session, seeded)

    assert results
    for result in results:
        assert result.season >= 0
        assert result.episode >= 0
        assert result.end_sec <= NOW
        assert result.start_sec <= result.end_sec
        assert result.distance >= -1e-6


def test_unknown_show_id_returns_no_chunks(seeded: Seeded, db_session: Session) -> None:
    # Show existence is validated by answer_question before retrieval;
    # an unknown id here simply matches no chunks (and leaks none).
    results = retrieve_chunks(
        db_session,
        show_id=seeded.show.id + 999_999,
        season=1,
        episode=1,
        timestamp_sec=NOW,
        query="hello",
        embedder=seeded.embedder,
    )

    assert results == []


@pytest.mark.parametrize("limit", [0, -1])
def test_invalid_limit_is_rejected(
    seeded: Seeded, db_session: Session, limit: int
) -> None:
    with pytest.raises(ValueError):
        retrieve_chunks(
            db_session,
            show_id=seeded.show.id,
            season=1,
            episode=1,
            timestamp_sec=NOW,
            query="hello",
            embedder=seeded.embedder,
            limit=limit,
        )


def test_negative_timestamp_is_rejected(seeded: Seeded, db_session: Session) -> None:
    with pytest.raises(ValueError):
        retrieve_chunks(
            db_session,
            show_id=seeded.show.id,
            season=1,
            episode=1,
            timestamp_sec=-1.0,
            query="hello",
            embedder=seeded.embedder,
        )


def test_query_embedding_dimension_is_validated(
    seeded: Seeded, db_session: Session
) -> None:
    class WrongDimensionEmbedder(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            return [0.0] * 3

    with pytest.raises(ValueError, match="dimension"):
        retrieve_chunks(
            db_session,
            show_id=seeded.show.id,
            season=1,
            episode=1,
            timestamp_sec=NOW,
            query="hello",
            embedder=WrongDimensionEmbedder(),
        )


def test_query_from_another_embedding_model_matches_nothing(
    seeded: Seeded, db_session: Session
) -> None:
    class OtherModelEmbedder(FakeEmbedder):
        model = "yet-another-model"

    results = retrieve_chunks(
        db_session,
        show_id=seeded.show.id,
        season=1,
        episode=1,
        timestamp_sec=NOW,
        query="allowed-at-cutoff",
        embedder=OtherModelEmbedder(),
    )

    assert results == []


def test_exclude_ids_applies_before_limit(seeded: Seeded, db_session: Session) -> None:
    query = "allowed-at-cutoff"
    best = retrieve(db_session, seeded, query=query, limit=1)[0]
    assert best.text == query

    results = retrieve_chunks(
        db_session,
        show_id=seeded.show.id,
        season=1,
        episode=1,
        timestamp_sec=NOW,
        query=query,
        embedder=seeded.embedder,
        limit=1,
        exclude_ids=[best.id],
    )

    assert len(results) == 1
    assert results[0].id != best.id


# --- transcript --------------------------------------------------------------


def transcript(
    session: Session,
    show_id: int,
    *,
    season: int = 1,
    episode: int = 1,
    timestamp_sec: float = NOW,
    max_chars: int = 100_000,
) -> Transcript:
    return load_transcript(
        session,
        show_id=show_id,
        season=season,
        episode=episode,
        timestamp_sec=timestamp_sec,
        max_chars=max_chars,
    )


def test_transcript_is_every_allowed_chunk_in_story_order(
    seeded: Seeded, db_session: Session
) -> None:
    result = transcript(db_session, seeded.show.id)

    assert result.complete
    # CANARY-WRONG-MODEL is allowed by time and only mislabelled as a vector;
    # the transcript uses text alone, so it belongs here.
    assert [chunk.text for chunk in result.chunks] == [
        "allowed-previous-season",
        "allowed-previous-episode",
        "allowed-earlier-this-episode",
        "CANARY-WRONG-MODEL",
        "allowed-at-cutoff",
    ]


def test_transcript_over_budget_keeps_the_current_scene(
    seeded: Seeded, db_session: Session
) -> None:
    # Denied chunks are newer than the current scene: if they counted, they
    # would use up the budget and the scene itself would be dropped.
    result = transcript(db_session, seeded.show.id, max_chars=1)

    assert [chunk.text for chunk in result.chunks] == ["allowed-at-cutoff"]
    assert not result.complete


@pytest.mark.parametrize(
    ("season", "episode", "timestamp_sec", "expected"),
    [
        (0, 0, NOW, []),
        (0, 1, 4.0, []),
        (0, 1, 5.0, ["allowed-previous-season"]),
        (1, 0, 0.0, ["allowed-previous-season"]),
    ],
)
def test_transcript_position_boundaries(
    seeded: Seeded,
    db_session: Session,
    season: int,
    episode: int,
    timestamp_sec: float,
    expected: list[str],
) -> None:
    result = transcript(
        db_session,
        seeded.show.id,
        season=season,
        episode=episode,
        timestamp_sec=timestamp_sec,
    )

    # Later chunks exist but must not make this look truncated.
    assert result.complete
    assert [chunk.text for chunk in result.chunks] == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"season": -1},
        {"episode": -1},
        {"timestamp_sec": -1.0},
        {"timestamp_sec": float("nan")},
        {"max_chars": 0},
    ],
)
def test_transcript_rejects_invalid_input(
    seeded: Seeded, db_session: Session, overrides: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        transcript(db_session, seeded.show.id, **overrides)
