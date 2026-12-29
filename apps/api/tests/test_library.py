"""Provider clients, fetching, catch-up and timing (all offline)."""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from test_answering import _test_resolver

from app import config
from app.answering import FakeAnswerModel
from app.api import get_answer_models, get_embedder
from app.db import SessionLocal, ping_db
from app.embeddings import FakeEmbedder
from app.library import FetchTools, add_show, get_fetch_tools
from app.main import app as fastapi_app
from app.models import Chunk, Cue, Episode, Season, Show
from app.opensubtitles import (
    DownloadLimitError,
    FakeSubtitleSource,
    OpenSubtitlesClient,
    SubtitleSourceError,
)
from app.subtitles import SubtitleParseError, parse_srt_lenient
from app.tvmaze import ListedEpisode, ShowDetails, TvMazeClient, get_catalogue

# --- Tolerant parsing ---------------------------------------------------------


def test_lenient_srt_keeps_good_cues() -> None:
    cues = parse_srt_lenient(
        "1\n00:00:01,000 --> 00:00:02,000\nFirst\n\nstill first\n"
        "2\n00:00:05,000 --> 00:00:06,000\nNo blank line before\n\n"
        "3\n00:00:07,000 --> 00:00:08,000\n\n"
        "4\n00:00:10,000 --> 00:00:09,000\nBackwards\n\n"
        "5\n00:00:11,000 --> 00:00:12,000\nLast\n"
    )

    assert [(cue.end_sec, cue.text) for cue in cues] == [
        (2.0, "First\nstill first"),
        (6.0, "No blank line before"),
        (12.0, "Last"),
    ]


def test_lenient_srt_without_cues_is_rejected() -> None:
    with pytest.raises(SubtitleParseError):
        parse_srt_lenient("<html>Not a subtitle</html>")


# --- Provider clients ---------------------------------------------------------


def test_tvmaze_returns_no_spoilers_and_only_aired_episodes() -> None:
    show = {
        "id": 7,
        "name": "A Show",
        "premiered": "2019-01-01",
        "summary": "SPOILER",
        "externals": {"imdb": "tt0012345"},
    }

    def episode(number: int | None, airstamp: str) -> dict[str, Any]:
        return {
            "season": 1,
            "number": number,
            "name": "SPOILER",
            "runtime": 45,
            "airstamp": airstamp,
        }

    aired = "2019-01-01T12:00:00+00:00"
    episodes = [
        episode(1, aired),
        episode(None, aired),
        episode(2, "2999-01-01T12:00:00+00:00"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search/shows":
            no_imdb = {**show, "id": 8, "externals": {"imdb": None}}
            return httpx.Response(200, json=[{"show": show}, {"show": no_imdb}])
        if request.url.path == "/shows/7":
            return httpx.Response(
                200, json={**show, "_embedded": {"episodes": episodes}}
            )
        return httpx.Response(404)

    client = TvMazeClient(transport=httpx.MockTransport(handler))

    found = client.search("a show")
    assert [(item.tvmaze_id, item.year) for item in found] == [(7, "2019")]
    details = client.show(7)
    assert details == ShowDetails("A Show", 12345, (ListedEpisode(1, 1, 45),))
    assert client.show(9) is None


def _file(file_id: int, **overrides: Any) -> dict[str, Any]:
    attributes: dict[str, Any] = {
        "hearing_impaired": False,
        "download_count": 10,
        "ai_translated": False,
        "machine_translated": False,
        "foreign_parts_only": False,
        "feature_details": {"season_number": 1, "episode_number": 2},
        "files": [{"file_id": file_id}],
    }
    return {"attributes": {**attributes, **overrides}}


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUBTITLES_API_KEY", "the-key")
    monkeypatch.setenv("OPENSUBTITLES_USERNAME", "me")
    monkeypatch.setenv("OPENSUBTITLES_PASSWORD", "the-password")


@pytest.mark.usefixtures("account")
def test_opensubtitles_picks_and_downloads() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "files.example":
            return httpx.Response(200, content="\ufeffsubtitle text".encode())
        if request.url.path.endswith("/login"):
            return httpx.Response(
                200, json={"token": "jwt", "base_url": "evil.example"}
            )
        if request.url.path.endswith("/download"):
            return httpx.Response(
                200, json={"link": "https://files.example/x.srt", "remaining": 19}
            )
        wrong = {"season_number": 1, "episode_number": 3}
        two_files = [{"file_id": 1}, {"file_id": 2}]
        return httpx.Response(
            200,
            json={
                "data": [
                    _file(1, download_count=5),
                    _file(2, download_count=500),
                    _file(3, hearing_impaired=True),
                    _file(4, download_count=900, feature_details=wrong),
                    _file(5, download_count=900, ai_translated=True),
                    _file(6, download_count=900, foreign_parts_only=True),
                    _file(7, download_count=900, files=two_files),
                ]
            },
        )

    client = OpenSubtitlesClient(transport=httpx.MockTransport(handler))

    assert client.find(12345, 1, 2) == [3, 2, 1]
    assert client.download(3) == "subtitle text"
    assert client.remaining == 19
    search, login, download, file = requests
    assert dict(search.url.params)["parent_imdb_id"] == "12345"
    assert login.headers["Api-Key"] == "the-key"
    assert download.headers["Authorization"] == "Bearer jwt"
    # An unexpected host from the login reply is ignored.
    assert download.url.host == "api.opensubtitles.com"
    assert "Api-Key" not in file.headers
    assert "Authorization" not in file.headers


@pytest.mark.usefixtures("account")
def test_opensubtitles_limit_and_failure_are_told_apart() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"token": "jwt"})
        return httpx.Response(406 if request.method == "POST" else 500)

    client = OpenSubtitlesClient(transport=httpx.MockTransport(handler))

    with pytest.raises(DownloadLimitError):
        client.download(1)
    with pytest.raises(SubtitleSourceError) as failure:
        client.find(1, 1, 1)
    assert not isinstance(failure.value, DownloadLimitError)
    assert "the-key" not in str(failure.value)


