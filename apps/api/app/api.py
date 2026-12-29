"""HTTP routes: grounded answers plus read endpoints for the picker."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    HTTPException,
    Query,
    Request,
)
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.answering import (
    ANSWER_PROVIDERS,
    FAKE_ANSWER_TEXT,
    AnswerModel,
    AnswerProvider,
    EpisodeNotFoundError,
    FakeAnswerModel,
    ShowNotFoundError,
    advertised_answer_providers,
    answer_question,
)
from app.auth import COOKIE_NAME, require_trusted_origin, resolve_identity
from app.config import get_settings
from app.db import get_db
from app.embeddings import Embedder, FakeEmbedder, VoyageEmbedder
from app.library import (
    FetchTools,
    NoSubtitlesError,
    add_show,
    catch_up,
    count_unread,
    ensure_episode,
    ensure_previous_episode,
    get_fetch_tools,
    set_timing,
)
from app.models import Season, Show
from app.opensubtitles import DownloadLimitError, SubtitleSourceError
from app.summaries import summarise_earlier
from app.tvmaze import ShowCatalogue, get_catalogue
from app.usage import check_and_record, resolve_client_ip, seconds_until_midnight

router = APIRouter()
logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    show_slug: str = Field(min_length=1, max_length=120)
    season: int = Field(ge=0)
    episode: int = Field(ge=0)
    timestamp_sec: float = Field(ge=0, allow_inf_nan=False)
    question: str = Field(min_length=1, max_length=500)
    model: str | None = Field(default=None, max_length=64)


class CitationResponse(BaseModel):
    season: int
    episode: int
    start_sec: float
    end_sec: float
    text: str
    episode_seen_sec: float


class CutoffResponse(BaseModel):
    show_slug: str
    season: int
    episode: int
    timestamp_sec: float


class TimingResponse(BaseModel):
    """The last line counted, for the viewer to check against their video."""

    chunk_id: int
    start_sec: float
    text: str
    confirmed: bool


class AskResponse(BaseModel):
    answer: str
    insufficient_context: bool
    citations: list[CitationResponse]
    cutoff: CutoffResponse
    model: str
    timing: TimingResponse | None
    # Earlier episodes left out: still to fetch or summarise, and with no
    # subtitles.
    earlier_waiting: int
    earlier_missing: int


class ModelSummary(BaseModel):
    id: str
    label: str
    default: bool


class EpisodeSummary(BaseModel):
    # Numbers only: episode titles can spoil later episodes.
    number: int
    # False when asking will fetch the subtitles first.
    ready: bool


class SeasonSummary(BaseModel):
    number: int
    episodes: list[EpisodeSummary]


class ShowSummary(BaseModel):
    slug: str
    title: str
    seasons: list[SeasonSummary]


class FoundShowSummary(BaseModel):
    tvmaze_id: int
    title: str
    year: str | None


class AddShowRequest(BaseModel):
    tvmaze_id: int = Field(ge=0)


class TimingRequest(BaseModel):
    chunk_id: int
    # When the line was heard, if not at the time shown.
    heard_sec: float | None = Field(default=None, ge=0, allow_inf_nan=False)


LIMIT_DETAILS = {
    "guest_limit": "today's free questions are used up",
    "user_limit": "daily limit reached",
    "global_limit": "today's questions are used up",
    "account_disabled": "this account is disabled",
}


FETCH_ERRORS = {
    "no_subtitles": (404, "no subtitles found for this episode"),
    "download_limit": (503, "today's subtitle downloads are used up"),
    "subtitles_unavailable": (503, "subtitle provider unavailable"),
}


def _fetch_error(reason: str) -> JSONResponse:
    status, detail = FETCH_ERRORS[reason]
    return JSONResponse(
        status_code=status, content={"detail": detail, "reason": reason}
    )


def _limit_response(reason: str, retry_after_seconds: int) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": LIMIT_DETAILS[reason], "reason": reason},
        headers={"Retry-After": str(retry_after_seconds)},
    )


class _UnconfiguredEmbedder:
    """Embedder placeholder used when no Voyage key is set.

    Dependencies resolve before the handler runs, so failing here would
    return 503 even for an unknown show (which must be 404). Raising on
    first use lets show/episode validation in ``answer_question`` run
    first; ``ask`` maps the ``RuntimeError`` to 503.
    """

    model = "unconfigured"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding provider is not configured")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embedding provider is not configured")


class _UnconfiguredAnswerModel:
    """Answer-model placeholder used when no Anthropic key is set."""

    def complete(self, *, system: str, user: str) -> str:
        raise RuntimeError("answer provider is not configured")


def get_embedder() -> Iterator[Embedder]:
    """Per-request Voyage client; overridden with a fake in tests."""
    if get_settings().fake_providers:
        yield FakeEmbedder()
        return
    try:
        # Interactive asks fail fast on provider rate limits rather than
        # holding a request/connection through long backoff sleeps.
        embedder = VoyageEmbedder(max_rate_limit_retries=0)
    except RuntimeError:
        yield _UnconfiguredEmbedder()
        return
    try:
        yield embedder
    finally:
        embedder.close()


class _AnswerModelResolver:
    """Builds the selected answer client lazily, per request.

    Resolution never raises for a missing key: a known-but-keyless model
    resolves to the unconfigured placeholder, which fails on first use —
    after show/episode validation in ``answer_question`` (see
    ``_UnconfiguredEmbedder``). Unknown ids are rejected by the handler
    (422) before resolution.
    """

    def __init__(
        self,
        *,
        factories: dict[str, Callable[[], AnswerModel]],
        advertised: list[AnswerProvider],
        default_id: str,
        fake: bool = False,
    ) -> None:
        self._factories = factories
        self.advertised = advertised
        self.default_id = default_id
        self._fake = fake
        self.known_ids: frozenset[str] = frozenset(factories)
        self._cache: dict[str, AnswerModel] = {}

    def resolve(self, model_id: str | None) -> tuple[str, AnswerModel]:
        resolved = "fake" if self._fake else (model_id or self.default_id)
        cached = self._cache.get(resolved)
        if cached is not None:
            return resolved, cached
        factory = self._factories.get(resolved)
        model: AnswerModel
        if factory is None:
            # Unknown configured default (e.g. a typo'd ANSWER_MODEL): same
            # deferred placeholder as a missing key, never a KeyError here.
            model = _UnconfiguredAnswerModel()
        else:
            try:
                model = factory()
            except RuntimeError:
                model = _UnconfiguredAnswerModel()
        self._cache[resolved] = model
        return resolved, model

    def close(self) -> None:
        for model in self._cache.values():
            close = getattr(model, "close", None)
            if callable(close):
                close()


def get_answer_models() -> Iterator[_AnswerModelResolver]:
    """Per-request answer-model resolver; overridden with fakes in tests."""
    settings = get_settings()
    if settings.fake_providers:
        resolver = _AnswerModelResolver(
            factories={"fake": lambda: FakeAnswerModel(answer=FAKE_ANSWER_TEXT)},
            advertised=advertised_answer_providers(fake=True),
            default_id="fake",
            fake=True,
        )
    else:
        resolver = _AnswerModelResolver(
            factories={p.id: p.factory for p in ANSWER_PROVIDERS},
            advertised=advertised_answer_providers(fake=False),
            default_id=settings.answer_model,
        )
    try:
        yield resolver
    finally:
        resolver.close()


@router.get("/models", response_model=list[ModelSummary])
def list_models(
    models: Annotated[_AnswerModelResolver, Depends(get_answer_models)],
) -> list[ModelSummary]:
    """Answer models the UI may offer (keyed providers only)."""
    return [
        ModelSummary(
            id=provider.id,
            label=provider.label,
            default=provider.id == models.default_id,
        )
        for provider in models.advertised
    ]


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    http_request: Request,
    background: BackgroundTasks,
    session: Annotated[Session, Depends(get_db)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    models: Annotated[_AnswerModelResolver, Depends(get_answer_models)],
    fetch_tools: Annotated[FetchTools, Depends(get_fetch_tools)],
    session_cookie: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> AskResponse | JSONResponse:
    """Answer a question using only chunks allowed by the server cutoff."""
    # Allowance enforcement runs before show/episode validation: every
    # accepted ask is provider spend, and denied asks must make no provider call.
    require_trusted_origin(http_request)
    settings = get_settings()
    now = datetime.now(UTC)
    client_ip = resolve_client_ip(
        http_request.client.host if http_request.client is not None else None,
        http_request.headers,
        settings.trusted_proxy_ips,
    )
    identity = resolve_identity(session, session_cookie, client_ip, now=now)
    if identity.user is not None and identity.user.disabled_at is not None:
        session.commit()
        return _limit_response("account_disabled", seconds_until_midnight(now))

    decision = check_and_record(
        session,
        identity_kind=identity.kind,
        identity_key=identity.key,
        identity_limit=(
            settings.user_daily_asks
            if identity.kind == "user"
            else settings.guest_daily_asks
        ),
        global_limit=settings.global_daily_asks,
        now=now,
    )
    session.commit()
    if not decision.allowed:
        assert decision.reason is not None
        return _limit_response(decision.reason, decision.retry_after_seconds)

    if request.model is not None and request.model not in models.known_ids:
        raise HTTPException(status_code=422, detail="unknown model")
    model_id, model = models.resolve(request.model)

    place = (request.show_slug, request.season, request.episode)
    try:
        if request.timestamp_sec == 0:
            ensure_previous_episode(session, fetch_tools, *place)
        else:
            ensure_episode(session, fetch_tools, *place)
        waiting, missing = count_unread(session, *place)
        result = answer_question(
            session,
            show_slug=request.show_slug,
            season=request.season,
            episode=request.episode,
            timestamp_sec=request.timestamp_sec,
            question=request.question,
            embedder=embedder,
            model=model,
            max_transcript_chars=settings.max_transcript_chars,
            earlier_unread=waiting + missing > 0,
        )
    except NoSubtitlesError:
        return _fetch_error("no_subtitles")
    except DownloadLimitError:
        return _fetch_error("download_limit")
    except SubtitleSourceError as exc:
        logger.warning("fetching subtitles failed: %s", exc)
        return _fetch_error("subtitles_unavailable")
    except ShowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="show not found") from exc
    except EpisodeNotFoundError as exc:
        raise HTTPException(status_code=404, detail="episode not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="AI provider unavailable") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if waiting + missing:
        background.add_task(catch_up, fetch_tools, *place)
    background.add_task(
        summarise_earlier,
        fetch_tools,
        *place,
        request.timestamp_sec,
        settings.max_transcript_chars,
    )

    return AskResponse(
        answer=result.answer,
        insufficient_context=result.insufficient_context,
        citations=[
            CitationResponse(
                season=citation.season,
                episode=citation.episode,
                start_sec=citation.start_sec,
                end_sec=citation.end_sec,
                text=citation.text,
                episode_seen_sec=citation.episode_seen_sec,
            )
            for citation in result.citations
        ],
        cutoff=CutoffResponse(
            show_slug=result.cutoff.show_slug,
            season=result.cutoff.season,
            episode=result.cutoff.episode,
            timestamp_sec=result.cutoff.timestamp_sec,
        ),
        model=model_id,
        timing=(
            TimingResponse(
                chunk_id=result.timing.chunk_id,
                start_sec=result.timing.start_sec,
                text=result.timing.text,
                confirmed=result.timing.confirmed,
            )
            if result.timing
            else None
        ),
        earlier_waiting=waiting + result.unsummarised,
        earlier_missing=missing,
    )


@router.post("/timing", status_code=204)
def confirm_timing(
    request: TimingRequest,
    http_request: Request,
    session: Annotated[Session, Depends(get_db)],
) -> None:
    """Confirm or correct a fetched episode's subtitle timing."""
    require_trusted_origin(http_request)
    if not set_timing(session, request.chunk_id, request.heard_sec):
        raise HTTPException(status_code=404, detail="line not found")


