# Demo show — Harbor Lights (synthetic)

Invented dialogue written for this repo; not a real show. Three episodes,
four chunks each after ingestion (two cues per chunk, separated by >1.5s
gaps). Each episode ends its third chunk with a secret that later episodes
treat as established fact:

- S1E1: Finn signed the ship's manifest under the alias "Frank Ellis".
- S1E2: Harbor master Tom forged the harbor ledger.
- S2E1: Tom hid the missing ledger page in the lamp room.

Episode titles below are stored in the DB at ingest time but are never
exposed by `GET /shows` (numbers only), so they cannot spoil anything.

## Ingest (offline, deterministic — for tests/smoke)

From `apps/api` (db up + `uv run alembic upgrade head` first):

    uv run python -m app.ingest ../../data/demo/harbor-lights-s01e01.srt \
        --show-slug harbor-lights --show-title "Harbor Lights" \
        --season 1 --episode 1 --episode-title "The Return" --fake-embedder
    uv run python -m app.ingest ../../data/demo/harbor-lights-s01e02.srt \
        --show-slug harbor-lights --show-title "Harbor Lights" \
        --season 1 --episode 2 --episode-title "The Ledger" --fake-embedder
    uv run python -m app.ingest ../../data/demo/harbor-lights-s02e01.srt \
        --show-slug harbor-lights --show-title "Harbor Lights" \
        --season 2 --episode 1 --episode-title "The Lamp Room" --fake-embedder

Re-running an episode replaces its cues/chunks atomically. For real
grounded answers instead of fake ones, drop `--fake-embedder`, set
`VOYAGE_API_KEY`/`ANTHROPIC_API_KEY`, and re-ingest.

Note: with the fake embedder, a question only grounds when it exactly
equals a chunk's text (see `apps/api/tests/test_demo_eval.py`), so the
offline demo is for exercising the cutoff paths and UI, not semantics.

## Spoiler evaluation

    uv run pytest tests/test_demo_eval.py -v

Sweeps every demo chunk: at `end_sec` the chunk is retrievable and cited;
one second earlier (same episode) neither the chunk nor its text reaches
the prompt/model; earlier-episode secrets are allowed from the next
episode's first second.

Live-provider counterpart (natural questions, real Voyage/Anthropic,
paid calls, opt-in): from `apps/api`, `uv run python -m live_eval` for
the dry-run plan, then `uv run python -m live_eval --run` once
`VOYAGE_API_KEY`/`ANTHROPIC_API_KEY` are set in the root `.env`. It
re-ingests this demo as `harbor-lights-live` with real embeddings.
