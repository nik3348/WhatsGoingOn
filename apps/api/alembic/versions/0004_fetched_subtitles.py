"""subtitles fetched by the app

Revision ID: 0004_fetched_subtitles
Revises: 0003_auth_usage
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_fetched_subtitles"
down_revision: str | None = "0003_auth_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shows", sa.Column("imdb_id", sa.Integer(), nullable=True))
    op.add_column(
        "episodes",
        sa.Column(
            "subtitles", sa.String(length=16), server_default="ready", nullable=False
        ),
    )
    op.add_column(
        "episodes",
        sa.Column("subtitles_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("episodes", sa.Column("runtime_min", sa.Integer(), nullable=True))
    op.add_column(
        "episodes",
        sa.Column(
            "timing_confirmed",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_episodes_subtitles",
        "episodes",
        "subtitles IN ('ready', 'wanted', 'missing')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_episodes_subtitles", "episodes", type_="check")
    op.drop_column("episodes", "timing_confirmed")
    op.drop_column("episodes", "runtime_min")
    op.drop_column("episodes", "subtitles_checked_at")
    op.drop_column("episodes", "subtitles")
    op.drop_column("shows", "imdb_id")
