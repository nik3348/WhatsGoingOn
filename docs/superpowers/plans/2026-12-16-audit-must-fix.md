# Audit Must-Fix Implementation Plan

> **Status:** Tasks 1 & 3 implemented 2026-12-16 in commit `37002cd`; Task 2 superseded by the auth design (see note at Task 2). Checkboxes below frozen as written, not retro-ticked. See `docs/superpowers/README.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the three must-fix audit findings: provider failures return clean 503s, strangers cannot burn the owner's paid Voyage/Anthropic keys, and the Postgres port binds to localhost only. (Update 2026-12-16: finding 1's fix moved to the auth design — see Task 2 note.)

**Architecture:** Three independent tasks, no shared interfaces between them. Task 1 converts provider parse errors to `RuntimeError` in the two HTTP clients and maps `RuntimeError` to 503 in the `ask()` handler. Task 3 is a one-line compose port bind. Task 2 is **superseded** by `docs/superpowers/specs/2026-12-16-auth-design.md` and its plan `docs/superpowers/plans/2026-12-16-authentication.md` — do not implement it as written.

**Tech Stack:** Python 3.12+ (running 3.13), FastAPI/Starlette, httpx, pytest, Docker Compose. All API commands run from `apps/api` via `uv run`.

**Spec:** No spec file exists. The spec is audit findings 1–3 from the 2026-12-16 repo audit, reproduced in Goal/Global Constraints below. Executors read this plan as the spec.

## Global Constraints

- Spoiler invariant (`AGENTS.md`) is untouched: no changes to retrieval, the chunker, cutoff SQL, or prompts in any task.
- No new dependencies. Task 2 uses only the standard library.
- No auth is added (the product has no user system). The rate limiter caps per-IP spend; it is not identity.
- Limiter state is in-process and assumes the documented single uvicorn process. Multi-worker deployment would multiply the effective limit — record this as a `shortcut:` comment in `rate_limit.py`.
- Env var names and defaults are exact: `ASK_RATE_LIMIT_PER_MINUTE`, default `20`; `0` or negative disables limiting; non-numeric values fall back to `20`.
- Provider-error responses to clients use the fixed detail string `"AI provider unavailable"` — never the upstream error text.
- Verification order per `AGENTS.md`: `uv run ruff check .` → `uv run ruff format --check .` → `uv run mypy .` → `uv run pytest`. DB-backed tests skip when Postgres is down (known baseline: 42 skipped); Task 1's endpoint test needs the DB (`docker compose up -d db` + `uv run alembic upgrade head` from `apps/api`) for a full pass, its client-level tests do not.
- One commit per task, messages pinned in each task's final step.

## Review Focus

- **Spoofed or shared client IP:** a viewer sends a fake `X-Forwarded-For` expecting limit evasion, or many viewers sit behind one office NAT/proxy IP expecting separate buckets. Expected behaviour (Task 2): the header is ignored, the connection peer IP is used, so spoofing gains nothing; shared-IP viewers do share one bucket (documented limit of the single-process design). Preflight `OPTIONS /ask` must not be counted or blocked.
- **Window boundary:** a rate-limited viewer retries exactly as the minute rolls over, expecting to be let through; and a denied response must never carry `Retry-After: 0`. Expected (Task 2): first request in the new window is allowed; `Retry-After` is the ceiling of seconds left in the window, minimum 1 when denied.
- **Provider failure shapes:** Voyage/Anthropic returns 429, 500, 200-with-non-JSON, 200-with-wrong-shape, or 200-with-empty-content during a question. Expected (Task 1): every shape becomes HTTP 503 with detail `"AI provider unavailable"` and no upstream text in the body.
- **Misconfigured limiter env:** `ASK_RATE_LIMIT_PER_MINUTE` unset, `0`, negative, or `abc`. Expected (Task 2): unset→20, `0`/negative→disabled, garbage→20; the app starts in all cases.
- **Compose bind side effect:** asecond machine (or a phone) that used to reach Postgres directly at `<host>:5432` now cannot. Expected (Task 3): connection refused from other hosts; the API on the same host (localhost:5432) and any future compose-internal service traffic (`db:5432` over the compose network) are unaffected.

## File Structure

- Modify: `apps/api/app/embeddings.py` — `VoyageEmbedder._request`: malformed JSON and malformed items raise `RuntimeError`.
- Modify: `apps/api/app/answering.py` — `AnthropicAnswerModel.complete`: same conversion.
- Modify: `apps/api/app/api.py` — `ask()`: catch `RuntimeError` → 503.
- Create: `apps/api/app/rate_limit.py` — `RateLimiter` (fixed-window counter, injectable clock) and `RateLimitMiddleware` (pure ASGI, only `POST /ask`).
- Modify: `apps/api/app/config.py` — `Settings.ask_rate_limit_per_minute` + env parsing.
- Modify: `apps/api/app/main.py` — register the limiter middleware (before CORS so 429s still carry CORS headers).
- Modify: `.env.example` — document `ASK_RATE_LIMIT_PER_MINUTE=20`.
- Modify: `docker-compose.yml` — ports bind to `127.0.0.1`.
- Test: `apps/api/tests/test_embeddings.py`, `apps/api/tests/test_answering.py`, `apps/api/tests/test_config.py` (extend); `apps/api/tests/test_rate_limit.py` (create).

---

### Task 1: Provider failures return 503, not 500/422

**Files:**
- Modify: `apps/api/app/embeddings.py` (`_request`, lines 127–166)
- Modify: `apps/api/app/answering.py` (`complete`, lines 116–142)
- Modify: `apps/api/app/api.py` (`ask`, lines 119–135)
- Test: `apps/api/tests/test_embeddings.py`, `apps/api/tests/test_answering.py`

**Interfaces:**
- Consumes: existing `httpx.MockTransport` test patterns in both test files; existing `seeded`/`api_client` fixtures and `FakeAnswerModel` in `test_answering.py`.
- Produces: contract that every provider-side failure in `complete()`/`_request()` raises `RuntimeError` (never `TypeError`, never a bare `ValueError` from JSON parsing). `POST /ask` maps `RuntimeError` → 503 `{"detail": "AI provider unavailable"}`. The ingestion CLI already catches `RuntimeError`, so it inherits consistent behaviour with no change.

- [ ] **Step 1: Write the failing client tests**

In `tests/test_embeddings.py`, following the existing `test_voyage_embedder_rejects_wrong_dimension` pattern (MockTransport handler, `monkeypatch.setenv("VOYAGE_API_KEY", "test-key")`, `try/finally: embedder.close()`):

```python
def test_voyage_embedder_rejects_non_json_response(monkeypatch): ...
    # handler returns httpx.Response(200, content=b"not json")
    # assert pytest.raises(RuntimeError, match="not valid JSON")

