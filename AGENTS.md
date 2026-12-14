# AGENTS.md — What Is Going On

Spoiler-free answers about the episode/scene the user is currently watching:
the user supplies show, season, episode, and current timestamp; the app must
never reveal anything from later than that point.

## Stack and layout (planned — nothing scaffolded yet)

- `apps/web` — TanStack Start, package manager **pnpm** (package name `web`)
- `apps/api` — FastAPI, **uv**, SQLAlchemy-style access to PostgreSQL
- PostgreSQL + **pgvector** via Docker Compose (service `db`, root compose file)
- **Alembic** migrations, run from `apps/api`
- Ingestion v1: `.srt`/`.vtt` cues only → scene chunks → embeddings in pgvector

This directory had no code, manifests, or tooling when this file was written.
Commands below are the planned canonical forms: verify them against the real
`package.json`/`pyproject.toml`/compose file as soon as scaffolding lands,
fix this file in the same change, and treat executable config as truth when
the two disagree. Do not present planned commands as verified until run.

## Spoiler invariant (non-negotiable)

A chunk is retrievable iff:

    (chunk.season, chunk.episode) < (now.season, now.episode)
    OR (chunk.season == now.season AND chunk.episode == now.episode
        AND chunk.end_sec <= now.timestamp_sec)

- Bound on **`end_sec`**, not `start_sec`: a chunk 590–630s leaks future
  dialogue to a viewer at 600s. `end_sec == timestamp_sec` is allowed;
  `end_sec == timestamp_sec + 1` is denied.
- Filter in SQL **before** vector ranking and `LIMIT` — never
  retrieve-then-filter. Every retrieval path (SQL and pgvector) applies the
  same bound; a second code path without it is a bug.
- The answer prompt receives only filtered chunks. If they are insufficient,
  answer that the information is not available yet — never speculate about
  later scenes, episodes, or seasons.
- Every retrieval test fixture includes canary chunks that must NOT be
  returned: same-episode `end_sec = now + 1`, later episode (from its first
  second), later season. Also include allowed canaries: previous episode,
  same-episode `end_sec == now`.
- Any change to prompts, the chunker, filters, or retrieval SQL lands with
  updated spoiler-leakage tests in the same change. Use `/tdd-cutoff`.
  Load the `spoiler-guard` skill before reviewing such changes.

## Canonical commands (planned until scaffolded and verified)

Web (`apps/web`, from repo root):

    pnpm install
    pnpm --filter web dev
    pnpm --filter web lint
    pnpm --filter web typecheck
    pnpm --filter web test            # single test: append the test path/name pattern the runner accepts

API (`apps/api`, from repo root unless noted):

    uv sync                           # run inside apps/api
    uv run uvicorn app.main:app --reload   # planned entrypoint; confirm at scaffold
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy .
    uv run pytest                     # single test: uv run pytest <path>::<test> -xvs

Database / migrations:

    docker compose up -d db
    uv run alembic upgrade head       # run inside apps/api
    uv run alembic revision --autogenerate -m "<message>"
    uv run alembic downgrade -1

Verification order: lint → typecheck → test (spoiler tests first when
touching retrieval). Record exact single-test invocations here once the
runners exist; do not guess runner flags from memory in future sessions.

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
- Do not `git init`, scaffold apps, or add MCP servers unless explicitly asked.
- Once git exists, run independent work in separate worktrees.
- Keep this file compact: only facts an agent would otherwise miss. Delete
  stale or speculative lines. Update it in the same change that makes a fact
  here true or false.