def test_opensubtitles_needs_an_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUBTITLES_API_KEY", "")
    with pytest.raises(SubtitleSourceError):
        OpenSubtitlesClient()


# --- Asking about a fetched show ----------------------------------------------

LISTED = (
    ListedEpisode(1, 1, 20),
    ListedEpisode(1, 2, 20),
    ListedEpisode(2, 1, 20),
    ListedEpisode(2, 2, 20),
    ListedEpisode(3, 1, 20),
)


class World:
    """A test client plus the fakes behind it."""

    def __init__(self, client: TestClient, session: Session, show: Show) -> None:
        self.client = client
        self.session = session
        self.show = show
        self.source = FakeSubtitleSource()
        self.model = FakeAnswerModel(answer="Answer. [1]")
        self.summariser = FakeAnswerModel(answer="Summary.")

    def ask(self, season: int, episode: int, sec: float) -> httpx.Response:
        return self.client.post(
            "/ask",
            json={
                "show_slug": self.show.slug,
                "season": season,
                "episode": episode,
                "timestamp_sec": sec,
                "question": "What is going on here?",
            },
        )

    def prompt(self) -> str:
        return self.model.calls[-1][1]

    def states(self) -> dict[tuple[int, int], str]:
        rows = self.session.execute(
            select(Season.number, Episode.number, Episode.subtitles)
            .join(Episode)
            .where(Season.show_id == self.show.id)
        )
        states = {(season, number): state for season, number, state in rows}
        self.session.commit()
        return states


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping library tests")
    for name in ("GUEST_DAILY_ASKS", "USER_DAILY_ASKS", "GLOBAL_DAILY_ASKS"):
        monkeypatch.setenv(name, "0")
    config.get_settings.cache_clear()
    with SessionLocal() as session, TestClient(fastapi_app) as client:
        tvmaze_id = uuid4().int % 10**15
        show = add_show(session, tvmaze_id, ShowDetails("Test", 1, LISTED))
        world = World(client, session, show)
        overrides = fastapi_app.dependency_overrides
        overrides[get_embedder] = FakeEmbedder
        overrides[get_fetch_tools] = lambda: FetchTools(
            lambda: world.source, FakeEmbedder, lambda: world.summariser
        )
        overrides[get_answer_models] = lambda: _test_resolver(
            {"deepseek-flash": world.model}
        )
        try:
            yield world
        finally:
            overrides.clear()
            config.get_settings.cache_clear()
            session.rollback()
            session.execute(delete(Show).where(Show.id == show.id))
            session.commit()


