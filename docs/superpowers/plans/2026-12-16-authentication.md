# Authentication Implementation Plan

> **Status:** implemented 2026-12-16 in commit `37002cd` (squashed from 16 per-task commits; checkboxes below frozen as written, not retro-ticked). See `docs/superpowers/README.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guests ask immediately under a small per-IP daily allowance; when it runs out they sign in with Google (one click, no passwords) for a larger per-account allowance — with per-identity and global daily caps enforced in `POST /ask` before any paid provider call.

**Architecture:** Hand-rolled Google OAuth (authorization-code flow) on the existing `httpx` stack in a new `app/auth.py`; server-side DB sessions with opaque hashed tokens; persisted usage counters (`ask_usage`, atomic upsert) in a new `app/usage.py`; `POST /ask` gains identity resolution + allowance enforcement returning reasoned 429s; the web app adds a sign-in button, sign-out, and limit prompts. No new dependencies, no passwords, no payments (later).

**Tech Stack:** Python 3.13, FastAPI/Starlette, SQLAlchemy 2 sync + Alembic, Postgres, httpx; TanStack Start/React web. API commands run from `apps/api` via `uv run`.

**Spec:** `docs/superpowers/specs/2026-12-16-auth-design.md` (approved 2026-12-16). Executors read both.

## Global Constraints

- Spoiler invariant (`AGENTS.md`) untouched: no changes to retrieval, chunker, cutoff SQL, or prompts.
- No new dependencies. Google OAuth is hand-rolled on `httpx`; passwords are never stored (there are no passwords at all).
- Allowance defaults (env-tunable, `0` disables that tier): `GUEST_DAILY_ASKS=5`, `USER_DAILY_ASKS=50`, `GLOBAL_DAILY_ASKS=2000`, `SESSION_TTL_DAYS=30`. Non-numeric env values fall back to the default.
- Every accepted `/ask` counts, including insufficient-context answers. Enforcement happens before any provider call; a denied ask makes zero provider calls.
- Session cookie (name pinned: `wgo_session`): `HttpOnly`, `SameSite=None`, `Secure`, `Path=/`, `Max-Age` = TTL; only its SHA-256 hash is stored. OAuth `state`: random, single-use, 10-minute expiry, hash at rest.
- `GOOGLE_REDIRECT_URI` is always the configured env value, never derived from the request Host. Default: `http://localhost:8000/auth/google/callback`.
- Client-IP trust (design §6.11): `CF-Connecting-IP` / `X-Forwarded-For` are honoured only when the direct peer is in `TRUSTED_PROXY_IPS` (default `127.0.0.1`). Deployment invariant: the Cloudflare Tunnel is the sole ingress; if origin ports are ever published directly, this trust must be revisited.
- CORS: `allow_credentials=True` with the existing single exact `WEB_ORIGIN` only. CSRF mechanism pinned: Origin check (`require_trusted_origin`) on `POST /ask` and `POST /auth/logout`.
- This plan supersedes Task 2 of `docs/superpowers/plans/2026-12-16-audit-must-fix.md` (marked there). Do not implement `ASK_RATE_LIMIT_PER_MINUTE` or any in-memory limiter.
- Verification order (`AGENTS.md`): lint → typecheck → test. API: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`. Web (repo root): `pnpm --filter web lint`, `pnpm --filter web typecheck`, `pnpm --filter web test`. DB-backed tests skip when Postgres is down (known baseline: 42 skipped) — run `docker compose up -d db` + `uv run alembic upgrade head` (from `apps/api`) for full passes where a step says DB-gated.
- One commit per task, messages pinned in each task's final step.

## Review Focus

- **Forged proxy headers:** a guest sends fake `CF-Connecting-IP` / `X-Forwarded-For` values from an untrusted peer expecting a fresh allowance each time. Expected (Tasks 3, 5): headers ignored unless the peer is trusted; with a trusted peer the Cloudflare header wins.
- **Banned user with a live session:** a disabled account's browser still holds a valid session cookie. Expected (Task 5): `/ask` → 429 `account_disabled` with zero provider calls, while `/auth/me` still reports signed-in (Task 4).
- **OAuth callback abuse:** replayed, expired, or mismatched `state`, or Google's token endpoint returning 500. Expected (Task 4): no session created, no cookie set, redirect to `?auth_error=sign_in_failed`.
- **Cap-boundary races:** concurrent asks at count = limit−1 must not both pass. Expected (Task 3): single atomic upsert per counter; allowed iff the returned count ≤ limit.
- **Google unconfigured in production:** env vars missing, so sign-in silently doesn't exist. Expected (Task 4): `/auth/me` reports `sign_in_available: false`, login/callback 404, guest asking unaffected; startup logs a guest-only warning.

## File Structure

- Modify: `apps/api/app/models.py` — `User`, `AuthSession`, `OAuthState`, `AskUsage` models.
- Create: `apps/api/alembic/versions/0003_auth_usage.py` — migration for the four tables.
- Modify: `apps/api/app/config.py` — allowance/Google/session/trusted-proxy settings.
- Create: `apps/api/app/usage.py` — client-IP resolution, UTC-day helpers, atomic counters, `LimitDecision`.
- Create: `apps/api/app/auth.py` — Google OAuth client, session/state helpers, identity resolution, Origin check, auth router.
- Modify: `apps/api/app/api.py` — `/ask` enforcement (identity → disabled → counters → 429 reasons).
- Modify: `apps/api/app/main.py` — CORS credentials, include auth router, guest-only startup warning.
- Modify: `apps/web/src/lib/api.ts` — `MeResponse`, `fetchMe`, `logout`, `GOOGLE_LOGIN_URL`, `ApiError.reason`, credentials on calls.
- Modify: `apps/web/src/routes/index.tsx` — sign-in/out UI, limit prompts, `auth_error` banner.
- Modify: `.env.example`, `apps/api/README.md`, `docs/Codemap.md`, `AGENTS.md` — config + setup docs.
- Test: `apps/api/tests/test_models.py`, `test_config.py`, `test_answering.py` (extend); `test_usage.py`, `test_auth.py` (create); `apps/web/src/lib/api.test.ts` (extend).

---

### Task 1: Users, sessions, OAuth states, usage schema

**Files:**
- Modify: `apps/api/app/models.py`
- Create: `apps/api/alembic/versions/0003_auth_usage.py`
- Test: `apps/api/tests/test_models.py` (extend)

**Interfaces:**
- Consumes: existing model patterns in `models.py` (BigInteger PKs, `server_default=func.now()`, named constraints); current head revision `0002_initial_schema`.
- Produces:
  - `User` (`users`): `id`, `google_sub: str` unique (`uq_users_google_sub`), `email: str | None`, `display_name: str | None`, `created_at`, `disabled_at: datetime | None`; relationship `sessions` cascade all/delete-orphan.
  - `AuthSession` (`sessions`): `id`, `user_id` FK→`users.id` CASCADE indexed, `token_hash: str` unique indexed, `created_at`, `expires_at` (timezone-aware).
  - `OAuthState` (`oauth_states`): `state_hash: str` (64) primary key, `expires_at`.
  - `AskUsage` (`ask_usage`): composite PK (`identity_kind: str`, `identity_key: str`, `day: Date`), `count: int` with check `count >= 0`.

- [ ] **Step 1: Write the failing model tests**

Append to `tests/test_models.py` following the existing metadata-test style:

```python
def test_auth_tables_are_registered():
    assert {"users", "sessions", "oauth_states", "ask_usage"} <= set(Base.metadata.tables)

