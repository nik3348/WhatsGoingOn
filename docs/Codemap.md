# Codemap — What Is Going On

Compact module/schema checkpoint. Sessions: read this instead of re-scanning
the repo. Maintained via the `codemap` skill; keep it factual and < ~150 lines.

## Status

Planned only. As of 2026-12-14 nothing is scaffolded: no `apps/web`,
`apps/api`, compose file, migrations, or code exist yet. Instruction/OpenCode
scaffolding (`AGENTS.md`, `opencode.jsonc`, `.opencode/`) is in place.

## Planned layout

- `apps/web` — TanStack Start (pnpm). Entrypoint: TBD at scaffold.
- `apps/api` — FastAPI (uv), Alembic migrations. Entrypoint: TBD at scaffold.
- Docker Compose (root) — PostgreSQL + pgvector, service `db`. TBD at scaffold.
- `.opencode/` — project agents, skills, commands, guardrails plugin.

## Planned schema (pgvector)

- shows / seasons / episodes — identity + ordering (season, episode numbers)
- cues — episode FK, start/end seconds, text (parsed from `.srt`/`.vtt`)
- chunks — episode FK, season, episode, start_sec, end_sec, text, embedding
  (pgvector; index type/dimensions TBD at scaffold)

## Retrieval path

Filter in SQL before vector ranking/`LIMIT`:
`(season, episode) < (now.season, now.episode)` OR same episode with
`end_sec <= timestamp_sec`. See `AGENTS.md` → "Spoiler invariant" and the
`spoiler-guard` skill.

## Canonical commands

See `AGENTS.md` → "Canonical commands". Planned until verified at scaffold;
keep the two files in sync.

## Open TODOs

- Scaffold `apps/web` and `apps/api`; replace every TBD above with real
  entrypoints, package names, and verified commands.
- Choose embedding model/dimensions and pgvector index type.
- Choose the Python typechecker (currently written as `mypy` in AGENTS.md).