def test_asking_fetches_this_episode_then_only_earlier_ones(world: World) -> None:
    first = world.ask(2, 1, 600)

    assert first.status_code == 200
    assert first.json()["earlier_waiting"] == 2
    assert "omitted" in world.prompt()
    # The current episode, then earlier ones newest first. Never later ones.
    assert world.source.requested == [(2, 1), (1, 2), (1, 1)]
    assert world.states() == {
        (1, 1): "ready",
        (1, 2): "ready",
        (2, 1): "ready",
        (2, 2): "wanted",
        (3, 1): "wanted",
    }

    second = world.ask(2, 1, 600)
    assert second.json()["earlier_waiting"] == 0
    assert "omitted" not in world.prompt()
    assert "S1E1" in world.prompt()
    assert len(world.source.requested) == 3


def test_catching_up_keeps_downloads_back_and_resumes(world: World) -> None:
    world.source.remaining = 5
    world.ask(2, 2, 600)
    # One for this episode, one earlier, then three left.
    assert world.source.requested == [(2, 2), (2, 1)]

    world.source.remaining = 20
    world.ask(2, 2, 600)
    assert world.states()[(1, 1)] == "ready"


def test_no_downloads_left(world: World) -> None:
    world.source.remaining = 0
    response = world.ask(1, 1, 600)

    assert response.status_code == 503
    assert response.json()["reason"] == "download_limit"
    assert world.states()[(1, 1)] == "wanted"
    assert world.model.calls == []