def test_user_google_sub_is_unique_identity_key():
    # users.google_sub unique constraint named "uq_users_google_sub" exists

def test_ask_usage_key_is_kind_key_day():
    # primary-key columns of ask_usage == ["identity_kind", "identity_key", "day"]
    # and a check constraint enforces count >= 0
```

Update `test_expected_tables_are_registered` to the full nine-table set.

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_models.py -x -q`
Expected: FAIL — new tables missing.

- [ ] **Step 3: Add the models**

Append the four models to `models.py` per Interfaces (timezone-aware `DateTime(timezone=True)` like `Show.created_at`; `Date` import from `sqlalchemy`). Add `sessions` relationship on `User` with `back_populates`/`cascade="all, delete-orphan"`; `AuthSession.user` relationship back. Nothing else in the file changes.

- [ ] **Step 4: Generate and fix the migration**

Run: `uv run alembic revision --autogenerate -m "auth users sessions usage"` (from `apps/api`); rename the generated file to `0003_auth_usage.py` and set `revision = "0003_auth_usage"`, `down_revision = "0002_initial_schema"`. Inspect the generated `create_table` calls against Interfaces (constraint/index names above); hand-fix names if autogenerate differs. Downgrade drops the four tables in reverse order. If Postgres is reachable, also run `uv run alembic upgrade head` to prove it applies.

- [ ] **Step 5: Run tests and checks**

Run: `uv run pytest tests/test_models.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: PASS (model tests are offline).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/models.py apps/api/alembic/versions/0003_auth_usage.py apps/api/tests/test_models.py
git commit -m "feat(db): users, sessions, oauth states and ask usage schema"
```

---

### Task 2: Auth and allowance settings

**Files:**
- Modify: `apps/api/app/config.py` (Settings lines 32–51)
- Modify: `.env.example`
- Test: `apps/api/tests/test_config.py` (extend)

**Interfaces:**
- Consumes: `Settings.from_env()` + `monkeypatch.setenv` + `config.get_settings.cache_clear()` patterns in `test_config.py`.
- Produces on `Settings` (all with defaults, so existing constructions keep working): `guest_daily_asks: int = 5`, `user_daily_asks: int = 50`, `global_daily_asks: int = 2000`, `google_client_id: str = ""`, `google_client_secret: str = ""`, `google_redirect_uri: str = "http://localhost:8000/auth/google/callback"`, `session_ttl_days: int = 30`, `trusted_proxy_ips: tuple[str, ...] = ("127.0.0.1",)`; property `google_configured -> bool` (both id and secret non-empty after strip). Env names: `GUEST_DAILY_ASKS`, `USER_DAILY_ASKS`, `GLOBAL_DAILY_ASKS`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `SESSION_TTL_DAYS`, `TRUSTED_PROXY_IPS` (comma-separated, stripped, empties dropped; present-but-empty/whitespace → empty tuple). Int parsing: `ValueError` → default.

