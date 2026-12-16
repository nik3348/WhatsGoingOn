# Auth Design — Guest Taste, Google Sign-In, Per-Identity Caps

Status: implemented 2026-12-16 (commit `37002cd`; see `docs/superpowers/README.md`).
Related: `docs/superpowers/plans/2026-12-16-audit-must-fix.md` (must-fix plan).

## 1. Intent and why

The app is to be shared with anyone on the internet. Today there is no
identity at all: the web form posts straight to `POST /ask`
(`apps/api/app/api.py:111`), and every ask spends the owner's Voyage +
Anthropic API keys. Open to the internet as-is, a stranger (or a bot) can
drain those keys at will. At the same time, the product's whole value is
the first thirty seconds: a stranger lands, picks what they're watching,
sets the timestamp, asks, and gets a spoiler-safe answer. A login wall in
front of that first ask destroys the try-it-now quality that makes the
tool worth sharing.

So the design is: **guests ask immediately with a small free allowance;
when it runs out, sign-in is offered; signed-in viewers get a larger
allowance.** Identity exists to ration spend per person and to be able to
cut off one abusive person — never to gate the first taste.

## 2. Goals, non-goals, anti-goals

Goals:
- A stranger can land and get a grounded answer with zero account steps.
- Provider-token spend is capped per guest IP, per signed-in account, and
  globally per day, so the owner's bill has a hard ceiling.
- One abusive account can be disabled without affecting anyone else.
- Sign-in is one click (Google); we store no passwords, ever.

Non-goals (explicitly later, not this build):
- A usage/account page where viewers see remaining allowance.
- Paid top-ups ("spend to get more") — payments of any kind.
- Passwords, email sign-up, email change, account recovery flows.
- Saved history, preferences, or any per-user content.
- Roles/admin UI. Disabling an account is a database flag flip by the owner.

Anti-goals (failures we are designing against):
- A login wall before the first answer.
- An abusive stranger locking out all other strangers by burning a shared
  budget with no per-identity recourse.
- Anyone being able to spend past the global daily ceiling.

## 3. Constraints from the current codebase

- API: FastAPI app in `apps/api/app/main.py`, routes `/health`
  (`main.py:28`), `POST /ask` and `GET /shows` (`api.py:111,158`). No auth
  anywhere. CORS allows exactly one origin (`WEB_ORIGIN`, default
  `http://localhost:3000`), `allow_headers=["*"]`, credentials not enabled
  (`main.py:19-24`).
- Web: TanStack Start app calls the API cross-origin at `VITE_API_URL`
  (default `http://localhost:8000`) from `apps/web/src/lib/api.ts`. Dev
  runs web on :3000 and API on :8000 — different origins (different ports).
- Data: Postgres via SQLAlchemy sync + Alembic. Tables today: `shows`,
  `seasons`, `episodes`, `cues`, `chunks` (`models.py`). Settings are a
  frozen dataclass from env vars (`config.py`). Single uvicorn process is
  the documented run mode.
- HTTP clients are hand-written on `httpx` (Voyage, Anthropic). No auth
  library is currently a dependency.
- The API is stateless per request today; cookie auth introduces the first
  server-side session state.
- Deployment (owner-confirmed): API and web run as Docker containers on one
  server, behind Traefik (container routing on that server), and the server
  is reached from the internet only through a Cloudflare Tunnel
  (`cloudflared` connects outbound; no public inbound ports on the server).
  Public hostnames are Cloudflare tunnel hostnames. See §6.11.

## 4. Approaches considered

