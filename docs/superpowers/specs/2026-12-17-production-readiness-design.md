# Production Readiness Roadmap Design

Status: approved 2026-12-17; item 1 implemented 2026-12-17 (commits
`19516a8`..`a5d138b`, see `docs/superpowers/README.md`); items 2–8
pending.
Related: `docs/superpowers/plans/2026-12-17-real-provider-validation.md`
(item 1).

## 1. Intent and why

The MVP is built and green locally: spoiler-bounded retrieval, grounded
answers, web UI, auth/allowances, model picker, and deterministic offline
tests all pass. What stands between here and a production launch is a
known, finite list of hardening and validation work. This design fixes
that list, its order, and the exit criteria per item so each can be
planned and landed independently without re-litigating scope.

## 2. Goals, non-goals, anti-goals

Goals:
- One roadmap covering every remaining production and development gap.
- Each item is independently plannable, testable, and landable in the
  order below.
- Item 1 (real provider behavior) comes first because it can change
  product defaults (`MAX_CONTEXT_DISTANCE`, chunk constants, retrieval
  quality) before deployment work bakes them in.

Non-goals:
- New product features (conversation history, streaming, paid tiers,
  account pages, admin UI).
- Replacing providers or the embedding model.
- Changing the spoiler invariant or the locked model/embedding contract.

Anti-goals:
- Declaring an item done from offline fakes alone where real providers or
  real ingress are the thing being validated.
- Coupling items so one blocks all others; later items may be reordered if
  a launch blocker moves up.

## 3. Baseline (verified 2026-12-17)

- API: `ruff`, `mypy`, `alembic check`, 200 pytest tests pass.
- Web: `eslint`, `tsc`, 47 vitest tests, production `vite build`, and
  3 Playwright smoke tests pass against real API/DB with fake providers.
- No `TODO`/`shortcut:` markers in `apps/`.
- Known open deferral in `docs/Codemap.md`: ANN index and chunk-constant
  tuning, measured on 13 demo chunks, pending real provider vectors.
- Existing deployment topology decisions live in
  `docs/superpowers/specs/2026-12-16-auth-design.md` §6.11 (Docker
  containers on one server behind Traefik, ingress only via Cloudflare
  Tunnel; app is the single proxy-trust layer).

## 4. Constraints

- Spoiler invariant (AGENTS.md) unchanged; any change to retrieval,
  chunking, prompts, or thresholds lands with spoiler tests.
- No test calls a paid API; live provider runs are opt-in commands and
  their results are recorded, not asserted in CI.
- Production secrets live only in the server environment / root `.env`,
  never in the repo.
- Each item gets its own plan in `docs/superpowers/plans/` and updates
  `docs/superpowers/README.md`, `docs/Codemap.md`, and `AGENTS.md` when a
  fact there changes.

## 5. Approaches considered

**A. One big production plan (ruled out).** Simpler to write once, but
mixes paid-API validation, infra, CI, and operational policy into one
unreviewable change; each area has different blast radius and ordering
needs.

