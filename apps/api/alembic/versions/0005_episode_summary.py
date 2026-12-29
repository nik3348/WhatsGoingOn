"""short summaries of earlier episodes

Revision ID: 0005_episode_summary
Revises: 0004_fetched_subtitles
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_episode_summary"
down_revision: str | None = "0004_fetched_subtitles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("episodes", sa.Column("summary", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("episodes", "summary")