- [ ] **Step 1: Write the failing config tests**

Append following `test_settings_read_environment`:

```python
@pytest.mark.parametrize(("env", "field", "expected"), [
    ("GUEST_DAILY_ASKS", "guest_daily_asks", 3),
    ("USER_DAILY_ASKS", "user_daily_asks", 0),
    ("GLOBAL_DAILY_ASKS", "global_daily_asks", 2000),
    ("SESSION_TTL_DAYS", "session_ttl_days", 7),
])
def test_settings_read_auth_ints(monkeypatch, env, field, expected): ...

@pytest.mark.parametrize(("env", "field", "default"), [
    ("GUEST_DAILY_ASKS", "guest_daily_asks", 5),
    ("SESSION_TTL_DAYS", "session_ttl_days", 30),
])
def test_settings_auth_ints_fall_back_on_garbage(monkeypatch, env, field, default):
    # env="abc" -> default

def test_settings_defaults_auth(monkeypatch):
    # all envs delenv'd: 5 / 50 / 2000 / 30, google strings "", redirect default above,
    # trusted_proxy_ips == ("127.0.0.1",), google_configured is False

def test_settings_google_configured(monkeypatch):
    # id+secret set (with surrounding spaces) -> True; only id -> False

def test_settings_trusted_proxy_ips_parsing(monkeypatch):
    # TRUSTED_PROXY_IPS="10.0.0.1, 172.18.0.1" -> ("10.0.0.1", "172.18.0.1"); "" -> ()
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_config.py -x -q`
Expected: FAIL — no such `Settings` fields.

- [ ] **Step 3: Implement**

In `config.py`: add a module-level `_env_int(name: str, default: int) -> int` helper (try/except `ValueError` → default) and the fields above after `fake_providers`; extend `from_env()` to populate them (strings stripped). `trusted_proxy_ips` parse: `tuple(p.strip() for p in os.getenv("TRUSTED_PROXY_IPS", "127.0.0.1").split(",") if p.strip())`.

`.env.example`: append a commented block with every new variable and its default (mirror the existing comment style; note “unsafe `GLOBAL_DAILY_ASKS=0` when public”).

- [ ] **Step 4: Run tests and checks**

Run: `uv run pytest tests/test_config.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/config.py .env.example apps/api/tests/test_config.py
git commit -m "feat(api): auth and allowance settings"
```

---

### Task 3: Client-IP resolution and persisted daily counters

**Files:**
- Create: `apps/api/app/usage.py`
- Test: `apps/api/tests/test_usage.py` (create)

**Interfaces:**
- Consumes: `AskUsage` model (Task 1); `Session` from callers.
- Produces in `app/usage.py`:
  - `resolve_client_ip(peer_ip: str | None, headers: Mapping[str, str], trusted_proxies: Collection[str]) -> str` — header keys matched case-insensitively. Algorithm: if stripped peer ∈ trusted: return non-empty `cf-connecting-ip` if present; else walk `x-forwarded-for` right-to-left returning the first hop not in trusted (all trusted → leftmost hop); else peer. If peer untrusted: peer. Empty peer → `"unknown"`.
  - `utc_today(now: datetime) -> date` — `now` tz-aware; converts to UTC date.
  - `seconds_until_midnight(now: datetime) -> int` — ceiling of seconds to next UTC midnight, minimum 1.
  - `@dataclass(frozen=True) class LimitDecision: allowed: bool; reason: str | None; retry_after_seconds: int` (`reason`/`retry_after_seconds` are `None`/`0` when allowed).
  - `check_and_record(session: Session, *, identity_kind: str, identity_key: str, identity_limit: int, global_limit: int, now: datetime) -> LimitDecision` — does **not** commit (caller commits). Sequence: if `global_limit > 0`, atomically increment (`"global"`, `"all"`, day); new count > limit → denied `global_limit`. Then if `identity_limit > 0`, atomically increment identity; new count > limit → denied (`"user_limit"` if kind is `"user"` else `"guest_limit"`). Denied `retry_after_seconds = seconds_until_midnight(now)`. Increment is one statement: Postgres `insert(AskUsage).on_conflict_do_update(index_elements=["identity_kind", "identity_key", "day"], set_={"count": AskUsage.count + 1}).returning(AskUsage.count)`, flushed.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_usage.py`. Offline (pure) tests:

```python
def test_untrusted_peer_headers_are_ignored():
    # peer "198.51.100.9", trusted {"127.0.0.1"}, CF + XFF headers set -> "198.51.100.9"

def test_trusted_peer_cf_header_wins():
    # peer "127.0.0.1" trusted, cf-connecting-ip "203.0.113.7" -> "203.0.113.7"