**B. Fixed-sequence item plans (chosen).** One roadmap spec plus one
plan per item, authored when the item starts (item 1's plan authored now).
Keeps each change independently testable and lets real-provider findings
adjust later plans.

**C. Tackle only launch blockers first (rejected for now).** Faster to
deploy, but hides the development/validation gaps (real providers, e2e
sign-in, content ingestion) that affect what production should ship.

## 6. Roadmap items (in order)

### Item 1 — Real provider validation and tuning
Validate retrieval and grounded answers with real Voyage embeddings and
the real answer models, make the relevance threshold tunable without a
code deploy, and record the tuning decisions.

Exit criteria:
- `MAX_CONTEXT_DISTANCE` is configurable via env (validated, default
  unchanged `0.5`) and wired through `/ask` and `live_eval`.
- `live_eval` supports `--threshold` and prints the active threshold and
  per-case target distance.
- Live runs recorded for `deepseek-flash` (and `claude-haiku-5-5` when its
  key is set) in `docs/evals/` with results and an explicit
  keep/change decision for threshold, chunk constants, and ANN index.
- Whether tuning changed defaults is covered by tests; the demo spoiler
  sweep still passes.

### Item 2 — Security and ingress hardening
Production secrets and hostnames, Google OAuth production client,
verification of proxy-header trust and port exposure on the real
Traefik/Cloudflare Tunnel chain, cookie/CSRF check, and checking
`FAKE_PROVIDERS` is unset.

Exit criteria: written verification evidence for forged
`CF-Connecting-IP`/`X-Forwarded-For` from the internet not changing the
guest key, uvicorn unreachable externally, sign-in/logout work over HTTPS
with the production redirect URI, and a production env checklist.

### Item 3 — Deployment and release runbook
Package API and web as containers (or documented equivalent), define the
proxy/TLS topology and startup order (`alembic upgrade head` before the
API accepts traffic), add a root `README.md` runbook covering local dev,
migration, ingestion, and rollback.

Exit criteria: from a clean checkout, the documented commands start db,
migrate, build web, serve both services behind the proxy; `/health` is
200; rollback steps are written.

### Item 4 — CI/CD
Automated checks on push/PR for API (`ruff check`, `ruff format --check`,
`mypy`, `pytest`, `alembic check` against a Postgres service) and web
(`lint`, `typecheck`, `test`, `build`, Playwright e2e), plus a deploy
procedure (manual or automated) with migration step.

Exit criteria: CI runs green on `main` and blocks merges on failure;
deploy procedure applies migrations and restarts services.

### Item 5 — Observability and alerting
Request/error logging with provider failures distinguishable from
validation errors, uptime check against `/health`, alerts for 5xx spikes,
provider outages (503s), and daily spend/cap events.

Exit criteria: logs survive container restarts in a queryable place; an
alert fires for a simulated DB-down `/health` 503 and for a forced provider
503 path; alert destinations are documented in the runbook.

### Item 6 — Cost, abuse, and data lifecycle
Tune daily allowances for launch, set provider billing alerts, document
the account-disable procedure, and add cleanup/retention for expired
`oauth_states`/`sessions` and old `ask_usage` rows.

Exit criteria: caps configured and documented with worst-case daily cost;
billing alerts active; a cleanup routine exists and is tested; disable
and retention procedures are in the runbook.

### Item 7 — Backups and restore drill
Automated Postgres backups of the `pgdata` volume (including pgvector
data and usage/session tables) and a documented, actually executed restore
into a fresh database with verification.

Exit criteria: restore from a real backup into a scratch DB succeeds and
`alembic check` plus a sample `/ask` pass; backup schedule and retention
documented.

### Item 8 — Content ingestion and remaining dev gaps
Real subtitle ingestion workflow and runbook (including licence/rights
confirmation, `.srt`/`.vtt` validation, and a real-data spoiler sweep with
real embeddings), browser e2e for Google sign-in and allowance limits
(fake OAuth endpoints), and any CLI ingestion ergonomics found lacking.

Exit criteria: at least one real show ingested and verified with the
spoiler sweep and live eval; sign-in/limit flows covered by Playwright
against fake Google endpoints; ingestion runbook in the root README.

## 7. Decisions made by the designer (owner, correct these if wrong)

- Item order above; item 1 first.
- One plan per item, authored as each item starts; future items are
  scoped here and planned in detail later.
- Item 1 keeps the default threshold at `0.5` unless live evidence
  justifies a change, and makes threshold env-tunable rather than
  code-patched for each experiment.
- Live eval results are recorded as a human-reviewed log under
  `docs/evals/`, not CI-enforced (paid, non-deterministic).

## 8. Left to the builder

- Exact plan tasks per item (see the item 1 plan now).
- Concrete hosting/proxy config files in item 3 (Traefik labels, compose
  services, Dockerfiles) following the §6.11 topology.
- CI provider config in item 4 (GitHub Actions assumed; adjust if the
  remote uses another provider).
- Which logging/alerting services to wire in item 5, subject to whatever
  the server already runs.

## 9. Success criteria

- Every item in §6 has a completed plan and is marked implemented in
  `docs/superpowers/README.md` with date and commit.
- A clean checkout can be taken to a public, spoiler-safe deployment
  using only the root README and the recorded verification evidence.
