# apps/api — What Is Going On API

FastAPI + SQLAlchemy (sync, psycopg) + Alembic + PostgreSQL/pgvector.

## Local development

From the repo root, start the database:

    docker compose up -d db

From `apps/api`:

    uv sync
    uv run alembic upgrade head
    uv run uvicorn app.main:app --reload

Then `GET http://localhost:8000/health` returns `{"status": "ok", "db": "ok"}`
once the database answers.

## Checks

    uv run ruff check .
    uv run ruff format --check .
    uv run mypy .
    uv run pytest

## Subtitle ingestion

Put real `.srt`/`.vtt` files in the repo-root `data/raw/` directory
(gitignored). Synthetic fixtures used by tests live in `tests/fixtures/`.

From `apps/api`, ingest one episode:

    uv run python -m app.ingest ../../data/raw/ep01.srt \
        --show-slug demo --show-title "Demo Show" \
        --season 1 --episode 1 --episode-title "Pilot"

Add `--fake-embedder` for an offline run with deterministic 1024-dim
vectors (no Voyage call). Real ingestion reads `VOYAGE_API_KEY` from the
environment (see the root `.env.example`). Re-running for the same
show/season/episode replaces that episode's cues and chunks atomically, so
it is safe to re-ingest.

## HTTP API

- `GET /health` — readiness (503 until the database answers).
- `GET /shows` — shows → seasons → episodes for the picker (numbers only;
  no episode titles, chunk text, or timestamps).
- `POST /ask` — grounded, spoiler-free answer:

    curl -s http://localhost:8000/ask -H 'content-type: application/json' -d '{
      "show_slug": "demo",
      "season": 1,
      "episode": 1,
      "timestamp_sec": 600,
      "question": "Who did it?"
    }'

  The cutoff is computed server-side from `season`/`episode`/
  `timestamp_sec`; only chunks ending at or before it are retrieved. The
  response echoes the cutoff and lists cited chunk ranges
  (`citations`). If nothing allowed is relevant enough, it returns
  `insufficient_context: true` with a fixed "not available yet" answer
  and makes no model call.

`/ask` needs `VOYAGE_API_KEY` (query embedding) and `ANTHROPIC_API_KEY`
(answer model, `claude-haiku-5-5`). Missing keys produce 503, never an
ungrounded answer.

## Migrations

    uv run alembic revision --autogenerate -m "<message>"
    uv run alembic upgrade head
    uv run alembic check           # models vs live schema drift
    uv run alembic downgrade -1