def test_trusted_peer_xff_walks_past_trusted_hops():
    # peer "10.0.0.9", trusted {"10.0.0.9", "2.2.2.2"}, XFF "1.1.1.1, 2.2.2.2" -> "1.1.1.1"
    # XFF "10.0.0.9, 2.2.2.2" (all trusted) -> "10.0.0.9"

def test_unknown_peer_fallback():
    # peer None, no headers -> "unknown"

@pytest.mark.parametrize(("now", "expected"), [
    (datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc), 86400),
    (datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc), 43200),
    (datetime(2026, 1, 1, 23, 59, 59, tzinfo=timezone.utc), 1),
])
def test_seconds_until_midnight(now, expected): ...
```

DB-gated tests (follow the repo pattern: `session` fixture that `pytest.skip`s when `ping_db()` is false; clean up created `AskUsage` rows by unique test keys):

```python
def test_check_and_record_increments_then_denies_at_limit():
    # identity_limit=2: calls 1,2 allowed (counts 1,2), call 3 denied reason guest_limit, retry>=1

def test_check_and_record_global_checked_first():
    # global_limit=1, identity_limit=50: 1st allowed, 2nd (different identity) denied global_limit

def test_check_and_record_zero_limit_disables_tier():
    # identity_limit=0, global_limit=0: repeated calls allowed, no rows created

def test_check_and_record_user_reason():
    # identity_kind="user" over limit -> reason "user_limit"
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_usage.py -x -q`
Expected: FAIL — `ModuleNotFoundError: app.usage`.

- [ ] **Step 3: Implement `app/usage.py`**

Per Interfaces. Imports: `datetime/timezone`, `sqlalchemy.dialects.postgresql.insert`, `Session`. `_increment` helper does the upsert + `session.flush()` and returns the count. `resolve_client_ip` lower-cases header keys into a dict first.

- [ ] **Step 4: Run tests and checks**

Run: `uv run pytest tests/test_usage.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: PASS (counter tests real-pass with DB up; skip without).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/usage.py apps/api/tests/test_usage.py
git commit -m "feat(api): persisted daily usage counters and client-IP resolution"
```

---

### Task 4: Google OAuth client, sessions, and auth routes

**Files:**
- Create: `apps/api/app/auth.py`
- Modify: `apps/api/app/main.py` (include router; guest-only warning)
- Test: `apps/api/tests/test_auth.py` (create)

**Interfaces:**
- Consumes: `User`, `AuthSession`, `OAuthState` (Task 1); `Settings` fields incl. `google_configured` (Task 2); `get_db` (`app/db.py`); `httpx.MockTransport` test pattern from `test_embeddings.py`.
- Produces in `app/auth.py`:
  - Constants: `COOKIE_NAME = "wgo_session"`, `GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"`, `GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"`, `GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"`.
  - `@dataclass(frozen=True) class GoogleProfile: sub: str; email: str | None; name: str | None`.
  - `class GoogleOAuthClient`: `__init__(self, *, client_id: str, client_secret: str, redirect_uri: str, timeout: float = 30.0, transport: httpx.BaseTransport | None = None)`; `authorization_url(self, state: str) -> str` (params: `client_id`, `redirect_uri`, `response_type=code`, `scope="openid email profile"`, `state`); `exchange_code(self, code: str) -> str` (form POST `grant_type=authorization_code, code, client_id, client_secret, redirect_uri`; returns `access_token`); `fetch_profile(self, access_token: str) -> GoogleProfile` (Bearer GET userinfo; missing/empty `sub` → `RuntimeError`); `close(self)`. All HTTP/parse failures raise `RuntimeError` (matching the provider-client contract in must-fix Task 1).
  - `get_google_client() -> Iterator[GoogleOAuthClient | None]` — yields `None` when `not get_settings().google_configured`; otherwise yields a client and closes it in `finally` (mirror `get_embedder`).
  - `hash_token(token: str) -> str` — SHA-256 hexdigest.
  - `create_session(session, user_id: int, *, now: datetime, ttl_days: int) -> str` — raw token via `secrets.token_urlsafe(32)`; inserts `AuthSession` (hash, `expires_at = now + ttl`), flushes, returns raw token.
  - `get_session_user(session, token: str | None, *, now: datetime) -> User | None` — hash lookup joined to user; expired row deleted + `None`.
  - `delete_session(session, token: str | None) -> None` — delete by hash if present (flush).
  - `create_oauth_state(session, *, now: datetime) -> str` / `consume_oauth_state(session, state: str, *, now: datetime) -> bool` — store hash with 10-min expiry; consume deletes the row and returns `True` iff it existed unexpired.
  - `@dataclass(frozen=True) class Identity: kind: str; key: str; user: User | None` and `resolve_identity(session, cookie_token: str | None, client_ip: str, *, now: datetime) -> Identity` — user (even if disabled) → `("user", str(user.id), user)`; else `("guest_ip", client_ip, None)`.
  - `require_trusted_origin(request: Request) -> None` — raises `HTTPException(403, "forbidden origin")` when an `Origin` header is present and differs from `get_settings().web_origin` (compare with trailing `/` stripped).
  - `router` (`APIRouter(prefix="/auth")`):
    - `GET /google/login` — client `None` → 404 `"sign-in not configured"`; else create state, commit, `RedirectResponse(authorization_url(state), 302)`.
    - `GET /google/callback?code&state` — any failure (client `None`, missing params, `consume_oauth_state` false, `RuntimeError` from exchange/profile) → `RedirectResponse(f"{web_origin}/?auth_error=sign_in_failed", 302)`. Success: upsert `User` by `google_sub` (create, or update `email`/`display_name` when profile values non-None and different); delete any pre-existing session row for the request's current cookie (rotation); `create_session`; commit; redirect `f"{web_origin}/"` with cookie set (`httponly=True, secure=True, samesite="none", path="/", max_age=ttl_days*86400`).
    - `POST /logout` — `Depends(require_trusted_origin)`; delete session for cookie, commit, `Response(status_code=204)` with cookie deleted (`delete_cookie` same attrs).
    - `GET /me` → `MeResponse{signed_in: bool, sign_in_available: bool, email: str | None, display_name: str | None}` (always all fields; signed-in reflects a valid session even for disabled users).
  - Routes read the cookie via `Cookie(default=None, alias=COOKIE_NAME)`. Handlers do not commit except where stated (login state, callback, logout commit once).

