"""SQLAlchemy models for shows, subtitle cues, and retrieval chunks.

Spoiler invariant (AGENTS.md): every chunk carries denormalised
`show_id`, `season`, `episode`, `start_sec`, and `end_sec` so the cutoff
filter runs on the chunks table alone, before any vector ranking.
"""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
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
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    season_id: Mapped[int] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(300))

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
