# Model Picker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make DeepSeek Flash the default answering model and let viewers pick the answering model per question from a server-advertised dropdown.

**Architecture:** A provider registry in `app/answering.py` (`deepseek-flash`, `claude-haiku-5-5`, `fake` under `FAKE_PROVIDERS=1`) behind the existing `AnswerModel` Protocol; `GET /models` advertises keyed providers and `POST /ask` accepts an optional validated `model` id and echoes the resolved one. The web form gains one select populated from `/models`. Retrieval, prompts, and cutoff code are untouched.

**Tech Stack:** Python 3.13, FastAPI, httpx (existing clients only — no new dependencies), SQLAlchemy tests with `httpx.MockTransport`; TypeScript/React (TanStack Start), Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-model-picker-design.md`

## Global Constraints

- Spoiler invariant unchanged: no edits to `app/retrieval.py`, `app/chunking.py`, `build_prompt`, `SYSTEM_PROMPT`, or the SQL cutoff. Every provider receives the identical `(system, user)`.
- Embeddings unchanged: Voyage `voyage-4-lite`, 1024 dims, `EMBEDDING_MODEL`/`EMBEDDING_DIMENSIONS` in `app/config.py` stay as-is; no migration.
- No test may call a paid API: provider clients are exercised via `httpx.MockTransport` and fakes only.
- `FAKE_PROVIDERS=1` (exact value, dev only) advertises exactly one model, id `fake`.
- Provider failures surface as `RuntimeError` → generic 503 `AI provider unavailable`; never leak provider response text (existing `ask` mapping).
- Daily-allowance enforcement in `/ask` still runs before any provider construction/call.
- DeepSeek Chat Completions specifics (per vendor docs, checked 2026-12-16): base `https://api.deepseek.com`, `POST /chat/completions`, `Authorization: Bearer <key>`, body includes `"thinking": {"type": "disabled"}` and parses `choices[0].message.content`.

## Review Focus

- Garbage/unknown `model` id in `/ask`: expect 422, zero provider calls (allowance already recorded, consistent with the existing 404/422-after-allowance ordering).
- Known-but-keyless explicit model + unknown show: expect 404, not 503 (show validation precedes provider use).
- Only one key set: `/models` lists only that provider and flags it default when it matches `ANSWER_MODEL`; with neither key set it lists `[]` and a model-less `/ask` still 503s only after validation.
- Insufficient-context path makes no model call no matter which model is selected (existing deterministic shortcut in `answer_question`).
- DeepSeek returns no `choices`, blank content, or non-JSON: expect `RuntimeError` → generic 503 with no provider text leaked.

## File Structure

- Modify: `apps/api/app/config.py` — `ANSWER_MODEL = "deepseek-flash"`; `Settings.answer_model` from `ANSWER_MODEL` env (blank → default).
- Modify: `apps/api/app/answering.py` — `DeepSeekAnswerModel`; `FAKE_ANSWER_TEXT` moves here; `AnswerProvider` dataclass + `ANSWER_PROVIDERS`; `advertised_answer_providers(fake)`; `create_answer_model(model_id, *, fake=False)`. `AnthropicAnswerModel` default model becomes literal `"claude-haiku-5-5"`.
- Modify: `apps/api/app/api.py` — replace `get_answer_model` with `get_answer_models` yielding an `_AnswerModelResolver`; `AskRequest.model: str | None`; `AskResponse.model: str`; `GET /models`; unknown explicit model → 422 in handler.
- Modify: `apps/api/live_eval.py` — `--model` flag; build the inner model via `create_answer_model`; `RecordingAnswerModel` wraps the `AnswerModel` Protocol.
- Modify: `apps/web/src/lib/api.ts` — `ModelSummary`, `fetchModels()`, `AskRequest.model?`, `AskResponse.model`.
- Modify: `apps/web/src/routes/index.tsx` — models state, `model-select` field, `model` in payload, answered-by line in the answer panel.
- Modify: `.env.example`, `AGENTS.md`, `apps/api/README.md`, `docs/Codemap.md`, `docs/superpowers/README.md` — keys, locked-model prose, index row.
- Test: `apps/api/tests/test_answering.py`, `apps/api/tests/test_config.py`, `apps/web/src/lib/api.test.ts`.

---

### Task 1: DeepSeekAnswerModel client

**Files:**
- Modify: `apps/api/app/config.py:27-29` (`ANSWER_MODEL` value + comment)
- Modify: `apps/api/app/answering.py` (new client after `AnthropicAnswerModel`)
- Test: `apps/api/tests/test_answering.py` (new section after the Anthropic client tests, ~line 532)

