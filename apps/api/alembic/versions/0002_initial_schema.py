"""initial schema: shows, seasons, episodes, cues, chunks

Chunks denormalise show/season/episode numbers so the spoiler cutoff
filter is a single-table predicate (see AGENTS.md → "Spoiler
invariant"). `chunks.embedding` is vector(1024), matching
app.config.EMBEDDING_DIMENSIONS.

Revision ID: 0002_initial_schema
Revises: 0001_pgvector
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0002_initial_schema"
down_revision: str | None = "0001_pgvector"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "shows",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_table(
        "seasons",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "show_id",
            sa.BigInteger(),
            sa.ForeignKey("shows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.UniqueConstraint("show_id", "number", name="uq_seasons_show_id_number"),
        sa.CheckConstraint("number >= 0", name="ck_seasons_number_non_negative"),
    )
    op.create_index("ix_seasons_show_id", "seasons", ["show_id"])

    op.create_table(
        "episodes",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "season_id",
            sa.BigInteger(),
            sa.ForeignKey("seasons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(300), nullable=True),
        sa.UniqueConstraint("season_id", "number", name="uq_episodes_season_id_number"),
        sa.CheckConstraint("number >= 0", name="ck_episodes_number_non_negative"),
    )
    op.create_index("ix_episodes_season_id", "episodes", ["season_id"])

    op.create_table(
        "cues",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "episode_id",
            sa.BigInteger(),
            sa.ForeignKey("episodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.UniqueConstraint("episode_id", "idx", name="uq_cues_episode_id_idx"),
        sa.CheckConstraint("end_sec >= start_sec", name="ck_cues_span_non_negative"),
        sa.CheckConstraint("start_sec >= 0", name="ck_cues_start_non_negative"),
    )
    op.create_index("ix_cues_episode_id", "cues", ["episode_id"])

    op.create_table(
        "chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "episode_id",
            sa.BigInteger(),
            sa.ForeignKey("episodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "show_id",
            sa.BigInteger(),
            sa.ForeignKey("shows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("episode", sa.Integer(), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.Column("embedding_model", sa.String(120), nullable=False),
        sa.CheckConstraint("end_sec >= start_sec", name="ck_chunks_span_non_negative"),
        sa.CheckConstraint("start_sec >= 0", name="ck_chunks_start_non_negative"),
    )
    op.create_index("ix_chunks_episode_id", "chunks", ["episode_id"])
    op.create_index(
        "ix_chunks_cutoff", "chunks", ["show_id", "season", "episode", "end_sec"]
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_cutoff", table_name="chunks")
    op.drop_index("ix_chunks_episode_id", table_name="chunks")
    op.drop_table("chunks")

    op.drop_index("ix_cues_episode_id", table_name="cues")
    op.drop_table("cues")

    op.drop_index("ix_episodes_season_id", table_name="episodes")
    op.drop_table("episodes")

    op.drop_index("ix_seasons_show_id", table_name="seasons")
    op.drop_table("seasons")

    op.drop_table("shows")
