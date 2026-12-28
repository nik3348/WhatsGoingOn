"""Show search and episode lists from TVmaze (no key, CC BY-SA).

Only titles, years, numbers and running times are read. Episode titles,
summaries and pictures can spoil, so they never leave this module.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from app.config import get_settings

TVMAZE_API_URL = "https://api.tvmaze.com"


@dataclass(frozen=True, slots=True)
class FoundShow:
    tvmaze_id: int
    title: str
    year: str | None


@dataclass(frozen=True, slots=True)
class ListedEpisode:
    season: int
    number: int
    runtime_min: int | None


@dataclass(frozen=True, slots=True)
class ShowDetails:
    title: str
    imdb_id: int
    episodes: tuple[ListedEpisode, ...]


class ShowCatalogue(Protocol):
    def search(self, query: str) -> list[FoundShow]: ...

    def show(self, tvmaze_id: int) -> ShowDetails | None: ...


class TvMazeClient:
    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            base_url=TVMAZE_API_URL, timeout=15.0, transport=transport
        )

    def search(self, query: str) -> list[FoundShow]:
        """Matching shows, without those that have no IMDb id to look up."""
        results = self._get("/search/shows", {"q": query})
        try:
            shows = [item["show"] for item in results or []]
            return [
                FoundShow(
                    tvmaze_id=show["id"],
                    title=show["name"],
                    year=(show["premiered"] or "")[:4] or None,
                )
                for show in shows
                if _imdb_id(show) is not None
            ]
        except (KeyError, TypeError) as exc:
            raise RuntimeError("TVmaze response was malformed") from exc

    def show(self, tvmaze_id: int) -> ShowDetails | None:
        """The show and its aired, numbered episodes; None if unusable."""
        show = self._get(f"/shows/{tvmaze_id}", {"embed": "episodes"})
        if show is None:
            return None
        now = datetime.now(UTC)
        try:
            imdb_id = _imdb_id(show)
            episodes = tuple(
                ListedEpisode(item["season"], item["number"], item["runtime"])
                for item in show["_embedded"]["episodes"]
                if item["number"] is not None
                and item["airstamp"]
                and datetime.fromisoformat(item["airstamp"]) <= now
            )
            if imdb_id is None or not episodes:
                return None
            return ShowDetails(show["name"], imdb_id, episodes)
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("TVmaze response was malformed") from exc

    def _get(self, path: str, params: dict[str, str]) -> Any:
        try:
            response = self._client.get(path, params=params)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError(f"TVmaze request failed: {exc}") from exc

    def close(self) -> None:
        self._client.close()


def _imdb_id(show: dict[str, Any]) -> int | None:
    digits = (show["externals"]["imdb"] or "").removeprefix("tt")
    return int(digits) if digits.isdigit() else None


class FakeCatalogue:
    """One made-up show for tests and ``FAKE_PROVIDERS=1``."""

    def search(self, query: str) -> list[FoundShow]:
        found = FoundShow(tvmaze_id=0, title="Fetched Demo Show", year="2020")
        return [found] if query.lower() in found.title.lower() else []

    def show(self, tvmaze_id: int) -> ShowDetails | None:
        if tvmaze_id != 0:
            return None
        return ShowDetails(
            title="Fetched Demo Show",
            imdb_id=1,
            episodes=tuple(ListedEpisode(1, number, 20) for number in (1, 2, 3)),
        )


def get_catalogue() -> Iterator[ShowCatalogue]:
    """Per-request TVmaze client; overridden with a fake in tests."""
    if get_settings().fake_providers:
        yield FakeCatalogue()
        return
    client = TvMazeClient()
    try:
        yield client
    finally:
        client.close()
