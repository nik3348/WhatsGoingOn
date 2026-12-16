"""Model/metadata invariants; no database needed."""

from typing import cast

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Table, UniqueConstraint

from app.config import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL
from app.models import Base, Chunk


def test_expected_tables_are_registered() -> None:
    assert set(Base.metadata.tables) == {
        "shows",
        "seasons",
        "episodes",
        "cues",
        "chunks",
        "users",
        "sessions",
        "oauth_states",
        "ask_usage",
    }


def test_chunk_embedding_dimension_matches_config() -> None:
    column = Chunk.__table__.c.embedding

    assert isinstance(column.type, Vector)
    assert column.type.dim == EMBEDDING_DIMENSIONS == 1024


def test_chunks_carry_cutoff_columns() -> None:
    column_names = set(Chunk.__table__.c.keys())

    assert {"show_id", "season", "episode", "start_sec", "end_sec"} <= column_names


def test_cutoff_index_covers_show_season_episode_end_sec() -> None:
    table = cast(Table, Chunk.__table__)
    index = next(idx for idx in table.indexes if idx.name == "ix_chunks_cutoff")

    assert [column.name for column in index.columns] == [
        "show_id",
        "season",
        "episode",
        "end_sec",
    ]


def test_chunk_rows_record_their_embedding_model() -> None:
    assert Chunk.__table__.c.embedding_model.nullable is False
    assert EMBEDDING_MODEL == "voyage-4-lite"


def test_auth_tables_are_registered() -> None:
    assert {"users", "sessions", "oauth_states", "ask_usage"} <= set(
        Base.metadata.tables
    )


def test_user_google_sub_is_unique_identity_key() -> None:
    table = cast(Table, Base.metadata.tables["users"])
    uniques = [
        constraint
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ]
    assert any(
        constraint.name == "uq_users_google_sub"
        and [column.name for column in constraint.columns] == ["google_sub"]
        for constraint in uniques
    )


def test_ask_usage_key_is_kind_key_day() -> None:
    table = cast(Table, Base.metadata.tables["ask_usage"])
    assert [column.name for column in table.primary_key.columns] == [
        "identity_kind",
        "identity_key",
        "day",
    ]
    checks = [
        str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    ]
    assert any("count >= 0" in check for check in checks)
