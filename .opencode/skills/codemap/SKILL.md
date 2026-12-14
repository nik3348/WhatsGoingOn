---
name: Codemap
description: Maintain docs/Codemap.md, the compact module/schema map of this repo. Use after milestone changes, and read docs/Codemap.md at session start instead of re-scanning the whole repo.
---

# Codemap / Schema Checkpoint

`docs/Codemap.md` is the orientation file for this repo. Keep it compact
(target: under ~150 lines) and factual — update it in the same change that
makes it stale.

## When to update

- A milestone lands (new app/package, new ingestion stage, new retrieval
  path, schema migration, prompt/filter change).
- Any entrypoint, module boundary, or canonical command changes.

## What to record

1. **Layout** — directories and what lives in each (`apps/web`, `apps/api`,
   ingestion, migrations), with the real entrypoint file per app.
2. **Schema** — core tables/columns: shows, seasons, episodes, cues,
   chunks (season/episode/start_sec/end_sec), embeddings (pgvector index
   type/dimensions), and the migration that last changed them.
3. **Retrieval path** — where the spoiler bound is enforced,
   in SQL before ranking/`LIMIT`; name the function/query.
4. **Commands** — canonical install/dev/test/lint/typecheck/migration
   commands exactly as in `AGENTS.md` (keep the two in sync).
5. **Open TODOs** — planned-but-not-built pieces, marked as such.

## Rules

- Prefer naming concrete files/functions over prose descriptions.
- Delete superseded entries; do not append a changelog here (git history
  covers that).
- Never record a command, table, or entrypoint that does not exist yet
  without marking it planned.