**Interfaces:**
- Consumes: `AnswerModel` Protocol (`complete(*, system, user) -> str`); `ANSWER_MAX_TOKENS`; `ANSWER_MODEL` from `app.config`.
- Produces: `DeepSeekAnswerModel(model: str = ANSWER_MODEL, max_tokens: int = ANSWER_MAX_TOKENS, timeout: float = 30.0, transport=None, client=None)` with `complete/close/__enter__/__exit__`; module constants `DEEPSEEK_API_URL = "https://api.deepseek.com"`, `DEEPSEEK_API_KEY_ENV = "DEEPSEEK_API_KEY"`.

- [ ] **Step 1: Write the failing tests**

Mirror the Anthropic client tests (`test_anthropic_client_*`, lines 421–531) for DeepSeek:
- `test_deepseek_client_requires_api_key`: no `DEEPSEEK_API_KEY` → `RuntimeError` matching `DEEPSEEK_API_KEY`.
- `test_deepseek_client_request_shape_and_text_parsing`: `MockTransport` returns `{"choices": [{"message": {"role": "assistant", "content": "Grounded answer."}}]}`; assert return text, path `/chat/completions`, `Authorization: Bearer test-key`, payload `model == ANSWER_MODEL == "deepseek-flash"`, `max_tokens == 512`, `temperature == 0`, `thinking == {"type": "disabled"}`, `messages == [{"role": "system", "content": "system rules"}, {"role": "user", "content": "the question"}]`.
- `test_deepseek_client_rejects_missing_choices` (`{"choices": []}`), `..._rejects_blank_content` (parametrized `""`/`"   "`), `..._rejects_non_json_response`: each `pytest.raises(RuntimeError, match="DeepSeek")` (non-JSON: `match="not valid JSON"`).
- Prompt-identity test `test_providers_receive_identical_prompt`: for each of `DeepSeekAnswerModel` and `AnthropicAnswerModel` (mock transports returning their canned success shapes), call `complete(system="system rules", user="the question")` and assert the extracted system/user texts are identical across both.

- [ ] **Step 2: Run to verify failure**

Run: `cd apps/api && uv run pytest tests/test_answering.py -k deepseek -q`
Expected: FAIL (import/attribute errors — client does not exist).

- [ ] **Step 3: Implement**

In `config.py`: `ANSWER_MODEL = "deepseek-flash"` with comment updated to DeepSeek Flash default (Haiku remains selectable — see Task 2). In `answering.py`, add `DeepSeekAnswerModel` copying `AnthropicAnswerModel`'s constructor/close/context-manager pattern; only the endpoint, auth header (`Authorization: Bearer`), payload (`messages` system+user, `temperature=0`, `thinking: {"type": "disabled"}`), and parsing (`choices[0].message.content`, non-blank str else `RuntimeError("DeepSeek response contained no choices")` / `... no text ...`) differ. Change `AnthropicAnswerModel.__init__` default `model` from `ANSWER_MODEL` to the literal `"claude-haiku-5-5"` (its existing tests asserting `payload["model"] == ANSWER_MODEL` are updated to `"claude-haiku-5-5"` in this task).

- [ ] **Step 4: Run to verify pass**

Run: `cd apps/api && uv run pytest tests/test_answering.py -q`
Expected: PASS (new DeepSeek tests + prompt-identity test + updated Anthropic assertions).

- [ ] **Step 5: Commit**

`git add apps/api/app/answering.py apps/api/app/config.py apps/api/tests/test_answering.py && git commit -m "add DeepSeek answer client (deepseek-flash default)"`

---

### Task 2: Provider registry, /models, /ask model selection

**Files:**
- Modify: `apps/api/app/config.py` (`Settings.answer_model`)
- Modify: `apps/api/app/answering.py` (registry + `FAKE_ANSWER_TEXT` move)
- Modify: `apps/api/app/api.py` (resolver dependency, `GET /models`, `/ask` changes)
- Test: `apps/api/tests/test_config.py`, `apps/api/tests/test_answering.py`

