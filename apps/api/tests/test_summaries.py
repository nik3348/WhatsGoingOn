"""Stored episode summaries: who gets one, when, and from what (offline)."""

from collections.abc import Callable

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_answering import add_chunk, db_session, make_show  # noqa: F401

from app.answering import FakeAnswerModel
from app.embeddings import FakeEmbedder
from app.ingestion import ingest_episode
from app.library import FetchTools
from app.models import Episode, Season, Show
from app.opensubtitles import FakeSubtitleSource
from app.subtitles import ParsedCue
from app.summaries import summarise_earlier

LINES = {
    (1, 1): "line-s1e1",
    (1, 2): "line-s1e2",
    (2, 1): "CANARY-current",
    (2, 2): "CANARY-later",
}


class FailsAfter(FakeAnswerModel):
    """Answers a number of times, then is unavailable."""

    def __init__(self, times: int) -> None:
        super().__init__(answer="Summary.")
        self.times = times

    def complete(self, *, system: str, user: str) -> str:
        if len(self.calls) >= self.times:
            raise RuntimeError("provider down")
        return super().complete(system=system, user=user)


@pytest.fixture
def show(
    db_session: Session,  # noqa: F811
    make_show: Callable[..., Show],  # noqa: F811
) -> Show:
    show = make_show()
    other = make_show(title="Other")
    for owner, (season, episode), text in [
        *((show, place, text) for place, text in LINES.items()),
        (other, (1, 1), "CANARY-other-show"),
    ]:
        add_chunk(
            db_session,
            show=owner,
            season=season,
            episode=episode,
            start_sec=0.0,
            end_sec=5.0,
            text=text,
            embedder=FakeEmbedder(),
        )
    db_session.commit()
    return show


def run(show: Show, model: FakeAnswerModel, max_chars: int = 1) -> None:
    tools = FetchTools(FakeSubtitleSource, FakeEmbedder, lambda: model)
    summarise_earlier(tools, show.slug, 2, 1, 600.0, max_chars)


def stored(session: Session, show: Show) -> dict[tuple[int, int], str | None]:
    rows = session.execute(
        select(Season.number, Episode.number, Episode.summary)
        .join(Episode)
        .where(Season.show_id == show.id)
    )
    summaries = {(season, number): summary for season, number, summary in rows}
    session.commit()
    return summaries


def test_only_earlier_episodes_are_summarised(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    model = FakeAnswerModel(answer="Summary.")
    run(show, model)

    assert stored(db_session, show) == {
        (1, 1): "Summary.",
        (1, 2): "Summary.",
        (2, 1): None,
        (2, 2): None,
    }
    # Oldest first: those are the ones that no longer fit in a prompt.
    oldest, newest = (user for _, user in model.calls)
    assert "line-s1e2" in newest
    assert "line-s1e1" not in newest
    assert "line-s1e1" in oldest
    assert "line-s1e2" not in oldest
    assert "CANARY" not in newest + oldest


def test_nothing_is_summarised_when_the_show_fits(show: Show) -> None:
    model = FakeAnswerModel()
    run(show, model, max_chars=100_000)
    assert model.calls == []


def test_a_summary_is_written_once(show: Show) -> None:
    model = FakeAnswerModel()
    run(show, model)
    run(show, model)
    assert len(model.calls) == 2


def test_a_failure_keeps_finished_summaries(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    run(show, FailsAfter(1))
    summaries = stored(db_session, show)
    assert summaries[(1, 1)] == "Summary."
    assert summaries[(1, 2)] is None

    run(show, FakeAnswerModel(answer="Later."))
    summaries = stored(db_session, show)
    assert summaries[(1, 1)] == "Summary."
    assert summaries[(1, 2)] == "Later."


class Refuses(FakeAnswerModel):
    """Never manages the episodes that contain ``line``."""

    def __init__(self, line: str) -> None:
        super().__init__(answer="Summary.")
        self.line = line

    def complete(self, *, system: str, user: str) -> str:
        super().complete(system=system, user=user)
        if self.line in user:
            raise RuntimeError("refused")
        return self.answer


def test_one_impossible_episode_does_not_block_the_others(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    run(show, Refuses("line-s1e1"))
    summaries = stored(db_session, show)
    assert summaries[(1, 1)] is None
    assert summaries[(1, 2)] == "Summary."


def test_an_outage_stops_after_a_few_calls(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    for episode in range(3, 10):
        add_chunk(
            db_session,
            show=show,
            season=1,
            episode=episode,
            start_sec=0.0,
            end_sec=5.0,
            text="line",
            embedder=FakeEmbedder(),
        )
    db_session.commit()
    model = Refuses("line")
    run(show, model)
    assert len(model.calls) == 3


def reingest(session: Session, show: Show) -> None:
    ingest_episode(
        session,
        [ParsedCue(start_sec=0.0, end_sec=5.0, text="new line")],
        show_slug=show.slug,
        show_title=show.title,
        season=1,
        episode=1,
        embedder=FakeEmbedder(),
    )
    session.commit()


def test_a_summary_of_replaced_subtitles_is_not_saved(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    class ReplacedMeanwhile(FakeAnswerModel):
        def complete(self, *, system: str, user: str) -> str:
            if not self.calls:
                reingest(db_session, show)
            return super().complete(system=system, user=user)

    run(show, ReplacedMeanwhile())
    assert stored(db_session, show)[(1, 1)] is None


def test_replacing_drops_a_summary_this_session_has_not_seen(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    row = db_session.scalar(
        select(Episode)
        .join(Season)
        .where(Season.show_id == show.id, Season.number == 1, Episode.number == 1)
    )
    assert row is not None
    assert row.summary is None
    db_session.commit()
    run(show, FakeAnswerModel())

    reingest(db_session, show)
    assert stored(db_session, show)[(1, 1)] is None


def test_replacing_subtitles_drops_the_summary(
    show: Show,
    db_session: Session,  # noqa: F811
) -> None:
    run(show, FakeAnswerModel())
    reingest(db_session, show)
    summaries = stored(db_session, show)
    assert summaries[(1, 1)] is None
    assert summaries[(1, 2)] is not None
