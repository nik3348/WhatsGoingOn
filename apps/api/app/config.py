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

# Default answer model: DeepSeek Flash, chosen for per-ask cost. Anthropic
# Haiku stays selectable when ANTHROPIC_API_KEY is set (see the provider
# registry in app/answering.py); ANSWER_MODEL env overrides this default.
ANSWER_MODEL = "deepseek-flash"
DEFAULT_MAX_CONTEXT_DISTANCE = 0.55


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_distance(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        return default
    # Cosine distance is in [0, 2]; reject NaN and out-of-range values.
    return value if 0.0 <= value <= 2.0 else default


@dataclass(frozen=True)
class Settings:
    database_url: str
    web_origin: str
    # Dev-only: swap Voyage/Anthropic for deterministic fakes so the web UI
    # can be exercised without provider keys. Never enable in production.
    fake_providers: bool = False
    # Default answer model when a request does not pick one (registry id in
    # app/answering.py); ANSWER_MODEL env overrides, blank falls back.
    answer_model: str = ANSWER_MODEL
    # Relevance threshold for grounding an answer (cosine distance; relevance
    # only, never the spoiler cutoff). Lower is stricter.
    max_context_distance: float = DEFAULT_MAX_CONTEXT_DISTANCE
    # Daily ask allowances (0 disables that tier). GLOBAL_DAILY_ASKS=0 removes
    # the hard spend ceiling — local dev only, unsafe when public.
    guest_daily_asks: int = 5
    user_daily_asks: int = 50
    global_daily_asks: int = 2000
    # Google sign-in (optional: unset = guest-only mode).
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"
    session_ttl_days: int = 30
    # Direct peers allowed to assert CF-Connecting-IP / X-Forwarded-For.
    trusted_proxy_ips: tuple[str, ...] = ("127.0.0.1",)

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id.strip() and self.google_client_secret.strip())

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
            answer_model=os.getenv("ANSWER_MODEL", "").strip() or ANSWER_MODEL,
            max_context_distance=_env_distance(
                "MAX_CONTEXT_DISTANCE", DEFAULT_MAX_CONTEXT_DISTANCE
            ),
            guest_daily_asks=_env_int("GUEST_DAILY_ASKS", 5),
            user_daily_asks=_env_int("USER_DAILY_ASKS", 50),
            global_daily_asks=_env_int("GLOBAL_DAILY_ASKS", 2000),
            google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
            google_redirect_uri=os.getenv(
                "GOOGLE_REDIRECT_URI",
                "http://localhost:8000/auth/google/callback",
            ).strip(),
            session_ttl_days=_env_int("SESSION_TTL_DAYS", 30),
            trusted_proxy_ips=tuple(
                p.strip()
                for p in os.getenv("TRUSTED_PROXY_IPS", "127.0.0.1").split(",")
                if p.strip()
            ),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