**A. Login wall first (ruled out).** Require sign-in before any ask.
Strongest per-identity control, but it contradicts the owner's stated
first-minute experience ("ask about the exact point in whatever they're
watching") and puts the signup wall between a stranger and the one demo
that sells the tool.

**B. No accounts, budgets only (rejected by owner).** Anonymous forever:
per-IP caps plus a hard global daily spend cap. Zero account machinery
and the bill has a ceiling, but one abuser can burn the shared budget and
lock out every real stranger until reset, everyone behind one Wi-Fi
shares one allowance, and there is no per-person tap to turn down.

**C. Guest taste, then Google sign-in for more (chosen).** Guests ask
immediately under a small per-IP allowance; exhaustion prompts one-click
Google sign-in; signed-in viewers get a larger per-account allowance.
Protects tokens at three levels (IP, account, global) while keeping the
first ask instant. Sign-in method sub-choice: **Google one-click** (no
email infrastructure to stand up, no passwords to store or reset) over
magic-link email (universal, but needs a transactional email service,
deliverability setup, and inbox-switching friction). Google-only means
viewers without a Google account stay at guest level — accepted by the
owner in exchange for the simpler, faster sign-in.

## 5. Relationship to the must-fix plan

`docs/superpowers/plans/2026-12-16-audit-must-fix.md` stays valid and is
not replaced by this design:
- Its Task 1 (provider errors → clean 503) and Task 3 (Postgres port bound
  to localhost) are independent of auth — build them as planned, in any order.
- Its Task 2 (per-IP fixed-window rate limiter on `POST /ask`) becomes the
  guest tier of this design: the limiter machinery carries over, but the
  counting moves from in-memory per-IP-per-minute to persisted per-identity-
  per-day allowances (see §6.3), and signed-in identity joins the key. Do
  not build Task 2 exactly as written and then rebuild; fold it into this
  design's Task sequence when planning.

## 6. The design

### 6.1 Flows

Guest ask (unchanged first experience):
```
land → pick show/episode → set timestamp → ask → answer
```
No account step. The ask is counted against the guest allowance (§6.3).

Exhaustion: when any allowance check fails, `/ask` returns 429 with a
machine-readable reason (see §6.6). The web UI shows, for a guest,
"today's free questions are used up — sign in for more" with a Google
sign-in button; for a signed-in user over their cap, "daily limit reached"
with no sign-in offer. The sign-in button is also visible in the header
when sign-in is configured, so returning viewers can sign in before
hitting a wall.

Google sign-in (all server-side in the API):
1. Browser → `GET /auth/google/login` on the API. API generates a random
   `state`, stores it (short-lived, ~10 min, single-use — server-side is
   fine, see §6.2 sessions), and 302-redirects to Google's authorize URL
   (`client_id`, `redirect_uri`, `scope=openid email profile`, `state`,
   `response_type=code`). `redirect_uri` is always the configured
   `GOOGLE_REDIRECT_URI` env var — never derived from the request's Host
   header, which behind a tunnel/proxy does not match the registered value.
2. Google authenticates the user, redirects back to
   `GET /auth/google/callback?code=…&state=…` on the API.
3. API validates `state` (must match, unused, unexpired), exchanges the
   code at Google's token endpoint (httpx, form POST), fetches userinfo
   (`sub`, `email`, `name`).
4. API upserts the user by Google `sub`, creates a session (§6.4), sets
   the session cookie, and 302-redirects to the web origin root (or a
   validated `return_to` path — §6.10).

Signed-in ask: browser sends the session cookie; API resolves the user,
checks the account allowance, counts the ask. Sign-out:
`POST /auth/logout` deletes the server session and clears the cookie.

### 6.2 Identity and data model

New tables (Alembic migration; exact columns are the builder's, shapes fixed here):

- `users`: `id`, `google_sub` (unique, stable Google subject id — the
  identity key), `email`, `display_name` (both from Google userinfo,
  display only), `created_at`, `disabled_at` (nullable; set = banned).
- `sessions`: `id`, `user_id` FK, `token_hash` (SHA-256 of the opaque
  cookie token; the raw token is never stored), `created_at`,
  `expires_at`. Also used to store OAuth `state` rows before login
  (or a separate tiny table — builder's call, one is enough).
- `ask_usage`: one row per identity per UTC day — `identity_kind`
  (`guest_ip` | `user`), `identity_key` (resolved client IP per §6.11, or
  user id),
  `day` (date, UTC), `count`, unique on (kind, key, day). Counts persist
  in Postgres so allowances survive restarts and are per-account, not
  per-process. Incrementing must be atomic (single upsert
  `INSERT … ON CONFLICT DO UPDATE SET count = count + 1` returning the
  new count) so concurrent asks cannot race past a cap.

### 6.3 Allowances and enforcement

Defaults (owner-tunable via env; values are the designer's call, see §8):

| Tier | Allowance |
|---|---|
| Guest (per IP) | 5 asks / day |
| Signed-in (per account) | 50 asks / day |
| Global (all asks) | 2,000 asks / day |

Enforcement point: inside `POST /ask`, before any provider call. Check
order: (1) resolve identity — valid session cookie → user (reject +
treat as guest if disabled? No: a disabled account's asks are refused
outright, §6.9); (2) global counter; (3) identity counter. On pass,
increment both counters, then proceed. On fail, 429 (§6.6) and no provider
call is made — this is what makes the caps real spend protection.

Only grounded-path asks count? No — count every accepted `/ask` call,
including ones that end in "insufficient context": the Voyage embedding
call is paid on every ask regardless of outcome, so every ask is spend.

Env vars (Settings dataclass, `.env.example` documented):
`GUEST_DAILY_ASKS` (5), `USER_DAILY_ASKS` (50), `GLOBAL_DAILY_ASKS`
(2000), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
`GOOGLE_REDIRECT_URI` (exact public callback URL, §6.5), `SESSION_TTL_DAYS`
(30). `0` disables a tier's cap (`GLOBAL_DAILY_ASKS=0` means no global
ceiling — allowed for local dev, documented as unsafe when public).

### 6.4 Sessions and cookies

- Opaque random token (`secrets.token_urlsafe(32)`), cookie-held; only
  its SHA-256 hash in `sessions`. Lookup hashes the presented cookie.
- Cookie: `HttpOnly`, `Path=/`, `Max-Age` = session TTL (30 days),
  `SameSite=None; Secure` — required because web (:3000) and API (:8000)
  are cross-origin and the cookie must ride on cross-site `fetch` POSTs.
  (Modern browsers accept `Secure` cookies on `http://localhost`, so local
  dev works; non-localhost HTTP deployments would break sign-in — HTTPS
  is required in production, noted in §6.8.)
- Rotate on login: a fresh session is always created at callback; any
  pre-login session/state rows for that browser are discarded.
- CORS: enable `allow_credentials=True` with the existing single exact
  `WEB_ORIGIN` (never `*` with credentials). Web `fetch` calls for `/ask`
  and auth endpoints add `credentials: "include"`.
- CSRF: `SameSite=None` cookies are sent cross-site, so cookie-authed
  state-changing requests need a defence beyond the cookie. Minimum:
  require a custom header (e.g. `X-Requested-With: fetch`) that simple
  cross-site form posts cannot set, on `POST /auth/logout` and rely on
  the same header for `/ask` when a session cookie is present. (Builder
  may instead use an Origin/Referer check against `WEB_ORIGIN` — pick one
  mechanism in the plan, test it.)

### 6.5 Google OAuth specifics

Hand-rolled on `httpx` (already a dependency) against Google's discovery
endpoints — no new auth dependency. Authorization-code flow as in §6.1.
Token exchange and userinfo failures (Google down, bad code) → respond
with a plain "sign-in failed, try again" redirect/message to the web app;
**guest asking is never affected by Google's availability**.

### 6.6 API surface

New routes (all on the API):
- `GET /auth/google/login` → 302 to Google (only routed/implemented when
  Google env vars are set; §6.9).
- `GET /auth/google/callback` → sets cookie, 302 to web origin `/`.
- `POST /auth/logout` → deletes session, clears cookie, 204.
- `GET /auth/me` → `{"signed_in": false}` or
  `{"signed_in": true, "email": …, "display_name": …}` for the header UI.
  When Google is unconfigured: always `{"signed_in": false}` plus
  `"sign_in_available": false` so the button hides.

`POST /ask` additions: identity comes from the session cookie if present;
response shape otherwise unchanged, except 429s gain a reason:
`{"detail": "…", "reason": "guest_limit" | "user_limit" | "global_limit" | "account_disabled"}`
with `Retry-After` seconds to UTC midnight. The web UI maps `reason` to
the §6.1 messages (sign-in offer only for `guest_limit`).

### 6.7 Web UI touchpoints

Minimal, appended to the existing single page:
- Header: when `sign_in_available`, a "Sign in with Google" button
  (link to the API login route); when signed in, display name/email and
  a "Sign out" button.
- On 429 `guest_limit`: inline prompt with the sign-in button.
- No usage counters, no account page (later, §2).

### 6.8 Owner setup (one-time, outside code)

1. Create a Google OAuth 2.0 Web client in Google Cloud Console.
2. Authorized redirect URIs: `http://localhost:8000/auth/google/callback`
   for dev, and `https://<api-public-host>/auth/google/callback` for the
   Cloudflare Tunnel hostname in production (§6.11). The value actually
   sent is `GOOGLE_REDIRECT_URI` and must match a registered URI exactly.
3. Put client id/secret + `GOOGLE_REDIRECT_URI` in root `.env` (never committed).
4. Production HTTPS is provided by Cloudflare at the edge (Secure cookies,
   §6.4); Traefik and the containers stay on the server's internal network.
   The Cloudflare tunnel token lives only on the server, never in this repo.

### 6.9 Failure modes

- Google env vars unset → guest-only mode: no login route behaviour
  needed by users, button hidden, guest allowances still enforced.
  This is also the state until the owner does §6.8.
- Google unreachable/errors mid-flow → sign-in fails with a message;
  guest flow and signed-in sessions (already issued) keep working.
- Disabled account (`disabled_at` set): existing sessions stay in the
  table but `/ask` refuses with reason `account_disabled`; signing in
  again still works (so the person sees the state) but asks stay refused.
  Counters for a disabled account stop mattering.
- DB down: unchanged from today (endpoints 500; `/auth/me` included).

### 6.10 Security notes (the short list that must survive planning)

- OAuth `state`: random, single-use, ~10 min expiry, validated before
  token exchange. Prevents login CSRF.
- No open redirect: post-login redirect target is the configured web
  origin + `/`, or an allow-listed relative path — never a
  user-supplied absolute URL.
- Session tokens: hashed at rest, rotated at login, deleted at logout,
  expiry enforced server-side.
- Identity key is Google `sub`, never email (emails can be recycled;
  `sub` cannot). Email is display/contact only.
- CORS `allow_credentials` only with the exact single `WEB_ORIGIN`.

### 6.11 Deployment topology, proxy trust, and client IP

Topology (owner-confirmed): internet → Cloudflare edge/TLS → Cloudflare
Tunnel (`cloudflared` on the server, outbound only) → Traefik → API/web
Docker containers. The server has no public inbound ports; container
ports are reachable only inside the server (consistent with binding the
Postgres port to localhost in the must-fix plan's Task 3).

Client IP resolution for guest keying, in order:
1. `CF-Connecting-IP` header — set by Cloudflare's edge. Trustworthy
   **in this topology only** because the tunnel is the sole ingress: a
   request cannot reach Traefik except through Cloudflare, so a client
   cannot inject this header past the edge. (If origin ports are ever
   published directly, this trust must be removed — deployment invariant.)
2. Otherwise, the rightmost `X-Forwarded-For` hop after stripping
   configured trusted proxies (Traefik/Docker network peers). Uvicorn runs
   behind Traefik with `--proxy-headers` **disabled** (superseded
   2026-12-16): the app is the single proxy-trust layer, and uvicorn's
   flag would rewrite the peer from `X-Forwarded-For` before the app's
   own trusted-peer check runs, bypassing the CF-first rule above. Never
   trust forwarded headers from arbitrary peers.
3. Otherwise, the direct peer IP (local dev).

Tests must cover: forged `CF-Connecting-IP`/`X-Forwarded-For` from an
untrusted peer does not change the guest key; via trusted proxy it does.

## 7. Cost context (why the caps, verified 2026-12-16)

From official pricing pages fetched during design: Haiku 5.5 (current
`ANSWER_MODEL`) $1.00/1M input, $5.00/1M output tokens; DeepSeek Flash
$0.15–0.30/1M input, $0.60–1.20/1M output (off-peak/peak). At this app's
~1,500 input + ~300 output tokens per answer, that's roughly $0.003 vs
$0.0004 per ask. The caps in §6.3 bound worst-case daily answer-model
spend to ~$6/day at current defaults (2,000 × $0.003) before Voyage
embedding costs — Voyage pricing per ask was not verified in this design
and the builder should note it when setting final defaults. A model swap
is a separate experiment (needs its own eval on spoiler Q&A) and is not
part of this design; DeepSeek's published Anthropic-format endpoint may
lower that future swap's cost.

## 8. Decisions made by the designer (owner, correct these if wrong)

- Allowance defaults: guest 5/IP/day, signed-in 50/account/day, global
  2,000/day, all env-tunable (§6.3).
- Server-side DB sessions with opaque hashed tokens (§6.4), 30-day TTL.
- Usage counts persist in Postgres, atomic upsert increment (§6.2).
- Every accepted `/ask` counts, including insufficient-context answers.
- Minimal stored profile: Google `sub` (key), email, display name.
- Disabled accounts can sign in but cannot ask (§6.9).
- Deployment (owner-confirmed, builder-check question): Docker containers
  behind Traefik on one server, reached only via a Cloudflare Tunnel;
  trusts `CF-Connecting-IP` for guest keying on that basis, and sends
  Google a configured `GOOGLE_REDIRECT_URI`, never a request-derived one (§6.11).

## 9. Left to the builder

- Exact table/column definitions and the Alembic migration.
- Whether OAuth `state` rows live in `sessions` or their own table.
- The single CSRF mechanism chosen from §6.4, and its tests.
- Cookie name, exact 429 payload wording beyond `reason` values in §6.6.
- How `allow()`-style counting from the must-fix plan is reshaped into the
  DB counters of §6.3 (reuse the fixed-window thinking, not the in-memory store).
- Test strategy: fake Google endpoints via `httpx.MockTransport` (existing
  pattern), session cookie handling in `TestClient`, web UI states via the
  existing Vitest/Playwright patterns. No real Google calls in tests.

## 10. Success criteria

- A stranger with no account asks and gets an answer on first load.
- The 6th guest ask from one IP in a day → 429 `guest_limit`, zero
  provider calls made for it; global cap trips likewise at 2,001.
- A signed-in viewer exceeds 50/day → 429 `user_limit`; a different
  account is unaffected.
- Disabling a user stops their asks within one request; deleting their
  session (logout) ends sign-in immediately.
- With Google env vars unset, the app behaves as guest-only with no
  broken buttons.
