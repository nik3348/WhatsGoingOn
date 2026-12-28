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

## Subtitle ingestion

Put real `.srt`/`.vtt` files in the repo-root `data/raw/` directory
(gitignored). Synthetic fixtures used by tests live in `tests/fixtures/`.

From `apps/api`, ingest one episode:

    uv run python -m app.ingest ../../data/raw/ep01.srt \
        --show-slug demo --show-title "Demo Show" \
        --season 1 --episode 1 --episode-title "Pilot"

Add `--fake-embedder` for an offline run with deterministic 1024-dim
vectors (no Voyage call). Real ingestion reads `VOYAGE_API_KEY` from the
environment (see the root `.env.example`). Re-running for the same
show/season/episode replaces that episode's cues and chunks atomically, so
it is safe to re-ingest.

## HTTP API

- `GET /health` — readiness (503 until the database answers).
- `GET /shows` — shows → seasons → episodes for the picker (numbers only;
  no episode titles, chunk text, or timestamps).
- `GET /models` — answer models the UI may offer: registry entries whose
  provider key is set (`deepseek-flash` default when `DEEPSEEK_API_KEY` is
  set; `claude-haiku-5-5` when `ANTHROPIC_API_KEY` is set; only `fake`
  under `FAKE_PROVIDERS=1`). `/ask` accepts an optional `model` id from
  this list (unknown → 422) and echoes the resolved id in the response.
- `POST /ask` — grounded, spoiler-free answer:

    curl -s http://localhost:8000/ask -H 'content-type: application/json' -d '{
      "show_slug": "demo",
      "season": 1,
      "episode": 1,
      "timestamp_sec": 600,
      "question": "Who did it?"
    }'

  The cutoff is computed server-side from `season`/`episode`/
  `timestamp_sec`; only chunks ending at or before it are used. The model
  gets that whole transcript, or for long shows the most recent part plus
  the closest older chunks. The response echoes the cutoff and lists the
  chunks the model cited (`citations`: range, `text`, and
  `episode_seen_sec`, how far into that episode the viewer has seen). If nothing has aired yet it
  returns `insufficient_context: true` with a fixed "not available yet"
  answer and makes no model call. Daily allowances are enforced before any
  provider call; over-limit asks return 429 with a machine-readable
  `reason` (see Auth below).
- `GET /auth/google/login`, `GET /auth/google/callback` — Google sign-in
  (302 flow; see Auth below).
- `POST /auth/logout` — end the session behind the cookie (204).
- `GET /auth/me` — current identity for the header UI:
  `{signed_in, sign_in_available, email, display_name}`.

`/ask` needs at least one answer key: `DEEPSEEK_API_KEY` (default model
`deepseek-flash`) and/or `ANTHROPIC_API_KEY` (`claude-haiku-5-5`);
`ANSWER_MODEL` env overrides the default. `MAX_TRANSCRIPT_CHARS` env (default
`400000`, roughly 100k tokens) caps the transcript sent per question, and so
its cost. Only shows longer than that need `VOYAGE_API_KEY` at question time;
ingestion always does. Missing keys produce 503, never an ungrounded answer. Provider
failures during a question (outage, malformed response) also produce 503.

## Auth (Google sign-in)

Guests ask immediately under small daily allowances; Google sign-in raises
the allowance. There are no passwords. Enforcement is in `POST /ask`
*before* any provider call, so a denied ask spends nothing:

- Guest (per client IP): `GUEST_DAILY_ASKS` (default 5/day)
- Signed-in (per account): `USER_DAILY_ASKS` (default 50/day)
- Global ceiling: `GLOBAL_DAILY_ASKS` (default 2000/day; `0` disables a
  tier — unsafe for the global tier when public)

Denied asks return `429 {"detail": …, "reason": …}` with `Retry-After`
(seconds to UTC midnight). Reasons: `guest_limit`, `user_limit`,
`global_limit`, `account_disabled`. Every accepted ask counts, including
ones answered with "not available yet" (the embedding call is paid anyway).

Routes (all on the API):

- `GET /auth/google/login` — 302 to Google (404 when unconfigured).
- `GET /auth/google/callback` — sets the `wgo_session` cookie, 302 to the
  web app; failures redirect to `/?auth_error=sign_in_failed`.
- `POST /auth/logout` — deletes the server session (204).
- `GET /auth/me` — `{signed_in, sign_in_available, email, display_name}`.

Setup (one-time, outside code):

1. Create a Google OAuth 2.0 Web client in Google Cloud Console.
2. Register authorized redirect URIs exactly: dev
   `http://localhost:8000/auth/google/callback`, production
   `https://<api-public-host>/auth/google/callback`.
3. In root `.env`: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
   `GOOGLE_REDIRECT_URI` (must match a registered URI exactly — it is
   always sent as configured, never derived from the request Host).
4. Optionally tune `GUEST_DAILY_ASKS` / `USER_DAILY_ASKS` /
   `GLOBAL_DAILY_ASKS` / `SESSION_TTL_DAYS` / `TRUSTED_PROXY_IPS`.

With the Google variables unset the app runs guest-only: the sign-in
button hides and allowances still apply. To disable an abusive account,
set `users.disabled_at` in SQL — their asks are refused immediately.

Behind Traefik: do **not** enable uvicorn's `--proxy-headers` — there is
exactly one proxy-trust layer, in the app. Uvicorn's flag rewrites the
peer address from forwarded headers before the app sees it, which would
defeat the app's own trusted-peer check. Instead, list the Traefik/Docker
peer IPs in `TRUSTED_PROXY_IPS` (exact IPs only, no CIDR ranges); the app
resolves client IPs itself from the raw peer: `CF-Connecting-IP` first,
then `X-Forwarded-For`, only from trusted peers. Before public exposure,
verify on the real uvicorn/Traefik/cloudflared chain both parts: (a) from
the internet, a forged `CF-Connecting-IP`/`X-Forwarded-For` does not
change the guest key; and (b) the uvicorn port is unreachable from outside
the Docker network (the tunnel/Traefik path is the only way in).
**Invariant:** `CF-Connecting-IP` is trusted only because the Cloudflare
Tunnel is the sole ingress to the server. If origin ports are ever
published directly to the internet, remove that trust first — anyone
could then forge the header and reset their guest allowance at will.

## Migrations

    uv run alembic revision --autogenerate -m "<message>"
    uv run alembic upgrade head
    uv run alembic check           # models vs live schema drift
    uv run alembic downgrade -1

## Fetched shows

Set the three `OPENSUBTITLES_*` values in the root `.env` and restart the API.
A viewer can then find any show; asking about an episode downloads its
subtitles first, and earlier episodes follow in the background. A free account
allows 20 downloads a day; catching up stops with 3 left and resumes at the
next question. Keep the app private: the provider's terms do not allow serving
downloaded files to other users.

Design: `docs/superpowers/specs/2026-12-28-fetch-subtitles-design.md`.