def test_voyage_embedder_rejects_malformed_embedding_item(monkeypatch): ...
    # handler returns 200 {"data": [{"index": 0, "embedding": "nope"}]}
    # assert pytest.raises(RuntimeError, match="malformed")
```

In `tests/test_answering.py`, following `test_anthropic_client_rejects_response_without_text`:

```python
def test_anthropic_client_rejects_non_json_response(monkeypatch): ...
    # handler returns httpx.Response(200, content=b"not json")
    # assert pytest.raises(RuntimeError, match="not valid JSON")

def test_anthropic_client_rejects_non_list_content(monkeypatch): ...
    # handler returns 200 {"content": "hello"}
    # assert pytest.raises(RuntimeError, match="content blocks")
```

- [ ] **Step 2: Write the failing endpoint test**

In `tests/test_answering.py`, near the other endpoint tests. Reuse `seeded` and the `api_client` fixture's override pattern, but replace the answer-model override inside the test (the fixture's `finally` clears all overrides):

```python
class ExplodingAnswerModel(FakeAnswerModel):
    def complete(self, *, system: str, user: str) -> str:
        raise RuntimeError("provider exploded at https://internal.example")

def test_ask_endpoint_provider_failure_returns_503(api_client, seeded):
    client, _, _ = api_client
    show, _ = seeded
    fastapi_app.dependency_overrides[get_answer_model] = lambda: ExplodingAnswerModel()
    response = client.post("/ask", json=ask_payload(show))
    assert response.status_code == 503
    assert response.json()["detail"] == "AI provider unavailable"
    assert "provider exploded" not in response.text
