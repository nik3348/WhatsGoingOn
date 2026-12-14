"""Runtime settings, sourced from environment variables.

The database URL is derived from the same POSTGRES_* variables that
configure the docker compose `db` service, so there is a single source
of truth in .env / .env.example.
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Root .env is the single source of truth for local overrides; docker
# compose reads the same file. Values already in the process environment
# win (load_dotenv does not override).
load_dotenv(Path(__file__).resolve().parents[3] / ".env")

# Embedding contract. `EMBEDDING_DIMENSIONS` is baked into the
# `chunks.embedding` column, so changing the model or dimensions means a
# migration plus a full re-embed of every chunk; retrieval must reject
# query embeddings produced by any other model.
EMBEDDING_MODEL = "voyage-4-lite"
EMBEDDING_DIMENSIONS = 1024

# Answer model: Haiku-class, chosen for instruction-following and cost.
# Confirmed against the Claude API model list on 2026-12-14.
ANSWER_MODEL = "claude-haiku-5-5"


@dataclass(frozen=True)
class Settings:
    database_url: str
    web_origin: str
    # Dev-only: swap Voyage/Anthropic for deterministic fakes so the web UI
    # can be exercised without provider keys. Never enable in production.
    fake_providers: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        user = os.getenv("POSTGRES_USER", "whatsgoingon")
        password = os.getenv("POSTGRES_PASSWORD", "whatsgoingon")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5432")
        db = os.getenv("POSTGRES_DB", "whatsgoingon")
        return cls(
            database_url=f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}",
            web_origin=os.getenv("WEB_ORIGIN", "http://localhost:3000"),
            fake_providers=os.getenv("FAKE_PROVIDERS", "") == "1",
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
