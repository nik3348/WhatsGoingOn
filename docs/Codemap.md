# Codemap — What Is Going On

Compact module/schema checkpoint. Sessions: read this instead of re-scanning
the repo. Maintained via the `codemap` skill; keep it factual and < ~150 lines.

## Status

Steps 0a–5 done and verified on 2026-12-14: API serves `/health`, `/shows`, and spoiler-bounded `/ask`; schema/migrations, ingestion, retrieval, grounded answers with citations, and deterministic insufficient-context responses are in place. The web app has the Q&A UI (picker from `/shows`, mm:ss timestamp, question, answer panel with server-echoed cutoff + citations) and a Playwright smoke test on the real API/DB with dev-only fake providers. Synthetic demo show (`data/demo`) + spoiler eval sweep (`tests/test_demo_eval.py`) in place; `/clean-pass` run, no dead code found.

## Layout

- `apps/api/` — FastAPI (uv, Python 3.13, sync SQLAlchemy + psycopg)
  - `app/main.py` — app factory, CORS (`WEB_ORIGIN`), `GET /health`;
    warns at startup when `FAKE_PROVIDERS=1`
  - `app/config.py` — `Settings` from `POSTGRES_*`/`WEB_ORIGIN`/
    `FAKE_PROVIDERS` (exact `"1"`, dev only)/`ANSWER_MODEL` (default
    `deepseek-flash`); `EMBEDDING_MODEL`/`EMBEDDING_DIMENSIONS` constants
  - `app/db.py` — engine, `SessionLocal`, `ping_db()`
  - `app/models.py` — `Base`, Show, Season, Episode, Cue, Chunk, User,
    AuthSession, OAuthState, AskUsage
  - `app/subtitles.py` — SRT/VTT parser (`parse_file`, `ParsedCue`)
  - `app/chunking.py` — `chunk_cues`, `ChunkingConfig` (gap 1.5s,
    duration 30s, 500 chars); sorted cues, `end_sec` = max cue end
  - `app/embeddings.py` — `Embedder` Protocol, `FakeEmbedder` (offline),
    `VoyageEmbedder` (httpx, document/query input types)
  - `app/ingestion.py` — `ingest_episode`, per-episode delete-and-insert
  - `app/ingest.py` — `python -m app.ingest` CLI (`--fake-embedder`)
  - `app/retrieval.py` — `retrieve_chunks`, `cutoff_predicate` (show-scoped
    SQL cutoff before ranking and `LIMIT`) and `RetrievedChunk`
  - `app/answering.py` — `answer_question`, prompt building,
    `MAX_CONTEXT_DISTANCE` insufficient-context path, `AnswerModel` +
    provider registry (`ANSWER_PROVIDERS`: `deepseek-flash` default via
    `DeepSeekAnswerModel`, `claude-haiku-5-5` via `AnthropicAnswerModel`;
    `advertised_answer_providers` keyed by env key, `fake` under
    `FAKE_PROVIDERS=1`) + `FakeAnswerModel`
  - `app/api.py` — `POST /ask` (optional registry-validated `model`, echoes
    resolved id), `GET /models`, `GET /shows`, request/response schemas,
    provider dependencies (`get_answer_models` resolver; fakes via
    `FAKE_PROVIDERS=1` or test `dependency_overrides`);
    `/ask` enforces daily allowances first
  - `app/auth.py` — Google OAuth client (`GoogleOAuthClient`, httpx),
    DB sessions (`wgo_session` cookie, hashed tokens), OAuth state,
    identity resolution, Origin CSRF check, `/auth/*` routes
  - `app/usage.py` — client-IP resolution (CF/XFF behind trusted proxies
    only), UTC-day helpers, atomic `ask_usage` upsert counters,
    `LimitDecision`
  - `alembic/versions/0001_enable_pgvector.py`,
    `0002_initial_schema.py`, `0003_auth_usage.py`; `alembic/env.py` uses
    `Base.metadata`
  - `live_eval.py` (apps/api root) — opt-in live Voyage + answer-provider
    eval CLI over Harbor Lights (`--model` selects registry id), dry-run
    default; paid calls only with `--run`
  - `tests/` — health, models, config, subtitles, chunking, embeddings,
    usage counters, auth/Google client, ingestion, retrieval,
    answering/endpoints, demo spoiler-eval sweep,
    live-eval case-data validation (DB tests skip when Postgres is
    unreachable); fixtures under `tests/fixtures/`