```

(`ask_payload(show)` defaults to the seeded grounded question at `NOW`, so the model is actually called.)

- [ ] **Step 3: Run the new tests to verify they fail**

Run: `uv run pytest tests/test_embeddings.py tests/test_answering.py -k "non_json or malformed_embedding or non_list_content or provider_failure" -xvs`
Expected: FAIL — `TypeError`/`JSONDecodeError` raised instead of `RuntimeError`; endpoint test gets 500 instead of 503. (Endpoint test skips without DB; client tests must fail for real.)

- [ ] **Step 4: Convert parse errors to `RuntimeError` in both clients**

`answering.py` `complete()`: wrap line 129 and change line 132:

```python
try:
    body: Any = response.json()
except ValueError as exc:
    raise RuntimeError("Claude response was not valid JSON") from exc
content = body.get("content") if isinstance(body, dict) else None
if not isinstance(content, list):
    raise RuntimeError("Claude response did not contain content blocks")
```

`embeddings.py` `_request()`: wrap line 140 the same way (`"Voyage response was not valid JSON"`), and change both `raise TypeError("Voyage response contained a malformed embedding")` (lines 150, 158) to `RuntimeError` with the same message. HTTP status errors already raise `RuntimeError` in both clients (lines 126–127 / 137–138) — do not touch.

- [ ] **Step 5: Map `RuntimeError` to 503 in `ask()`**

In `api.py`, add an except clause in `ask()` (before the `ValueError` clause):

```python
except RuntimeError as exc:
    raise HTTPException(status_code=503, detail="AI provider unavailable") from exc