**Interfaces:**
- Consumes: Task 1 clients; `Settings.answer_model: str`; `Settings.fake_providers: bool`.
- Produces:
  - `answering.FAKE_ANSWER_TEXT = "Fake answer: the retrieved context answers the question."` (moved from `api.py`; `api.py` re-exports it so `from app.api import FAKE_ANSWER_TEXT` keeps working, or update the one test import).
  - `@dataclass(frozen=True) AnswerProvider {id: str, label: str, env_key: str, factory: Callable[[], AnswerModel]}`; `ANSWER_PROVIDERS: tuple[AnswerProvider, ...]` = deepseek-flash/“DeepSeek Flash”/`DEEPSEEK_API_KEY`/`DeepSeekAnswerModel`, claude-haiku-5-5/“Claude Haiku 5.5”/`ANTHROPIC_API_KEY`/`lambda: AnthropicAnswerModel(model="claude-haiku-5-5")`.
  - `advertised_answer_providers(*, fake: bool) -> list[AnswerProvider]`: fake → `[AnswerProvider("fake", "Fake (dev)", "", lambda: FakeAnswerModel(answer=FAKE_ANSWER_TEXT))]`; else providers whose `os.environ[env_key].strip()` is non-empty.
  - `create_answer_model(model_id: str, *, fake: bool = False) -> AnswerModel`: fake → the fake provider's factory; known id → its factory (constructor `RuntimeError` propagates); unknown id → `ValueError(f"unknown answer model: {model_id!r}")`.
  - `api.get_answer_models()` dependency yielding `_AnswerModelResolver` with `known_ids: frozenset[str]`, `advertised: list[AnswerProvider]`, `resolve(model_id: str | None) -> tuple[str, AnswerModel]` (resolved id = explicit or `settings.answer_model`, or `"fake"` in fake mode; factory `RuntimeError` → `_UnconfiguredAnswerModel`; caches the created instance; `close()` closes it if it has `close`), and `__iter__` generator protocol matching the existing `get_*` dependency shape (yield resolver, finally close).
  - `GET /models` → `list[ModelSummary{id, label, default: bool}]` (`default` = id equals `settings.answer_model`, or any entry in fake mode).
  - `AskRequest.model: str | None = Field(default=None, max_length=64)`; `AskResponse.model: str` (resolved id echoed).
  - Handler: after allowance recording, `if request.model is not None and request.model not in resolver.known_ids: raise HTTPException(422, "unknown model")`; then `model_id, model = resolver.resolve(request.model)` and pass `model` to `answer_question`.

- [ ] **Step 1: Write the failing tests**

`test_config.py`:
- `test_answer_model_defaults_to_deepseek_flash` / `test_answer_model_env_override` (`ANSWER_MODEL=claude-haiku-5-5`) / blank env falls back to default — via `Settings.from_env()`.
- Update `test_provider_dependencies_yield_fakes_when_enabled` and `..._defer_missing_key_error_until_use` to the new dependency: fake mode → `next(get_answer_models()).resolve(None)` gives `("fake", FakeAnswerModel)` answering `FAKE_ANSWER_TEXT`; keyless → `resolve(None)` returns the unconfigured placeholder whose `complete` raises `RuntimeError("not configured")` (and resolution itself must not raise). Keyless setup also deletes `DEEPSEEK_API_KEY`.

`test_answering.py`:
- Registry: with only `DEEPSEEK_API_KEY` set → advertised ids `["deepseek-flash"]`; both keys → both ids; neither → `[]`; `fake=True` → `["fake"]` regardless of keys.
- HTTP (extend the `api_client` fixture: override `get_answer_models` with a resolver whose factories return the fixture `FakeAnswerModel`; add a second fake entry id `claude-haiku-5-5` mapping to a distinct `FakeAnswerModel(answer="Second model.")`):
  - `GET /models` returns both entries with labels and `default` on `deepseek-flash`.
  - `POST /ask` without `model` → 200, `response.json()["model"] == "deepseek-flash"`, fixture model used.
  - `POST /ask` with `model="claude-haiku-5-5"` → 200, `model` echoed, second fake's answer returned.
  - `POST /ask` with `model="nope"` → 422 and neither fake recorded a call.
  - Insufficient-context ask with explicit `model` → fixed answer, `model` echoed, no fake call recorded.
- Update `_use_real_unconfigured_providers` to also delete `DEEPSEEK_API_KEY`; existing unknown-show-404-without-providers test must still pass, plus a new case: unknown show + explicit known-but-keyless `model="deepseek-flash"` → 404 (not 503), and known show + same → 503.

- [ ] **Step 2: Run to verify failure**

Run: `cd apps/api && uv run pytest tests/test_answering.py tests/test_config.py -q`
Expected: FAIL (registry/resolver/`/models` do not exist).

- [ ] **Step 3: Implement**

