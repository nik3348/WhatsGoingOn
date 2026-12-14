# Codemap — What Is Going On

Compact module/schema checkpoint. Sessions: read this instead of re-scanning
the repo. Maintained via the `codemap` skill; keep it factual and < ~150 lines.

## Status

Steps 0a–2 done and verified on 2026-12-14: API serves a DB-pinging
`/health`, schema and Alembic migrations are in place, the web home
route calls the API, subtitle ingestion parses `.srt`/`.vtt` into chunks
with embeddings, and spoiler-bounded retrieval returns allowed chunks.
No answer endpoint or UI flow yet.

## Layout

- `apps/api/` — FastAPI (uv, Python 3.13, sync SQLAlchemy + psycopg)
  - `app/main.py` — app factory, CORS (`WEB_ORIGIN`), `GET /health`
  - `app/config.py` — `Settings` from `POSTGRES_*`/`WEB_ORIGIN`;
    `EMBEDDING_MODEL`/`EMBEDDING_DIMENSIONS` constants
  - `app/db.py` — engine, `SessionLocal`, `ping_db()`
  - `app/models.py` — `Base`, Show, Season, Episode, Cue, Chunk
  - `app/subtitles.py` — SRT/VTT parser (`parse_file`, `ParsedCue`)
  - `app/chunking.py` — `chunk_cues`, `ChunkingConfig` (gap 1.5s,
    duration 30s, 500 chars); `end_sec` = last cue end
  - `app/embeddings.py` — `Embedder` Protocol, `FakeEmbedder` (offline),
    `VoyageEmbedder` (httpx, document/query input types)
  - `app/ingestion.py` — `ingest_episode`, per-episode delete-and-insert
  - `app/ingest.py` — `python -m app.ingest` CLI (`--fake-embedder`)
  - `app/retrieval.py` — `retrieve_chunks`, `cutoff_predicate` (show-scoped
    SQL cutoff before ranking and `LIMIT`) and `RetrievedChunk`
  - `alembic/versions/0001_enable_pgvector.py`,
    `0002_initial_schema.py`; `alembic/env.py` uses `Base.metadata`
  - `tests/` — health, models, config, subtitles, chunking, embeddings,
    ingestion, retrieval (DB tests skip when Postgres is unreachable);
    fixtures under `tests/fixtures/`
- `apps/web/` — TanStack Start (React, Vite), package name `web`
  - `src/routes/__root.tsx`, `src/routes/index.tsx` (home + API status)
  - `src/lib/api.ts` (`fetchHealth`, `VITE_API_URL`), `src/lib/api.test.ts`
  - `src/routeTree.gen.ts` — generated on dev/build, committed
  - `vitest.config.ts`, ESLint/Prettier configs
  - Dev server http://localhost:3000
- Root: `docker-compose.yml` (service `db`, pgvector/pgvector:pg17, volume
  `pgdata`), `package.json` + `pnpm-workspace.yaml` (apps/*), `.env.example`,
  `AGENTS.md`, `.opencode/`.

## Schema (PostgreSQL + pgvector)

- `shows(id, slug unique, title, created_at)`
- `seasons(id, show_id→shows, number, unique(show_id, number))`
- `episodes(id, season_id→seasons, number, title,
  unique(season_id, number))`
- `cues(id, episode_id→episodes, idx, start_sec, end_sec, text,
  unique(episode_id, idx))`
- `chunks(id, episode_id→episodes, show_id→shows, season, episode,
  start_sec, end_sec, text, embedding vector(1024) NOT NULL,
  embedding_model text NOT NULL)`
- Index `ix_chunks_cutoff` on `(show_id, season, episode, end_sec)`.
  No ANN index for MVP: exact scan after the cutoff filter.

## Embeddings

- Voyage `voyage-4-lite`, 1024 dims requested explicitly; document vs query
  input types. Constants in `app/config.py`. Tests use `FakeEmbedder` and
  `httpx.MockTransport`; never a paid API call.
- Ingestion replaces one episode's cues/chunks atomically, so re-running a
  file is idempotent; show/season/episode are upserted by slug/number.
- Changing model/dimensions = migration + full re-embed; retrieval must
  reject embeddings from other models (`chunks.embedding_model`).
- Embedder/AnswerModel interfaces come with fake implementations for offline
  tests; no test may call a paid API.

## Retrieval path

`app/retrieval.py` builds one statement: `WHERE` = show id + lexicographic
`(season, episode)` cutoff (`end_sec <= timestamp_sec` for the current
episode) + `embedding_model` guard, then `ORDER BY embedding <=> query`
cosine distance, then `LIMIT` (default 8). No Python-side filtering.
Chunk `end_sec` is the maximum cue end in the chunk, so overlapping cues
cannot understate the cutoff. See `AGENTS.md` → "Spoiler invariant" and the
`spoiler-guard` skill; boundary/canary tests live in
`apps/api/tests/test_retrieval.py`.

## Canonical commands

See `AGENTS.md` → "Canonical commands" (verified 2026-12-14); keep the two
files in sync.

## Open TODOs

- Step 3: `POST /ask` (+ read endpoints for the episode picker), cutoff
  server-side, grounded answers with citations, deterministic
  insufficient-context path.
- Step 4: web UI (show/episode picker, mm:ss timestamp, answer panel with
  cutoff + citations, Playwright smoke test).
- Step 5: synthetic demo show, spoiler evaluation cases, `/clean-pass`,
  codemap checkpoint.
- Add an ANN index only when data volume justifies it; revisit chunk
  constants and the pgvector index choice then.