```

Do not include `str(exc)` in the detail. `ShowNotFoundError`/`EpisodeNotFoundError` (404) and input `ValueError` (422) clauses stay as they are.

- [ ] **Step 6: Run tests and checks**

Run: `uv run pytest tests/test_embeddings.py tests/test_answering.py -q` then `uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: all pass (endpoint test passes for real with DB up; skips without). Grep first that nothing else expects `TypeError` from these clients: `grep -rn TypeError apps/api/tests` — audit confirmed zero matches.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/embeddings.py apps/api/app/answering.py apps/api/app/api.py apps/api/tests/test_embeddings.py apps/api/tests/test_answering.py
git commit -m "fix(api): map provider failures to 503 instead of 500/422"
```

---

### Task 2 (SUPERSEDED 2026-12-16 — do not implement): Rate-limit `POST /ask` per client IP

> Superseded by the auth design (`docs/superpowers/specs/2026-12-16-auth-design.md` §5, §6.3, §6.11) and its implementation plan (`docs/superpowers/plans/2026-12-16-authentication.md`). The guest tier there (persisted per-IP-per-day allowance, client IP resolved via the Cloudflare Tunnel topology) replaces this per-minute in-memory limiter. On conflict, the auth plan wins. Tasks 1 and 3 below are unaffected. The task body is kept for history only.

**Files:**
- Create: `apps/api/app/rate_limit.py`
- Modify: `apps/api/app/config.py` (Settings, lines 32–51)
- Modify: `apps/api/app/main.py` (middleware registration, lines 19–24)
- Modify: `.env.example`
- Test: `apps/api/tests/test_rate_limit.py` (create), `apps/api/tests/test_config.py` (extend)

**Interfaces:**
- Consumes: `Settings.from_env()` pattern and `monkeypatch.setenv` tests in `test_config.py`; `TestClient` from FastAPI.
- Produces:
  - `Settings.ask_rate_limit_per_minute: int` — env `ASK_RATE_LIMIT_PER_MINUTE`, default `20`, `<= 0` disables, non-numeric falls back to `20`.
  - `RateLimiter(limit_per_minute: int, *, clock: Callable[[], float] = time.monotonic)` with `allow(client_ip: str) -> tuple[bool, int]` returning `(allowed, retry_after_seconds)`; `retry_after_seconds` is `0` when allowed, `>= 1` when denied. When `limit_per_minute <= 0`, `allow` always returns `(True, 0)`.
  - `RateLimitMiddleware(app, *, limiter: RateLimiter)` — pure ASGI; only `scope["type"] == "http"`, `scope["path"] == "/ask"`, `scope["method"] == "POST"` are counted, keyed by `scope["client"][0]` (`"unknown"` if absent — `X-Forwarded-For` is never read). Denied → `429 {"detail": "rate limit exceeded"}` with header `Retry-After: <seconds>`.
  - Fixed window of 60 s: `window = int(now // 60)`; per-IP entry `(window, count)`; new window resets count; denied requests do not increment.

- [ ] **Step 1: Write the failing limiter unit tests**

Create `tests/test_rate_limit.py`. Limiter tests use a mutable fake clock (`now = [0.0]`, `clock=lambda: now[0]`):

```python
def test_limiter_allows_up_to_limit_then_denies_with_retry_after():
    # limit=2 at t=0.0: allow -> (True, 0), allow -> (True, 0), allow -> (False, 60)
    # at t=59.5: allow -> (False, 1)

def test_limiter_resets_at_window_boundary():
    # limit=1 at t=0.0 allowed; at t=60.0 allowed again

def test_limiter_tracks_ips_independently():
    # limit=1: ip-a denied on 2nd call, ip-b still allowed

def test_limiter_disabled_when_limit_non_positive():
    # limit=0 and limit=-5: 10 calls all (True, 0)
```

Middleware tests use a throwaway dummy app (no DB) with a frozen clock `lambda: 1000.0` (window [960, 1020), so denied `Retry-After` is exactly `"20"`):

```python
def _dummy_app(limiter):  # FastAPI app: POST /ask -> {"ok": True}, GET /shows -> []
def test_middleware_returns_429_after_limit():
    # limit=2 frozen clock: POST /ask x2 -> 200, x3 -> 429,
    # body {"detail": "rate limit exceeded"}, header Retry-After == "20"

def test_middleware_ignores_forwarded_for():
    # 3rd POST with header X-Forwarded-For: 1.2.3.4 (changed each time) still 429

def test_middleware_does_not_limit_other_routes_or_methods():
    # GET /shows x5 -> all 200; OPTIONS /ask -> not 429 (405 from dummy is fine)
```

- [ ] **Step 2: Write the failing config tests**

Append to `tests/test_config.py` following `test_settings_read_environment`:

```python
@pytest.mark.parametrize(("value", "expected"), [("5", 5), ("0", 0), ("-3", -3), ("abc", 20)])
def test_settings_read_ask_rate_limit(monkeypatch, value, expected):
    monkeypatch.setenv("ASK_RATE_LIMIT_PER_MINUTE", value)
    assert Settings.from_env().ask_rate_limit_per_minute == expected

def test_settings_ask_rate_limit_defaults_to_20(monkeypatch):
    monkeypatch.delenv("ASK_RATE_LIMIT_PER_MINUTE", raising=False)
    assert Settings.from_env().ask_rate_limit_per_minute == 20
```

- [ ] **Step 3: Run the new tests to verify they fail**

Run: `uv run pytest tests/test_rate_limit.py tests/test_config.py -x`
Expected: FAIL — `ModuleNotFoundError: app.rate_limit`; `Settings` has no `ask_rate_limit_per_minute`.

- [ ] **Step 4: Implement `app/rate_limit.py`**

```python
"""Per-IP fixed-window rate limit for POST /ask (the paid-provider endpoint)."""

import math
import time
from collections.abc import Callable
from typing import Any

from starlette.responses import JSONResponse


class RateLimiter:
    def __init__(self, limit_per_minute: int, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit_per_minute
        self._clock = clock
        self._entries: dict[str, tuple[int, int]] = {}

    def allow(self, client_ip: str) -> tuple[bool, int]:
        # fixed-window logic per Interfaces; disabled when self._limit <= 0
        ...


class RateLimitMiddleware:
    def __init__(self, app: Any, *, limiter: RateLimiter) -> None:
        self._app = app
        self._limiter = limiter

    async def __call__(self, scope, receive, send) -> None:
        # annotate scope/receive/send for mypy (disallow_untyped_defs is on):
        # scope: MutableMapping[str, Any], receive/send: Callable[..., Any]
        # count only POST /ask; denied -> await JSONResponse(429, ...)(scope, receive, send)
```

Include the module-level comment: `# shortcut: in-process counters assume one API process; effective limit multiplies per worker if scaled.` No lock needed: ASGI middleware runs on the event loop. Stale per-IP entries are overwritten when the IP's next window arrives; do not add background cleanup.

- [ ] **Step 5: Add the Settings field and wire the middleware**

`config.py`: add field after `fake_providers` (frozen dataclass, defaulted fields come last):

```python
ask_rate_limit_per_minute: int = 20
```

In `from_env()`, parse before constructing (exact behaviour from Global Constraints):

```python
try:
    rate_limit = int(os.getenv("ASK_RATE_LIMIT_PER_MINUTE", "20"))
except ValueError:
    rate_limit = 20
```

and pass `ask_rate_limit_per_minute=rate_limit`.

`main.py`: register the limiter **before** the CORS block (Starlette executes the last-added middleware outermost; CORS must stay outermost so 429 responses still carry CORS headers):

```python
app.add_middleware(
    RateLimitMiddleware,
    limiter=RateLimiter(get_settings().ask_rate_limit_per_minute),
)
```

`.env.example`: add with comment:

```
# Max POST /ask requests per client IP per minute (paid endpoints); 0 disables.
ASK_RATE_LIMIT_PER_MINUTE=20
```

- [ ] **Step 6: Run tests and checks**

Run: `uv run pytest tests/test_rate_limit.py tests/test_config.py tests/test_health.py -q` then `uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: all pass. (`test_health.py` proves the real app still imports and serves with the middleware registered.)

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/rate_limit.py apps/api/app/config.py apps/api/app/main.py .env.example apps/api/tests/test_rate_limit.py apps/api/tests/test_config.py
git commit -m "feat(api): rate-limit POST /ask per client IP"
```

---

### Task 3: Bind the Postgres port to localhost only

**Files:**
- Modify: `docker-compose.yml` (line 9)

**Interfaces:**
- Consumes: nothing.
- Produces: host-published Postgres port reachable only via `127.0.0.1`. Breaking change, intended: direct connections from other hosts to `<host>:5432` stop working. API on the same host (default `POSTGRES_HOST=localhost`) and compose-network service traffic (`db:5432`) are unaffected.

- [ ] **Step 1: Capture the before-state**

Run (repo root): `docker compose config`
Expected (before): the `db` service `ports` entry has `published: "5432"` and no `host_ip` — i.e. bound on all interfaces. (If Docker is unavailable in the execution environment, use `python3 -c` with `yaml.safe_load` on `docker-compose.yml` and print the ports entry instead.)

- [ ] **Step 2: Make the one-line change**

```yaml
    ports:
      - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
```

Nothing else in the file changes (healthcheck, volume, env stay identical).

- [ ] **Step 3: Verify the after-state**

Run: `docker compose config`
Expected (after): ports entry shows `host_ip: 127.0.0.1` with the same published port. Then, if the DB stack is running: `docker compose up -d db` (recreates with the new bind) and confirm the API still connects from this host — `curl -s localhost:8000/health` returns `{"status":"ok","db":"ok"}`, or `uv run pytest tests/test_health.py -q` from `apps/api` still passes.

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "chore(db): bind Postgres port to localhost only"
```

---

## Self-Review Notes

- Coverage: finding 1 → auth plan guest tier (Task 2 here superseded 2026-12-16, see its note); finding 2 → Task 3; finding 3 → Task 1. Out of scope by design: DB-down 500s on other endpoints, uvicorn `--host` defaults in docs (spend caps apply regardless of bind).
- Type consistency: `RateLimiter.allow -> tuple[bool, int]` everywhere; `Settings.ask_rate_limit_per_minute: int` name identical in config, tests, and `main.py` wiring; middleware kwarg is `limiter=` in both definition and registration.
- Proportion: implementation is ~120 lines plus tests; bodies are shown only where the algorithm (fixed-window counting, error conversion points) is not determined by the tests.
