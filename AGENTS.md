# AGENTS.md — What Is Going On

Spoiler-free answers about the episode/scene the user is currently watching:
the user supplies show, season, episode, and current timestamp; the app must
never reveal anything from later than that point.

## Stack and layout

- `apps/web` — TanStack Start (React, Vite; pnpm workspace package `web`).
  Dev server http://localhost:3000; the home route is the whole UI: place
  line with a change panel, answer with cited lines, and an ask bar kept at
  the bottom of the screen (time, question). Changing episode must clear
  the time, or the old one could reveal the new episode.
- `apps/api` — FastAPI, SQLAlchemy 2 (sync, psycopg), Alembic, uv.
  Entrypoint `app.main:app`; models in `app/models.py`.
- Auth: guest-first — anonymous asks under per-IP daily allowances
  (`app/usage.py` counters in Postgres), optional Google sign-in
  (`app/auth.py`, DB sessions, no passwords) raises the per-account cap;
  setup/trust notes in `apps/api/README.md` “Auth”.
- PostgreSQL + pgvector via Docker Compose (service `db`,
  `pgvector/pgvector:pg17`, volume `pgdata`).
- Python 3.13 (`apps/api/.python-version`), Node 22, pnpm 12 (corepack;
  pinned in root `package.json`). Root is a pnpm workspace (`apps/*`).
- Ingestion v1: `.srt`/`.vtt` cues only → small gap-based chunks (tunable
  constants, not hardcoded) → embeddings in pgvector.
- Fetched shows: `GET /shows/search` + `POST /shows` (TVmaze, `app/tvmaze.py`)
  store episode numbers as `episodes.subtitles = "wanted"`; `/ask` fetches the
  current episode from OpenSubtitles (`app/opensubtitles.py`), then
  `app/library.py` `catch_up` fetches earlier ones in the background. At
  0:00 `/ask` fetches the previous episode instead of the current one. Never
  fetch later episodes. **Single viewer only**: their terms forbid serving
  stored files to other users, so this must change before the app is public.
- `data/demo/` — synthetic "Harbor Lights" demo show (invented SRTs,
  S1E1/S1E2/S2E1, one secret per episode) + README with ingest commands.
  `apps/api/tests/test_demo_eval.py` sweeps it for spoiler leakage.

## Spoiler invariant (non-negotiable)

A chunk is retrievable only within the viewer's show AND iff:

    chunk.show_id == now.show_id
    AND (
      (chunk.season, chunk.episode) < (now.season, now.episode)
      OR (chunk.season == now.season AND chunk.episode == now.episode
          AND chunk.end_sec <= now.timestamp_sec)
    )

- Bound on **`end_sec`**, not `start_sec`: a chunk 590–630s leaks future
  dialogue to a viewer at 600s. `end_sec == timestamp_sec` is allowed;
  `end_sec == timestamp_sec + 1` is denied.
- `chunks.end_sec` is the **maximum** cue end in the chunk, never merely the
  file-order last cue: overlapping or out-of-order cues must not understate
  it. Ingestion sorts cues by start; the chunker uses the running max end.
- Fetched files may be cut differently from the viewer's video. Until
  `episodes.timing_confirmed`, `answer_question` lowers the cutoff by 30 s
  (`UNCONFIRMED_TIMING_MARGIN_SEC`). `POST /timing` confirms it or moves the
  episode's chunks; `cues` keep the file's own times.
- `parse_srt_lenient` (downloads only) splits on timing lines, so a missing
  blank line cannot pull a later line into an earlier cue.
- Filter in SQL **before** vector ranking and `LIMIT` — never
  retrieve-then-filter. Both paths (`load_transcript` and `retrieve_chunks`)
  use `cutoff_predicate`; a code path without it is a bug.
- `chunks` denormalise `show_id`/`season`/`episode` so the bound is a
  single-table predicate; `ix_chunks_cutoff` covers
  `(show_id, season, episode, end_sec)`. No ANN index for MVP — exact scan
  after filtering.
- `episodes.summary` covers a whole episode, so it is usable only when
  `(season, episode) < (now.season, now.episode)` in the same show. Read it
  only through `load_summaries`. Fixtures need canary summaries too.
- The answer prompt receives only filtered chunks and summaries. If they are insufficient,
  answer that the information is not available yet — never speculate about
  later scenes, episodes, or seasons.
- Every retrieval test fixture includes canary chunks that must NOT be
  returned: same-episode `end_sec = now + 1`, later episode (from its first
  second), later season, and a chunk from another show. Also include allowed
  canaries: previous episode, same-episode `end_sec == now`.
- Any change to prompts, the chunker, filters, or retrieval SQL lands with
  updated spoiler-leakage tests in the same change. Use `/tdd-cutoff`.
  Load the `spoiler-guard` skill before reviewing such changes.

## Embeddings and answer model (locked)

- Embeddings: Voyage `voyage-4-lite`, **1024 dimensions**, requested
  explicitly; chunks use `input_type="document"`, questions
  `input_type="query"`. Constants live in `app/config.py`; the dimension is
  baked into `chunks.embedding vector(1024)`.
- Changing model or dimensions = migration + full re-embed. Retrieval must
  reject query embeddings from any other model (`chunks.embedding_model`,
  written from `Embedder.model`; fake vectors are labelled `fake`).
