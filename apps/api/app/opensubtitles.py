"""Subtitle files from OpenSubtitles.com, on the owner's own account.

Their terms allow keeping a file for the person who asked for it, but not
serving that copy to other users. See
docs/superpowers/specs/2026-12-28-fetch-subtitles-design.md.
"""

from __future__ import annotations

import os
from types import TracebackType
from typing import Any, Final, Protocol, Self

import httpx

API_HOSTS: Final = ("api.opensubtitles.com", "vip-api.opensubtitles.com")
API_KEY_ENV = "OPENSUBTITLES_API_KEY"
USERNAME_ENV = "OPENSUBTITLES_USERNAME"
PASSWORD_ENV = "OPENSUBTITLES_PASSWORD"
# The API refuses requests without a "name vX.Y" agent.
USER_AGENT: Final = "subtitle-client v1.0"


class SubtitleSourceError(RuntimeError):
    """The provider is not configured, unreachable, or refused the request."""


class DownloadLimitError(SubtitleSourceError):
    """The account has no downloads left today."""


class SubtitleSource(Protocol):
    # Downloads left today; None until the first download.
    remaining: int | None

    def find(self, imdb_id: int, season: int, episode: int) -> list[int]:
        """File ids for one episode, best first."""
        ...

    def download(self, file_id: int) -> str:
        """The SRT text. Each call uses one of the day's downloads."""
        ...

    def close(self) -> None: ...


class OpenSubtitlesClient:
    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        values = [
            os.environ.get(name, "").strip()
            for name in (API_KEY_ENV, USERNAME_ENV, PASSWORD_ENV)
        ]
        if not all(values):
            raise SubtitleSourceError("OpenSubtitles account is not configured")
        self._api_key, self._username, self._password = values
        self.remaining: int | None = None
        self._base_url = f"https://{API_HOSTS[0]}/api/v1"
        self._token: str | None = None
        self._client = httpx.Client(
            timeout=30.0,
            transport=transport,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )

    def find(self, imdb_id: int, season: int, episode: int) -> list[int]:
        # Sorted, as their docs ask, to avoid a redirect.
        body = self._call(
            "GET",
            "/subtitles",
            params={
                "ai_translated": "exclude",
                "episode_number": episode,
                "foreign_parts_only": "exclude",
                "languages": "en",
                "parent_imdb_id": imdb_id,
                "season_number": season,
            },
        )
        try:
            usable = [
                item["attributes"]
                for item in body["data"]
                if _is_usable(item["attributes"], season, episode)
            ]
            # Hard-of-hearing files name the speakers, which plain ones do not.
            usable.sort(key=lambda a: (not a["hearing_impaired"], -a["download_count"]))
            return [attributes["files"][0]["file_id"] for attributes in usable]
        except (KeyError, TypeError) as exc:
            raise SubtitleSourceError("OpenSubtitles response was malformed") from exc

    def download(self, file_id: int) -> str:
        if self._token is None:
            self._log_in()
        body = self._call("POST", "/download", json={"file_id": file_id})
        try:
            self.remaining = int(body["remaining"])
            link = str(body["link"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SubtitleSourceError("OpenSubtitles response was malformed") from exc
        try:
            # A plain request: the file host must not get the key or token.
            response = self._client.get(link)
            response.raise_for_status()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise SubtitleSourceError("subtitle file could not be downloaded") from exc
        return response.content.decode("utf-8-sig", errors="replace")

    def _log_in(self) -> None:
        body = self._call(
            "POST",
            "/login",
            json={"username": self._username, "password": self._password},
        )
        token = body.get("token")
        if not isinstance(token, str) or not token:
            raise SubtitleSourceError("OpenSubtitles login returned no token")
        self._token = token
        if body.get("base_url") in API_HOSTS:
            self._base_url = f"https://{body['base_url']}/api/v1"

    def _call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = {"Api-Key": self._api_key, "Accept": "application/json"}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = self._client.request(
                method, f"{self._base_url}{path}", headers=headers, **kwargs
            )
            if path == "/download" and response.status_code == 406:
                raise DownloadLimitError("no subtitle downloads left today")
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SubtitleSourceError(f"OpenSubtitles {path} failed: {exc}") from exc
        if not isinstance(body, dict):
            raise SubtitleSourceError("OpenSubtitles response was malformed")
        return body

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


def _is_usable(attributes: dict[str, Any], season: int, episode: int) -> bool:
    feature = attributes["feature_details"]
    return (
        feature["season_number"] == season
        and feature["episode_number"] == episode
        and len(attributes["files"]) == 1
        and not attributes["ai_translated"]
        and not attributes["machine_translated"]
        and not attributes["foreign_parts_only"]
    )


FAKE_SRT = """1
00:01:00,000 --> 00:01:04,000
Someone is at the door.

2
00:09:00,000 --> 00:09:05,000
It was the lighthouse keeper.

3
00:18:00,000 --> 00:18:05,000
The end of the episode.
"""


class FakeSubtitleSource:
    """The same three lines for every episode; for tests and the dev mode."""

    def __init__(self, srt: str = FAKE_SRT, remaining: int = 20) -> None:
        self.srt = srt
        self.remaining: int | None = remaining
        self.requested: list[tuple[int, int]] = []

    def find(self, imdb_id: int, season: int, episode: int) -> list[int]:
        self.requested.append((season, episode))
        return [season * 1000 + episode]

    def download(self, file_id: int) -> str:
        if not self.remaining:
            raise DownloadLimitError("no subtitle downloads left today")
        self.remaining -= 1
        return self.srt

    def close(self) -> None:
        pass