- [ ] **Step 1: Write the failing client tests (offline)**

Create `tests/test_auth.py`. Client tests follow the `test_embeddings.py` MockTransport pattern (handler branches on `request.url.path`); construct `GoogleOAuthClient(client_id="cid", client_secret="secret", redirect_uri="http://localhost:8000/auth/google/callback", transport=httpx.MockTransport(handler))`:

```python
def test_authorization_url_params():
    # parse_qs of urlparse(url).query: client_id, redirect_uri exact,
    # response_type == ["code"], scope == ["openid email profile"], state passthrough

def test_exchange_code_posts_form_and_returns_token():
    # handler asserts form grant_type/code/redirect_uri; returns {"access_token": "tok123"}

def test_fetch_profile_maps_userinfo():
    # handler returns {"sub": "g-123", "email": "ada@example.com", "name": "Ada"}
    # -> GoogleProfile("g-123", "ada@example.com", "Ada"); Authorization header "Bearer tok123"

def test_fetch_profile_missing_sub_raises_runtime_error(): ...

def test_exchange_code_http_error_raises_runtime_error():
    # token endpoint 500 -> RuntimeError
```

- [ ] **Step 2: Write the failing route tests (DB-gated)**

Same file; `db_session` fixture copied from `test_answering.py:41-46` pattern (skip when `ping_db()` false), plus cleanup of created users. Override the client with `fastapi_app.dependency_overrides[get_google_client] = lambda: client` (clear in `finally`, mirror `api_client`). Pass cookies manually via `Cookie` header (don't rely on the TestClient jar with `Secure` cookies):

```python
def test_me_signed_out_when_google_unconfigured():
    # override -> None: GET /auth/me == {"signed_in": False, "sign_in_available": False, "email": None, "display_name": None}
    # GET /auth/google/login -> 404

def test_login_redirects_and_stores_state():
    # GET /auth/google/login follow_redirects=False -> 302, Location accounts.google.com..., state param present;
    # OAuthState row with hash_token(state) exists

def test_callback_creates_user_session_and_cookie():
    # seed state via create_oauth_state + commit; GET callback?code=x&state=<raw> -> 302 to web_origin + "/"
    # Set-Cookie contains wgo_session=, HttpOnly, SameSite=None, Secure
    # users row google_sub == "g-123"; sessions.token_hash == hash_token(raw_cookie_value) and != raw
    # replay same callback -> redirects with auth_error=sign_in_failed, session count unchanged

def test_callback_bad_state_redirects_auth_error_without_cookie():
    # unknown state -> Location contains auth_error=sign_in_failed; no Set-Cookie session; no user row

def test_logout_requires_trusted_origin_and_deletes_session():
    # seed user+session via helpers; POST /auth/logout Cookie + Origin evil -> 403, session intact
    # same with Origin == web_origin -> 204, get_session_user(...) is None afterwards

def test_me_signed_in_includes_profile_even_when_disabled():
    # user with disabled_at set + valid session -> signed_in True with email/display_name
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/test_auth.py -x -q`
Expected: FAIL — `ModuleNotFoundError: app.auth`.

- [ ] **Step 4: Implement `app/auth.py`**

Per Interfaces. `authorization_url` builds query with `urllib.parse.urlencode`. Token exchange: `self._client.post(GOOGLE_TOKEN_URL, data={...})`, non-2xx via `raise_for_status`, wrap `httpx.HTTPError` and JSON `ValueError` into `RuntimeError` (same shape as must-fix Task 1 client conversions). Userinfo: GET with `Authorization: Bearer …`; `sub` must be non-empty str else `RuntimeError("Google userinfo missing sub")`.

- [ ] **Step 5: Wire `main.py`**

Add `allow_credentials=True` to the existing `CORSMiddleware` call (keep the single exact origin). `app.include_router(auth_router)`. Next to the existing `fake_providers` startup warning, add: if not `get_settings().google_configured`, log at INFO `"Google sign-in not configured; guest-only mode"`.

- [ ] **Step 6: Run tests and checks**

Run: `uv run pytest tests/test_auth.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: PASS (route tests real-pass with DB up).

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/auth.py apps/api/app/main.py apps/api/tests/test_auth.py
git commit -m "feat(api): Google sign-in, sessions and auth routes"
```

---

### Task 5: Enforce daily allowances on `POST /ask`

**Files:**
- Modify: `apps/api/app/api.py` (`ask`, lines 111–135)
- Modify: `apps/api/app/main.py` (only if CORS credentials not already done in Task 4 — it is; no change expected)
- Test: `apps/api/tests/test_answering.py` (extend endpoint section)

**Interfaces:**
- Consumes: `resolve_identity`, `require_trusted_origin`, `COOKIE_NAME` (Task 4); `resolve_client_ip`, `check_and_record`, `seconds_until_midnight`, `LimitDecision` (Task 3); `Settings.guest_daily_asks/user_daily_asks/global_daily_asks/trusted_proxy_ips` (Task 2); existing `api_client`/`seeded`/`ask_payload` fixtures.
- Produces: `POST /ask` behaviour — before `answer_question`: Origin check (403) → identity resolution → disabled check → `check_and_record` → `session.commit()` (persists increments whether allowed or denied) → denied returns `JSONResponse(429, {"detail": …, "reason": …}, headers={"Retry-After": …})`. Detail strings pinned: `guest_limit` → `"today's free questions are used up"`, `user_limit` → `"daily limit reached"`, `global_limit` → `"today's questions are used up"`, `account_disabled` → `"this account is disabled"`. Handler return annotation becomes `AskResponse | JSONResponse`. Enforcement intentionally precedes show/episode validation (a 404 ask counts; document in code comment one line). `ask()` gains params `http_request: Request` and `session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME)`; settings read via `get_settings()` per request.

- [ ] **Step 1: Neutralise limits in the existing endpoint fixture**

In `tests/test_answering.py`, extend the `api_client` fixture (lines 482–492) following the `fake_providers_env` pattern in `test_config.py:50-56`: `monkeypatch.setenv` `GUEST_DAILY_ASKS`/`USER_DAILY_ASKS`/`GLOBAL_DAILY_ASKS` to `"0"`, `config.get_settings.cache_clear()` on setup and teardown. (Existing endpoint tests share one guest IP across the day; without this they'd start colliding at the 5/day guest cap.) `api_client` currently takes no `monkeypatch` — add the parameter.

- [ ] **Step 2: Write the failing enforcement tests**

New tests in the endpoint section reuse `seeded` + a per-test env override (set the one limit env to `"1"`, `cache_clear()`, restore in `finally` — same pattern). Seed `AskUsage` rows directly for the current UTC day (`utc_today(datetime.now(timezone.utc))` from `app.usage`); clean up rows in a `finally` by deleting the seeded identities.

```python
def test_ask_guest_over_daily_limit_returns_429_without_model_call():
    # seed guest_ip/testclient count=1, GUEST_DAILY_ASKS=1
    # POST /ask (ask_payload) -> 429, body reason == "guest_limit", model.calls == []
    # Retry-After header present and >= 1

def test_ask_forged_cf_header_ignored_for_untrusted_peer():
    # same seed; POST with CF-Connecting-IP 203.0.113.7 header (peer testclient untrusted by default)
    # -> still 429 guest_limit (key remains testclient)
    # companion: TRUSTED_PROXY_IPS=testclient + seeded count for 203.0.113.7 -> 429; different CF ip -> 200 path

def test_ask_user_over_daily_limit_returns_429():
    # create user+session (app.auth helpers), seed user count=1, USER_DAILY_ASKS=1, Cookie header
    # -> 429 reason "user_limit"; second user (fresh session) still passes

def test_ask_global_limit_returns_429_for_new_identity():
    # seed ("global","all",today)=1, GLOBAL_DAILY_ASKS=1 -> 429 reason "global_limit"

def test_ask_disabled_account_returns_429_without_model_call():
    # user disabled_at set + valid session cookie -> 429 reason "account_disabled", model.calls == []

def test_ask_insufficient_context_still_counts():
    # GUEST_DAILY_ASKS=1: first ask at timestamp_sec=10 -> 200 insufficient; second ask -> 429 guest_limit

def test_ask_success_increments_guest_counter():
    # fresh guest: one grounded ask -> ask_usage guest_ip/testclient/today count == 1 afterwards
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/test_answering.py -k "guest_over or forged_cf or user_over or global_limit or disabled_account or insufficient_context_still or increments_guest" -xvs`
Expected: FAIL (all skip without DB; within DB runs they fail with 200s instead of 429).

- [ ] **Step 4: Implement enforcement in `ask()`**

Per Interfaces, inserted at the top of `ask()` before the existing `try`. Imports: `datetime, timezone` (stdlib `datetime.UTC` also fine — pick `timezone.utc`, codebase style), `Request`, `Cookie`, `JSONResponse`, `app.auth` (`COOKIE_NAME, require_trusted_origin, resolve_identity`), `app.usage` (`check_and_record, resolve_client_ip, seconds_until_midnight`). Limit-detail map as a module constant in `api.py`. Disabled check before counters (no increment). Commit after `check_and_record` in both outcomes.

- [ ] **Step 5: Run tests and checks**

Run: `uv run pytest tests/test_answering.py tests/test_health.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Expected: PASS (DB-gated tests real-pass with DB up). `test_health.py::test_health_allows_web_origin` still passes with credentials enabled.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/api.py apps/api/tests/test_answering.py
git commit -m "feat(api): enforce daily ask allowances on POST /ask"
```

---

### Task 6: Web sign-in UI, sign-out, and limit prompts

**Files:**
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/routes/index.tsx`
- Test: `apps/web/src/lib/api.test.ts` (extend)

**Interfaces:**
- Consumes: `MeResponse` shape and 429 `{detail, reason}` body + `Retry-After` (Tasks 4–5); existing `ApiError`, `fetchImpl` injection pattern and `jsonResponse` helper in `api.test.ts`; `Home` component state patterns in `index.tsx` (health `useEffect`, `errorMessage()`).
- Produces:
  - `api.ts`: `interface MeResponse { signed_in: boolean; sign_in_available: boolean; email: string | null; display_name: string | null }`; `GOOGLE_LOGIN_URL = \`${API_URL}/auth/google/login\``; `ApiError` gains `readonly reason: string | null` (third constructor param, default `null`); error parsing extracts both `detail` and `reason`; `askQuestion` sends `credentials: 'include'`; `fetchMe(fetchImpl = fetch): Promise<MeResponse>` (GET `/auth/me`, credentials include, `throwIfNotOk`); `logout(fetchImpl = fetch): Promise<void>` (POST `/auth/logout`, credentials include).
  - `index.tsx`: `me` state (`MeResponse | null`, fetched in the mount effect alongside health; failure → `null`); `authError` state from `?auth_error=sign_in_failed`; `limitReason` state set from `ApiError.reason` in submit catch (cleared on submit); header block — signed-in: `<p data-testid="signed-in-as">` with display name/email + `<button data-testid="sign-out-button">Sign out</button>` calling `logout()` then clearing signed-in fields; signed-out + `sign_in_available`: `<a data-testid="sign-in-link" href={GOOGLE_LOGIN_URL}>Sign in with Google</a>`; `auth_error` → `<p data-testid="auth-error" role="alert">Sign-in failed — please try again.</p>`; under the submit error, when `limitReason === 'guest_limit'` an additional `<a data-testid="sign-in-link-limit" href={GOOGLE_LOGIN_URL}>Sign in with Google</a>`. `errorMessage()` gains a 429 branch mapping reasons to copy: guest → `"Today's free questions are used up. Sign in for more questions."`, user → `"You've reached today's question limit — it resets at midnight."`, global → `"Today's questions are all used up — please come back tomorrow."`, disabled → `"This account is disabled."`, unknown → existing generic fallback.

- [ ] **Step 1: Write the failing api.ts tests**

Extend `apps/web/src/lib/api.test.ts` (existing `jsonResponse` helper, `vi.fn` fetch mocks):

```ts
it('askQuestion sends credentials and parses 429 reason', async () => {
  // mock 429 {"detail": "today's free questions are used up", "reason": "guest_limit"}
  // expect rejects toMatchObject({ status: 429, reason: 'guest_limit' })
  // success call init includes credentials: 'include'
})
it('fetchMe requests /auth/me with credentials', ...)
it('logout posts to /auth/logout with credentials', ...)
```

Update the existing `askQuestion` success assertion to include `credentials: 'include'` in the expected init object.

- [ ] **Step 2: Run to verify failure**

Run: `pnpm --filter web test src/lib/api.test.ts` (repo root)
Expected: FAIL — `fetchMe`/`logout`/`reason` missing.

- [ ] **Step 3: Implement `api.ts` changes**

Per Interfaces. Keep `errorDetail` name or rename freely; `ApiError` default `reason = null` keeps other call sites compiling.

- [ ] **Step 4: Implement the `index.tsx` UI**

Per Interfaces. Import `GOOGLE_LOGIN_URL, fetchMe, logout` and type `MeResponse`. Add state next to `health` state; extend the mount `useEffect`; add the header block above the form section; extend `errorMessage()`; set `limitReason` in the submit catch (and clear it with `setSubmitError(null)` at submit start). Sign-out handler: `await logout()` then set `me` to `{...me, signed_in: false, email: null, display_name: null}`; swallow errors (also clear local state in `finally` — pin: clear regardless).

- [ ] **Step 5: Run web checks**

Run (repo root): `pnpm --filter web lint && pnpm --filter web typecheck && pnpm --filter web test`
Expected: PASS. Guest flow unchanged: with Google unconfigured `/auth/me` returns `sign_in_available: false`, so no sign-in UI renders and the existing Playwright smoke assertions still hold (do not modify e2e).

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/lib/api.ts apps/web/src/routes/index.tsx apps/web/src/lib/api.test.ts
git commit -m "feat(web): Google sign-in button, sign-out and limit prompts"
```

---

### Task 7: Setup/deployment docs and final verification

**Files:**
- Modify: `apps/api/README.md`
- Modify: `docs/Codemap.md`
- Modify: `AGENTS.md`
- (`.env.example` already updated in Task 2)

**Interfaces:**
- Consumes: everything above; design §6.8/§6.11.
- Produces: runbook text an operator can follow without reading the design doc.

- [ ] **Step 1: Document in `apps/api/README.md`**

Add an “Auth (Google sign-in)” section: (1) create Google OAuth Web client; (2) authorized redirect URIs — `http://localhost:8000/auth/google/callback` (dev) and `https://<api-public-host>/auth/google/callback` (prod); (3) env vars `GOOGLE_CLIENT_ID/SECRET`, `GOOGLE_REDIRECT_URI` (must match registration exactly), allowances, `TRUSTED_PROXY_IPS`; (4) guest-only mode when unset; (5) disabling a user = set `users.disabled_at` in SQL; (6) behind Traefik: do **not** enable uvicorn's `--proxy-headers` (superseded — the app is the single proxy-trust layer; see spec §6.11 as corrected), list the Traefik/Docker peer IPs in `TRUSTED_PROXY_IPS`, and repeat the §6.11 invariant — `CF-Connecting-IP` is trusted only because the Cloudflare Tunnel is the sole ingress; if origin ports are ever published directly, remove that trust. Update the HTTP API list with the four `/auth/*` routes and 429 reasons.

- [ ] **Step 2: Update `docs/Codemap.md` and `AGENTS.md`**

Codemap: schema section gains `users/sessions/oauth_states/ask_usage`; layout gains `app/auth.py`, `app/usage.py`; retrieval/answer path notes `/ask` allowance enforcement. AGENTS.md: add one compact bullet (auth exists, where it lives, guest-first) in the API area — keep the file compact per its own rule.

- [ ] **Step 3: Final verification (full)**

Run API: `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` (from `apps/api`).
Run web: `pnpm --filter web lint && pnpm --filter web typecheck && pnpm --filter web test` (repo root).
If DB reachable also: `uv run alembic check` (from `apps/api`) shows no drift.
Expected: all pass; DB-backed tests real-pass with DB up (spot-check `tests/test_usage.py tests/test_auth.py` are not in the skipped count).

- [ ] **Step 4: Commit**

```bash
git add apps/api/README.md docs/Codemap.md AGENTS.md
git commit -m "docs: document Google sign-in setup and deployment trust"
```

---

## Self-Review Notes

- Spec coverage: guest instant ask (§6.1)→Tasks 3+5; Google flow (§6.1/§6.5)→Task 4; tables (§6.2)→Task 1; allowances/enforcement (§6.3)→Tasks 2, 3, 5; sessions/cookies/CORS/CSRF (§6.4)→Tasks 4, 5 (Origin check pinned); API surface (§6.6)→Tasks 4, 5; web UI (§6.7)→Task 6; owner setup (§6.8)→Task 7; failure modes (§6.9)→Tasks 4 (unconfigured/disabled-me), 5 (disabled-ask); security list (§6.10)→Tasks 4–5 tests; topology/IP trust (§6.11)→Tasks 3, 5, 7. Gaps: none known. Deliberate deviations within builder latitude: `/me` always returns all four fields; post-login redirect always web-origin `/` (no `return_to`); auth routes registered always but 404 when unconfigured (behaviourally identical to design §6.6).
- Step scan: every step names an exact test, signature, or command; bodies shown only for determined algorithms (client-IP walk, upsert sequence, counter order).
- Type consistency: `LimitDecision(allowed, reason, retry_after_seconds)`, `check_and_record(identity_kind, identity_key, identity_limit, global_limit, now)`, `resolve_identity(..., now=...)`, `MeResponse` fields, and `ApiError.reason` are used identically across Tasks 3–6. `AuthSession` class name (table `sessions`) avoids clashing with SQLAlchemy `Session` imports.
- Review Focus mapping: forged headers→Tasks 3+5 tests; disabled-with-session→Tasks 4+5; OAuth replay/state/Google-500→Task 4; cap races→Task 3 atomic upsert + boundary tests; unconfigured Google→Task 4 tests + Task 7 docs.
- Interaction with must-fix plan: its Task 1 (503 mapping) is independent and complementary (Task 4's Google client follows the same `RuntimeError` contract); its Task 3 (localhost Postgres bind) is a precondition for the §6.11 CF-header trust and should land before public deployment. Its Task 2 is superseded by this plan (marked in that file).
- Proportion: ~700 lines of production code estimated across seven tasks; this plan document is longer than the code for Tasks 3–5 only where the spec pins behaviour (header trust, counter order, 429 reasons) that tests alone would not disambiguate.
