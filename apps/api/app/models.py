"""SQLAlchemy models for shows, subtitle cues, and retrieval chunks.

Spoiler invariant (AGENTS.md): every chunk carries denormalised
`show_id`, `season`, `episode`, `start_sec`, and `end_sec` so the cutoff
filter runs on the chunks table alone, before any vector ranking.
"""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.config import EMBEDDING_DIMENSIONS


class Base(DeclarativeBase):
    """Declarative base; Alembic's `target_metadata` is `Base.metadata`."""


class Show(Base):
    __tablename__ = "shows"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    # Set for shows whose subtitles the app fetches itself.
    imdb_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    seasons: Mapped[list["Season"]] = relationship(
        back_populates="show", cascade="all, delete-orphan"
    )


class Season(Base):
    __tablename__ = "seasons"
    __table_args__ = (
        UniqueConstraint("show_id", "number", name="uq_seasons_show_id_number"),
        CheckConstraint("number >= 0", name="ck_seasons_number_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    show_id: Mapped[int] = mapped_column(
        ForeignKey("shows.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)

    show: Mapped[Show] = relationship(back_populates="seasons")
    episodes: Mapped[list["Episode"]] = relationship(
        back_populates="season", cascade="all, delete-orphan"
    )


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (
        UniqueConstraint("season_id", "number", name="uq_episodes_season_id_number"),
        CheckConstraint("number >= 0", name="ck_episodes_number_non_negative"),
        CheckConstraint(
            "subtitles IN ('ready', 'wanted', 'missing')",
            name="ck_episodes_subtitles",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    season_id: Mapped[int] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(300))
    # "wanted" until fetched; "missing" when no usable file was found.
    subtitles: Mapped[str] = mapped_column(String(16), server_default="ready")
    subtitles_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    runtime_min: Mapped[int | None] = mapped_column(Integer)
    # False while a fetched file may not match the viewer's video.
    timing_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=true())
    # Written from this episode alone, only for shows too long to send whole.
    summary: Mapped[str | None] = mapped_column(Text)

    season: Mapped[Season] = relationship(back_populates="episodes")
    cues: Mapped[list["Cue"]] = relationship(
        back_populates="episode", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="episode_row", cascade="all, delete-orphan"
    )


class Cue(Base):
    """One subtitle cue, timings preserved exactly as parsed."""

    __tablename__ = "cues"
    __table_args__ = (
        UniqueConstraint("episode_id", "idx", name="uq_cues_episode_id_idx"),
        CheckConstraint("end_sec >= start_sec", name="ck_cues_span_non_negative"),
        CheckConstraint("start_sec >= 0", name="ck_cues_start_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), index=True
    )
    idx: Mapped[int] = mapped_column(Integer)
    start_sec: Mapped[float] = mapped_column(Float)
    end_sec: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)

    episode: Mapped[Episode] = relationship(back_populates="cues")


class Chunk(Base):
    """Retrieval unit. Never spans an episode boundary.

    `show_id`/`season`/`episode` are denormalised from the episode's
    season so the cutoff filter is a single-table predicate.
    """

    __tablename__ = "chunks"
    __table_args__ = (
        Index("ix_chunks_cutoff", "show_id", "season", "episode", "end_sec"),
        CheckConstraint("end_sec >= start_sec", name="ck_chunks_span_non_negative"),
        CheckConstraint("start_sec >= 0", name="ck_chunks_start_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), index=True
    )
    show_id: Mapped[int] = mapped_column(ForeignKey("shows.id", ondelete="CASCADE"))
    season: Mapped[int] = mapped_column(Integer)
    episode: Mapped[int] = mapped_column(Integer)
    start_sec: Mapped[float] = mapped_column(Float)
    end_sec: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str] = mapped_column(String(120))

    episode_row: Mapped[Episode] = relationship(back_populates="chunks")


class User(Base):
    """A viewer who signed in with Google (identity key: `google_sub`)."""

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("google_sub", name="uq_users_google_sub"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    google_sub: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    display_name: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    sessions: Mapped[list["AuthSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class AuthSession(Base):
    """Server-side login session; only the token hash is stored."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions")


class OAuthState(Base):
    """Single-use Google OAuth `state` values (hashes), pre-login."""

    __tablename__ = "oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AskUsage(Base):
    """Daily ask counters keyed by guest IP, user, or the global bucket."""

    __tablename__ = "ask_usage"
    __table_args__ = (
        CheckConstraint("count >= 0", name="ck_ask_usage_count_non_negative"),
    )

    identity_kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
