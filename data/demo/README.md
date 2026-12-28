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
answers, run the API without `FAKE_PROVIDERS` and with an answer key set.

Note: the fake embedder is enough for real answers on this demo. It is short
enough to be sent whole, so only `DEEPSEEK_API_KEY` or `ANTHROPIC_API_KEY`
matters. Vector search is used only for shows over `MAX_TRANSCRIPT_CHARS`,
and those must be ingested with real embeddings.

## Spoiler evaluation

    uv run pytest tests/test_demo_eval.py -v

Asks from many viewer positions and checks that the prompt and citations
hold exactly the chunks allowed there, both with the whole transcript and
with a tiny budget that forces vector search.

Live-provider counterpart (natural questions, real Voyage/Anthropic,
paid calls, opt-in): from `apps/api`, `uv run python -m live_eval` for
the dry-run plan, then `uv run python -m live_eval --run` once
`VOYAGE_API_KEY`/`ANTHROPIC_API_KEY` are set in the root `.env`. It
re-ingests this demo as `harbor-lights-live` with real embeddings.