@router.get("/shows/search", response_model=list[FoundShowSummary])
def search_shows(
    q: Annotated[str, Query(min_length=1, max_length=100)],
    catalogue: Annotated[ShowCatalogue, Depends(get_catalogue)],
) -> list[FoundShowSummary]:
    """Any show by name: title and year only, as the rest can spoil."""
    try:
        found = catalogue.search(q)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="show search unavailable") from exc
    return [
        FoundShowSummary(tvmaze_id=show.tvmaze_id, title=show.title, year=show.year)
        for show in found
    ]


@router.post("/shows", response_model=ShowSummary)
def pick_show(
    request: AddShowRequest,
    http_request: Request,
    session: Annotated[Session, Depends(get_db)],
    catalogue: Annotated[ShowCatalogue, Depends(get_catalogue)],
) -> ShowSummary:
    """Add a found show, or refresh its episode list."""
    require_trusted_origin(http_request)
    try:
        details = catalogue.show(request.tvmaze_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="show search unavailable") from exc
    if details is None:
        raise HTTPException(status_code=404, detail="show has no episodes to add")
    return _show_summary(add_show(session, request.tvmaze_id, details))


@router.get("/shows", response_model=list[ShowSummary])
def list_shows(
    session: Annotated[Session, Depends(get_db)],
) -> list[ShowSummary]:
    """Shows, seasons, and episodes for the picker (no chunk text)."""
    shows = session.scalars(
        select(Show)
        .options(selectinload(Show.seasons).selectinload(Season.episodes))
        .order_by(Show.title, Show.slug)
    ).all()
    return [_show_summary(show) for show in shows]


def _show_summary(show: Show) -> ShowSummary:
    return ShowSummary(
        slug=show.slug,
        title=show.title,
        seasons=[
            SeasonSummary(
                number=season.number,
                episodes=[
                    EpisodeSummary(
                        number=episode.number, ready=episode.subtitles == "ready"
                    )
                    for episode in sorted(season.episodes, key=lambda item: item.number)
                ],
            )
            for season in sorted(show.seasons, key=lambda item: item.number)
        ],
    )