- `apps/web/` — TanStack Start (React, Vite), package name `web`
  - `src/routes/__root.tsx`; `src/routes/index.tsx` — Q&A home: API
    status, cascading show/season/episode selects (auto-selects first),
    answer-model select (from `GET /models`, server default preselected),
    mm:ss timestamp, question, answer panel (server cutoff + citations +
    answering model)
  - `src/lib/api.ts` (`fetchHealth`/`fetchShows`/`fetchModels`/`askQuestion`,
    `ApiError`, `VITE_API_URL`), `src/lib/api.test.ts`
  - `src/lib/timestamp.ts` (`parseMmSs`/`formatMmSs`, mirroring the
    server's flooring `format_timestamp`), `timestamp.test.ts`
  - `playwright.config.ts` + `e2e/smoke.spec.ts` (grounded,
    insufficient-context, invalid-timestamp) + `e2e/global-setup.ts`
    (seeds `e2e/fixtures/demo.srt` via `app.ingest --fake-embedder`;
    the cue text is exactly the smoke question so fake vectors match)
  - `src/routeTree.gen.ts` — generated on dev/build, committed
  - `vitest.config.ts`, ESLint/Prettier configs
  - Dev server http://localhost:3000
- Root: `docker-compose.yml` (service `db`, pgvector/pgvector:pg17, volume
  `pgdata`), `package.json` + `pnpm-workspace.yaml` (apps/*), `.env.example`,
  `AGENTS.md`, `.opencode/`.
- `data/demo/` — synthetic "Harbor Lights" show (S1E1, S1E2, S2E1; invented dialogue, 4 chunks/episode, one secret per episode) + README with ingest commands.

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
- `users(id, google_sub unique, email, display_name, created_at,
  disabled_at)` — identity key is Google `sub`, never email.
- `sessions(id, user_id→users CASCADE, token_hash unique, created_at,
  expires_at)` — only SHA-256 hashes of cookie tokens are stored.
- `oauth_states(state_hash PK, expires_at)` — single-use OAuth `state`s.
- `ask_usage(identity_kind, identity_key, day, count)` — composite PK;
  kind is `guest_ip` | `user` | `global`; incremented atomically
  (upsert … RETURNING) per accepted ask.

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
- Answer providers: `deepseek-flash` (Chat Completions, thinking disabled,
  temperature 0) is the default; `claude-haiku-5-5` (Messages API) joins it
  when keyed. Only keyed providers are advertised (`GET /models`); every
  provider receives the identical cutoff-filtered prompt.

## Retrieval path

`app/retrieval.py` builds one statement: `WHERE` = show id + lexicographic
`(season, episode)` cutoff (`end_sec <= timestamp_sec` for the current
episode) + `embedding_model` guard, then `ORDER BY embedding <=> query`
cosine distance, then `LIMIT` (default 8). No Python-side filtering.
Chunk `end_sec` is the maximum cue end in the chunk, so overlapping cues
cannot understate the cutoff. See `AGENTS.md` → "Spoiler invariant" and the
`spoiler-guard` skill; boundary/canary tests live in
`apps/api/tests/test_retrieval.py`.

## Answer path

`answer_question` calls `retrieve_chunks` (SQL cutoff), then drops chunks
farther than `MAX_CONTEXT_DISTANCE` (relevance only), and if any remain
builds a system+user prompt from exactly those chunks plus the server
cutoff. `SYSTEM_PROMPT` forbids later scenes/episodes/seasons, outside
knowledge, and speculation; citations mirror the chunks sent. With no
chunk within threshold it returns `INSUFFICIENT_CONTEXT_ANSWER` without
calling the model. `POST /ask` computes the cutoff from the request and
echoes it; `GET /shows` exposes only the show slug/title and season/episode
numbers — no episode titles, chunk text, or timestamps. Before answering,
`/ask` resolves identity (session cookie → user, else guest IP via
`app/usage.py`) and enforces persisted daily allowances (guest/user/global)
with reasoned 429s — a denied ask makes no provider call. Optional Google
sign-in (`app/auth.py`, no passwords) raises the allowance per account;
unset Google env vars = guest-only mode.

## Demo evaluation

`tests/test_demo_eval.py` ingests `data/demo` with `FakeEmbedder` under a
throwaway slug (plus an other-show canary chunk) and sweeps every chunk ×
viewer position (`POSITIONS`, incl. end−1/end pairs): allowed chunks must
be cited and appear in the prompt's CONTEXT section; denied chunks must
yield the insufficient-context answer with zero model calls. Questions
are chunk texts verbatim (fake embedder grounds only on exact match), so the sweep measures cutoff exclusion of the target chunk, not semantics or multi-chunk prompt leakage (covered by `test_answering.py`'s `max_distance=2.0` cases and `test_retrieval.py`'s filter-before-LIMIT canaries). It also asserts demo episode titles never appear in `/shows`.
The live counterpart (`live_eval.py`, natural questions, real providers,
opt-in `--run`) re-ingests as `harbor-lights-live` and checks citations,
prompt CONTEXT, and answer markers per case, printing top retrieval
distances to judge `MAX_CONTEXT_DISTANCE` on real vectors.

## Canonical commands

See `AGENTS.md` → "Canonical commands" (verified 2026-12-14); keep the two
files in sync. Step 4 additions: `pnpm --filter web exec playwright
install chromium` (once) and `pnpm --filter web test:e2e` (smoke; needs
db up + migrations — Playwright starts the API with `FAKE_PROVIDERS=1`
and the web dev server, and seeds via the ingest CLI). Step 5 addition:
`uv run pytest tests/test_demo_eval.py -v` and live eval
`uv run python -m live_eval` / `--run` (inside `apps/api`; demo ingest
commands in `data/demo/README.md`).

## Open TODOs

- ANN index + chunk-constant tuning: consciously deferred (measured
  2026-12-16: 13 chunks / 4 episodes / 2 shows in the dev DB). Exact
  scan after the cutoff filter stands until volume grows by orders of
  magnitude or latency/recall hurts. Live eval 2026-12-17 (Harbor Lights,
  real Voyage + DeepSeek, `docs/evals/2026-12-17-live-eval.md`): threshold
  default raised 0.5 → 0.55 (env `MAX_CONTEXT_DISTANCE`, relevance-only);
  chunk constants unchanged; re-tune threshold against real show data in
  production-readiness item 8.
