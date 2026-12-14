---
name: Spoiler Guard
description: Audit retrieval, prompts, and tests for spoiler leakage past the viewer cutoff (season, episode, timestamp_sec). Use before changing or reviewing prompts, chunkers, filters, or retrieval SQL/vector queries.
---

# Spoiler-Cutoff & Retrieval Audit

Load this skill whenever a change touches chunking, retrieval SQL, pgvector
queries, answer prompts, or their tests. The invariant (also in `AGENTS.md`):

    allowed(chunk, now) :=
      (chunk.season, chunk.episode) < (now.season, now.episode)
      OR (chunk.season == now.season AND chunk.episode == now.episode
          AND chunk.end_sec <= now.timestamp_sec)

## Checklist

1. **Filter placement** — the bound is in the SQL `WHERE` clause, applied
   before `ORDER BY embedding <=> ...` and before `LIMIT`. Reject any
   retrieve-then-filter implementation, in every retrieval path.
2. **Bound field** — filtering uses `end_sec <= timestamp_sec`, never
   `start_sec`. A chunk spanning the current second is excluded entirely.
3. **Episode/season ordering** — earlier episodes/seasons fully allowed,
   later ones never, including from second 0. Check the comparison is
   lexicographic on `(season, episode)`, not independent `<=` on each field
   (which would wrongly allow S2E1 for a viewer at S1E5, or S1E9 for S2E1).
4. **Off-by-one tests exist** — boundary cases at exactly `now` (allowed)
   and `now + 1` (denied) for the same episode, plus next-episode and
   next-season canaries, plus a previous-episode allowed case.
5. **Fixtures carry canaries** — test data includes future chunks with
   distinctive marker text; tests assert the marker never appears in
   retrieved context or the final answer.
6. **Prompt hygiene** — the system/answer prompt receives only filtered
   chunks, states the cutoff, and instructs the model to say the
   information is not available yet instead of speculating about the future.
7. **Chunker contract** — every produced chunk carries `season`, `episode`,
   `start_sec`, and `end_sec`; chunks never span episode boundaries.
8. **No side channels** — summaries, titles, "previously/next" metadata, or
   recommendations passed to the model also respect the cutoff.

## Report format

List findings by severity with file and line references. A missing boundary
test or a `start_sec` filter is blocking. If no leakage path is found, say
so explicitly and name the exact queries/tests inspected.