def test_provider_failure_can_be_retried(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> list[int]:
        raise SubtitleSourceError("secret detail")

    monkeypatch.setattr(world.source, "find", fail)
    response = world.ask(1, 1, 600)

    assert response.status_code == 503
    assert response.json()["reason"] == "subtitles_unavailable"
    assert "secret detail" not in response.text
    assert world.states()[(1, 1)] == "wanted"


@pytest.mark.parametrize(
    "srt",
    [
        "not subtitles",
        "1\n00:01:00,000 --> 00:01:02,000\nOnly the first minute\n",
        "1\n01:30:00,000 --> 01:30:02,000\nSeveral episodes joined\n",
    ],
)
def test_unusable_files_count_as_missing(world: World, srt: str) -> None:
    world.source.srt = srt
    response = world.ask(1, 1, 600)
    assert response.status_code == 404
    assert response.json()["reason"] == "no_subtitles"

    # Not looked up again the same day.
    world.ask(1, 1, 600)
    assert world.source.requested == [(1, 1)]


def test_missing_earlier_episode_does_not_block_an_answer(world: World) -> None:
    world.ask(1, 2, 600)
    row = world.session.scalar(
        select(Episode)
        .join(Season)
        .where(Season.show_id == world.show.id)
        .order_by(Season.number, Episode.number)
        .limit(1)
    )
    assert row is not None
    row.subtitles = "missing"
    world.session.commit()

    response = world.ask(2, 1, 600)

    assert response.status_code == 200
    assert response.json()["earlier_missing"] == 1
    assert "omitted" in world.prompt()


def test_at_the_start_the_previous_episode_is_fetched_instead(world: World) -> None:
    response = world.ask(2, 1, 0)

    assert response.status_code == 200
    # The new episode's own subtitles are not needed yet.
    assert world.source.requested == [(1, 2), (1, 1)]
    assert world.states()[(2, 1)] == "wanted"
    assert "] S1E2 " in world.prompt()
    assert "] S2E1 " not in world.prompt()


def test_at_the_start_stored_episodes_are_enough_without_downloads(
    world: World,
) -> None:
    world.ask(1, 1, 600)
    world.source.remaining = 0

    response = world.ask(2, 1, 0)

    assert response.status_code == 200
    assert "] S1E1 " in world.prompt()


def test_at_the_start_with_nothing_stored_and_no_downloads(world: World) -> None:
    world.source.remaining = 0
    response = world.ask(2, 1, 0)

    assert response.status_code == 503
    assert response.json()["reason"] == "download_limit"


def test_at_the_start_a_previous_episode_without_a_file_is_skipped(
    world: World,
) -> None:
    world.source.srt = "not subtitles"
    response = world.ask(1, 2, 0)

    assert response.status_code == 200
    assert response.json()["insufficient_context"] is True
    assert response.json()["earlier_missing"] == 1


def test_at_the_start_of_the_first_episode_nothing_is_fetched(world: World) -> None:
    response = world.ask(1, 1, 0)

    assert response.status_code == 200
    assert response.json()["insufficient_context"] is True
    assert world.source.requested == []


def test_timing_margin_until_confirmed(world: World) -> None:
    # "lighthouse keeper" ends at 545: inside the last 30 seconds at 560.
    early = world.ask(1, 1, 560).json()
    assert "lighthouse" not in world.prompt()
    assert early["timing"]["text"] == "Someone is at the door."
    assert not early["timing"]["confirmed"]
    assert early["cutoff"]["timestamp_sec"] == 560

    world.ask(1, 1, 575)
    assert "lighthouse" in world.prompt()

    confirm = world.client.post(
        "/timing", json={"chunk_id": early["timing"]["chunk_id"]}
    )
    assert confirm.status_code == 204
    assert world.ask(1, 1, 545).json()["timing"]["confirmed"]
    assert "lighthouse" in world.prompt()
    world.ask(1, 1, 544)
    assert "lighthouse" not in world.prompt()


def test_moving_a_line_moves_the_cutoff_once(world: World) -> None:
    timing = world.ask(1, 1, 600).json()["timing"]
    assert timing["start_sec"] == 540

    # The viewer's video runs 100 seconds behind the file.
    for _ in range(2):
        moved = world.client.post(
            "/timing", json={"chunk_id": timing["chunk_id"], "heard_sec": 640}
        )
        assert moved.status_code == 204

    world.ask(1, 1, 644)
    assert "lighthouse" not in world.prompt()
    assert world.ask(1, 1, 645).json()["timing"]["start_sec"] == 640
    assert "lighthouse" in world.prompt()
    assert "The end of the episode" not in world.prompt()
    # The file's own times are kept.
    first_cue = world.session.scalar(
        select(Cue.start_sec)
        .join(Episode)
        .join(Season)
        .where(Season.show_id == world.show.id)
        .order_by(Cue.start_sec)
        .limit(1)
    )
    assert first_cue == 60


def test_moving_lines_before_zero_never_reveals_them_early(world: World) -> None:
    timing = world.ask(1, 1, 600).json()["timing"]
    for heard in (10, 540):
        world.client.post(
            "/timing", json={"chunk_id": timing["chunk_id"], "heard_sec": heard}
        )

    first = world.session.scalars(
        select(Chunk).where(Chunk.show_id == world.show.id).order_by(Chunk.start_sec)
    ).first()
    assert first is not None
    assert first.end_sec >= 64


def test_timing_only_applies_to_fetched_shows(world: World) -> None:
    timing = world.ask(1, 1, 600).json()["timing"]
    world.show.imdb_id = None
    world.session.commit()

    response = world.client.post("/timing", json={"chunk_id": timing["chunk_id"]})

    assert response.status_code == 404


def test_picking_a_show_twice_adds_only_new_episodes(world: World) -> None:
    world.ask(1, 1, 600)

    class Catalogue:
        def show(self, _: int) -> ShowDetails:
            return ShowDetails("Test", 1, (*LISTED, ListedEpisode(3, 2, 20)))

    fastapi_app.dependency_overrides[get_catalogue] = Catalogue
    tvmaze_id = int(world.show.slug.removeprefix("tvmaze-"))
    response = world.client.post("/shows", json={"tvmaze_id": tvmaze_id})

    assert response.status_code == 200
    seasons = response.json()["seasons"]
    assert seasons[0]["episodes"][0] == {"number": 1, "ready": True}
    assert seasons[2]["episodes"] == [
        {"number": 1, "ready": False},
        {"number": 2, "ready": False},
    ]


def test_adding_and_timing_reject_other_sites(world: World) -> None:
    headers = {"Origin": "https://evil.example"}
    for path, body in (("/shows", {"tvmaze_id": 1}), ("/timing", {"chunk_id": 1})):
        assert world.client.post(path, json=body, headers=headers).status_code == 403