- Answers: provider registry in `app/answering.py` behind the `AnswerModel`
  interface (httpx). Default `deepseek-flash` via DeepSeek Chat Completions
  (`DEEPSEEK_API_KEY`; thinking disabled, temperature 0); Anthropic
  `claude-haiku-5-5` via the Messages API is selectable when
  `ANTHROPIC_API_KEY` is set. `ANSWER_MODEL` (env, default `deepseek-flash`
  in `app/config.py`) picks the unselected-request default; `GET /models`
  advertises keyed providers for the viewer's per-question picker, and
  `/ask` accepts an optional registry-validated `model` id (unknown → 422)
  and echoes the resolved id. Answers are grounded only in the
  cutoff-filtered chunks; citations are the excerpts the model marked (`[3]`),
  parsed and stripped by `extract_citations`. The prompt allows only `- `
  bullets and `**bold**`, which the web `parseAnswer` renders.
- `/ask` sends the whole allowed transcript up to `MAX_TRANSCRIPT_CHARS` (env,
  default 400,000). Over that it keeps the newest chunks and adds vector-search
  matches from older ones; only then is an embedding call made. It also sends
  `episodes.summary` for the older ones, which `app/summaries.py` writes after
  an answer: one model call per episode, once, outside the daily limits. There is no
  relevance threshold. With no allowed chunk it returns a fixed "not available
  yet" answer without calling the model; the model uses the same sentence to
  refuse, which sets `insufficient_context`.
- Put both behind `Embedder`/`AnswerModel` interfaces with fakes for tests;
  no test may call a paid API.
- `FAKE_PROVIDERS=1` (exact value, dev only — never production) swaps the
  HTTP layer to `FakeEmbedder`/`FakeAnswerModel` for the Playwright smoke
  test (the model registry then advertises only `fake`); startup logs a
  warning. FakeEmbedder hashes full text, so
  vector search only finds a chunk when the query equals its text — the
  over-budget tests rely on that. Tests normally use
  `dependency_overrides` instead.

## Canonical commands (verified 2026-12-14)

Web, from repo root:

    pnpm install
    pnpm --filter web dev      # http://localhost:3000
    pnpm --filter web lint
    pnpm --filter web typecheck
    pnpm --filter web test     # single file: pnpm --filter web test src/lib/api.test.ts
    pnpm --filter web exec playwright install chromium   # once; browser downloads outside the repo
    pnpm --filter web test:e2e # smoke: db up + migrations applied; Playwright starts API (FAKE_PROVIDERS=1) + web, seeds e2e fixture via ingest CLI; WEB_PORT=3001 if 3000 is taken
    pnpm --filter web build    # regenerates src/routeTree.gen.ts (committed)

API, inside `apps/api`:

    uv sync
    uv run uvicorn app.main:app --reload    # http://localhost:8000
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy .
    uv run pytest              # single test: uv run pytest tests/test_health.py::test_health_ok_when_db_answers -xvs
    uv run pytest tests/test_demo_eval.py -v   # spoiler eval sweep over data/demo (db up)
    uv run python -m live_eval                 # live-provider eval plan (dry-run; no network)
    uv run python -m live_eval --run           # PAID Voyage/Anthropic calls; needs keys in root .env + db up

Database / migrations:

    docker compose up -d db                    # from repo root
    uv run alembic upgrade head                # inside apps/api
    uv run alembic revision --autogenerate -m "<message>"
    uv run alembic check                       # models vs live schema drift
    uv run alembic downgrade -1
    docker compose exec -T db psql -U whatsgoingon -d whatsgoingon -c '\dt'

Verification order: lint → typecheck → test (spoiler tests first when
touching retrieval).

## OpenCode project setup

- `opencode.jsonc` (root) — shared settings, `allow`/`ask`/`deny` permissions,
  formatter, and only the MCP servers this repo needs (context7, playwright).
  Adding an MCP server requires justification here; no DB MCP — database
  access goes through audited code and tests, not agent-issued SQL.
- `.opencode/skills/spoiler-guard/` — cutoff/retrieval audit checklist.
- `.opencode/skills/codemap/` — maintains `docs/Codemap.md`; read that file
  after milestone changes instead of re-scanning the whole repo.
- `.opencode/commands/tdd-cutoff.md` (`/tdd-cutoff`), `clean-pass.md`
  (`/clean-pass`) — repeatable workflows.
- `.opencode/agents/spoiler-auditor.md` — read-only subagent for spoiler and
  off-by-one review. `.opencode/agents/ingestion-builder.md` — subagent for
  `.srt`/`.vtt` parsing, chunking, and embedding/indexing under `apps/api`.
- `.opencode/plugins/guardrails/` — warns on debug statements left in edited
  files. Formatting itself comes from `formatter: true` in `opencode.jsonc`.

## Workflow rules

- Scope non-trivial features in Plan mode first; implement in Build mode.
- Spec-driven work lives in `docs/superpowers/` (`specs/YYYY-MM-DD-<slug>-design.md`
  → `plans/`, indexed in `docs/superpowers/README.md`): lifecycle draft →
  approved → implemented (date + commit in the index and spec Status line);
  freeze plan checkboxes at implementation, don't retro-tick. Update
  `docs/Codemap.md` in the same change that lands a plan.
- Do not `git init`, scaffold apps, or add MCP servers unless explicitly asked.
- Once git exists, run independent work in separate worktrees.
- Keep this file compact: only facts an agent would otherwise miss. Delete
  stale or speculative lines. Update it in the same change that makes a fact
  here true or false.
