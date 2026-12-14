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

## Migrations

    uv run alembic revision --autogenerate -m "<message>"
    uv run alembic upgrade head
    uv run alembic check           # models vs live schema drift
    uv run alembic downgrade -1