Config: add `answer_model: str = ANSWER_MODEL` field; `from_env` sets `answer_model=(os.getenv("ANSWER_MODEL", "").strip() or ANSWER_MODEL)`.
Answering: add `FAKE_ANSWER_TEXT`, `AnswerProvider`, `ANSWER_PROVIDERS`, `advertised_answer_providers`, `create_answer_model` (needs `Callable` import; env presence read at call time from `os.environ` so tests' `monkeypatch.setenv` applies).
Api: delete `get_answer_model`; add `_AnswerModelResolver` (constructed from `advertised_answer_providers(fake=settings.fake_providers)` + all `ANSWER_PROVIDERS` ids as known when not fake; in fake mode known = `{"fake"}`) and `get_answer_models` generator dependency. `_UnconfiguredAnswerModel` unchanged. Add `ModelSummary` + `ModelListResponse` typing inline (`list[ModelSummary]`), `GET /models` route above `/ask`. In `ask`, add the 422 guard and resolved-id echo; keep allowance/identity logic and exception mapping untouched. Update `test_answering.py` fixtures/imports (`get_answer_model` → `get_answer_models`, explode-test override becomes a resolver returning `ExplodingAnswerModel`).

- [ ] **Step 4: Run to verify pass**

Run: `cd apps/api && uv run pytest tests/test_answering.py tests/test_config.py tests/test_retrieval.py -q && uv run ruff check . && uv run mypy .`
Expected: PASS (retrieval suite included as the unchanged-cutoff guard).

- [ ] **Step 5: Commit**

`git add apps/api/app/config.py apps/api/app/answering.py apps/api/app/api.py apps/api/tests/test_answering.py apps/api/tests/test_config.py && git commit -m "advertise answer-model providers; /ask accepts model"`

---

### Task 3: live_eval --model + env example

**Files:**
- Modify: `apps/api/live_eval.py` (docstring lines 16/35–36, `RecordingAnswerModel` lines 220–229, `run_live` lines 321–339, argparse in `main`)
- Modify: `.env.example` lines 11–17
- Test: `apps/api/tests/test_demo_eval.py` already imports case data only — no change expected; dry-run is the check.

**Interfaces:**
- Consumes: `create_answer_model(model_id)` from Task 2; `AnswerModel` Protocol.
- Produces: `uv run python -m live_eval --run [--model ID]` using the registry client; `--model` omitted → `get_settings().answer_model`.

- [ ] **Step 1: Dry-run baseline**

Run: `cd apps/api && uv run python -m live_eval`
Expected: prints the plan/validates cases (no keys, no network), PASS output unchanged.

- [ ] **Step 2: Implement**

`RecordingAnswerModel.__init__(self, inner: AnswerModel)` (drop `AnthropicAnswerModel` annotation + docstring wording). `run_live(*, cleanup: bool, model_id: str | None)` builds `inner_model = create_answer_model(model_id or get_settings().answer_model)`; the existing `except RuntimeError` becomes `except (RuntimeError, ValueError)` (unknown `--model` id → `ValueError` from the registry) returning 2, with the message naming `VOYAGE_API_KEY` and the selected provider's key (`DEEPSEEK_API_KEY` for the default). Add `--model` argparse flag threaded through `main` into `run_live(cleanup=args.cleanup, model_id=args.model)`. The existing `finally: inner_model.close()` (line 388) stays — registry factories return real clients with `close()`. `.env.example`: add `DEEPSEEK_API_KEY=` above `ANTHROPIC_API_KEY=`, comment `ANSWER_MODEL` override + “only configured keys are offered in the UI picker”, adjust the `FAKE_PROVIDERS` comment to “swaps Voyage and the answer models”.

- [ ] **Step 3: Verify**

Run: `cd apps/api && uv run python -m live_eval && uv run python -m live_eval --help | grep -A1 -- --model && uv run ruff check . && uv run mypy .`
Expected: dry-run passes; `--model` documented. (Paid `--run` is NOT executed here — needs the operator's `DEEPSEEK_API_KEY`; see Task 5 notes.)

- [ ] **Step 4: Commit**

`git add apps/api/live_eval.py .env.example && git commit -m "live_eval --model via provider registry; DEEPSEEK_API_KEY in env example"`

---

### Task 4: Web model picker

**Files:**
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/routes/index.tsx`
- Test: `apps/web/src/lib/api.test.ts`

**Interfaces:**
- Consumes: `GET /models` → `[{id, label, default}]`; `POST /ask` optional `model`, response `model: string`.
- Produces: `ModelSummary {id: string, label: string, default: boolean}`; `fetchModels(fetchImpl?)` (`GET ${API_URL}/models`, `ApiError` via `throwIfNotOk`, mirroring `fetchShows`); `AskRequest.model?: string`; `AskResponse.model: string`.

- [ ] **Step 1: Write the failing tests**

In `api.test.ts`: `fetchModels` success (URL + payload) and `ApiError` on failure, mirroring the `fetchShows` block; one `askQuestion` case posting `{..., model: 'deepseek-flash'}` asserting the JSON body includes it and the returned payload (now containing `model`) round-trips.

- [ ] **Step 2: Run to verify failure**

Run: `pnpm --filter web test src/lib/api.test.ts`
Expected: FAIL (no `fetchModels` export).

- [ ] **Step 3: Implement**

`api.ts`: add the types + `fetchModels` next to `fetchShows`. `index.tsx`: add `models` state (`loading|ok|error`, same shape as `showsState`), `modelId` state; fetch alongside `fetchHealth/fetchMe` in the mount effect and set `modelId` to the `default` entry when models load; render a `.field` with label “Answer model”, `<select id="model-select" data-testid="model-select">` (options `label`, value `id`, disabled unless `models.status === 'ok'` and non-empty) between the episode field and timestamp field; include `...(modelId ? { model: modelId } : {})` in the `askQuestion` payload; in the answer panel add `<p data-testid="answer-model">Answered by {label}</p>` where label = models lookup by `result.model`, falling back to the id itself. On models-fetch failure the select stays disabled and asks go out model-less (server default) — no new error surface.

- [ ] **Step 4: Run to verify pass**

Run: `pnpm --filter web test && pnpm --filter web lint && pnpm --filter web typecheck`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add apps/web/src/lib/api.ts apps/web/src/lib/api.test.ts apps/web/src/routes/index.tsx && git commit -m "model picker in ask form, populated from GET /models"`

---

### Task 5: Docs + full verification + index

**Files:**
- Modify: `AGENTS.md` (“Embeddings and answer model (locked)” + `FAKE_PROVIDERS` bullet)
- Modify: `apps/api/README.md` (HTTP API list, lines 73–76 keys paragraph)
- Modify: `docs/Codemap.md` (config/answering/api/live_eval/web lines, provider lines)
- Modify: `docs/superpowers/README.md` (index row)

**Interfaces:**
- Consumes: Tasks 1–4 as built. Produces: docs matching behavior; no code changes unless verification finds a defect (fix + re-run the owning task's tests).

- [ ] **Step 1: Update docs**

`AGENTS.md`: answers bullet → DeepSeek `deepseek-flash` default via Chat Completions (`ANSWER_MODEL` env override), Anthropic `claude-haiku-5-5` selectable when `ANTHROPIC_API_KEY` set, registry/`GET /models`/viewer picker; embeddings bullet unchanged; keep “changing embedding model = migration + re-embed”. `FAKE_PROVIDERS` bullet: fake registry advertises only `fake`. README: add `GET /models` bullet; keys paragraph → Voyage (embeddings) + whichever answer keys are set (`DEEPSEEK_API_KEY` default, optional `ANTHROPIC_API_KEY`), optional `model` field on `/ask`. Codemap: one-line updates to the touched module bullets. Index: add row `Model picker: DeepSeek default + viewer-selectable answers | specs/2026-12-16-model-picker-design.md | plans/2026-12-16-model-picker.md | Implemented 2026-12-16, commit <hash>` (fill hash after Step 3's commit via a follow-up index edit).

- [ ] **Step 2: Full verification (spoiler suites first)**

Run: `cd apps/api && uv run pytest tests/test_retrieval.py tests/test_answering.py -q && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy .`
Then: `docker compose up -d db` (repo root) + `cd apps/api && uv run alembic upgrade head && uv run pytest tests/test_demo_eval.py -v`
Then: `pnpm --filter web lint && pnpm --filter web typecheck && pnpm --filter web test && pnpm --filter web build`
Expected: all PASS; `routeTree.gen.ts` unchanged (no route additions).

- [ ] **Step 3: E2E smoke if db is up**

Run: `pnpm --filter web test:e2e`
Expected: PASS (picker renders the `fake` model under `FAKE_PROVIDERS=1`; ask flow unchanged). If the sandbox lacks db/Playwright, record that and rely on Step 2.

- [ ] **Step 4: Commit + index hash**

`git add AGENTS.md apps/api/README.md docs/Codemap.md docs/superpowers/README.md && git commit -m "docs: DeepSeek default + model picker"` then fill the index commit hash from `git log -1 --format=%h` in a tiny follow-up commit.

- [ ] **Step 5: Operator follow-ups (not executed here)**

Paid check requiring the operator's `DEEPSEEK_API_KEY` in root `.env`: `uv run python -m live_eval --run` (DeepSeek default) and `--run --model claude-haiku-5-5` for comparison; unset `ANTHROPIC_API_KEY` to offer only DeepSeek in the picker.
