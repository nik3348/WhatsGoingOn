"""Runtime settings, sourced from environment variables.

The database URL is derived from the same POSTGRES_* variables that
configure the docker compose `db` service, so there is a single source
of truth in .env / .env.example.
"""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str

    @classmethod
    def from_env(cls) -> "Settings":
        user = os.getenv("POSTGRES_USER", "whatsgoingon")
        password = os.getenv("POSTGRES_PASSWORD", "whatsgoingon")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5432")
        db = os.getenv("POSTGRES_DB", "whatsgoingon")
        return cls(
            database_url=f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
