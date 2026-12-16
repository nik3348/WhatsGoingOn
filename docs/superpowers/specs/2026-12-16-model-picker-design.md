# Model Picker Design — DeepSeek Flash Default, Viewer-Selectable Answer Models

Status: implemented 2026-12-16 (operator picked DeepSeek Flash + viewer
picker in chat; see `docs/superpowers/README.md` for the commit).
Related: `docs/superpowers/plans/2026-12-16-model-picker.md`.

## 1. Intent and why

Answer-model spend recurs on every ask; embedding spend does not. The
operator wants the cheaper **DeepSeek Flash** (`deepseek-flash`) as the
answering model, and wants future provider swaps to be a UI choice rather
than a code change each time. So: default to DeepSeek Flash, keep Anthropic
Haiku available, and let the viewer pick per question from the models the
server advertises.

## 2. Goals, non-goals, anti-goals

Goals:

- `/ask` answers with DeepSeek Flash by default (cheaper per ask).
- A model dropdown on the ask form, populated from the server — adding a
  future provider is one client class + one registry line + its env key.
- Provider choice cannot weaken the spoiler invariant: retrieval, prompt
  text, and cutoff handling are identical for every model.

Non-goals (explicitly later, not this build):

- Replacing Voyage embeddings (DeepSeek has no embedding model; a cheaper
  embedder is a migration + full re-embed + threshold retune — separate work).
- An operator/admin UI that changes everyone's default (no admin concept
  exists; auth has users but no roles).
- Persisting the viewer's choice, per-model pricing display, streaming.

Anti-goals:

- A viewer picking a model the server did not intend to offer, or an
  unvalidated model id reaching a provider.
- Any provider path that sees unfiltered chunks or a different prompt.
- Retry/rollback depending on a code deploy (revert = unset a key).

## 3. Constraints from the current codebase

- `AnswerModel` Protocol (`complete(system, user) -> str`) in
  `app/answering.py`; `answer_question` depends only on it. The Claude
  Messages client (`AnthropicAnswerModel`) and `FakeAnswerModel` are the
  only implementations. `Embedder` Protocol lives in `app/embeddings.py`;
  unchanged here.
- Wiring is hardcoded in `app/api.py` (`get_answer_model`,
  `get_embedder`), `app/config.py` (`ANSWER_MODEL = "claude-haiku-5-5"`),
  `app/ingest.py` (embedder only), and `live_eval.py` (Anthropic + Voyage).
- Provider clients are per-request, constructed in dependencies, and
  `RuntimeError` from a client maps to a generic 503 in `ask`; an
  unconfigured provider must still surface *after* show/episode validation
  (unknown show → 404, not 503 — covered by `test_answering.py`).
- Daily ask allowances (guest/user/global) already bound total spend;
  which keys are set in the environment is the operator's cost control.
- Web UI is one form (`apps/web/src/routes/index.tsx`) calling
  `askQuestion()` in `apps/web/src/lib/api.ts`; there is no settings page.

## 4. Approaches considered

- **Hard swap only** (DeepSeek replaces Anthropic, no picker): smallest
  diff, but every future swap is another code change — the thing the
  operator asked to avoid.
- **Env-switchable provider only** (`ANSWER_PROVIDER`): rollback without a
  deploy, but invisible to viewers and still one env + restart per swap.
- **Operator/admin UI default** (chosen design's rejected sibling): needs
  admin auth + a persisted settings store that do not exist today.
- **Dev/eval-only picker**: safest, but production viewers get no choice
  and the picker never gets real-world use.
- **Chosen: server registry + viewer picker.** The registry is the
  env-switchable mechanism made explicit; the picker is its UI.

## 5. Chosen design

### Server (`apps/api`)

- `DeepSeekAnswerModel` in `app/answering.py`, mirroring
  `AnthropicAnswerModel`'s shape (httpx, `transport`/`client` injection,
  `RuntimeError` on HTTP/JSON/malformed failures — never a paid API in
  tests). Per DeepSeek docs it calls
  `POST https://api.deepseek.com/chat/completions` (OpenAI-compatible)
  with `Authorization: Bearer $DEEPSEEK_API_KEY`, `model="deepseek-flash"`,
  `messages=[{"role": "system", ...}, {"role": "user", ...}]` built from
  the same `(system, user)` every other model receives,
  `max_tokens=512` (unchanged `ANSWER_MAX_TOKENS`), `temperature=0`, and
  `thinking: {"type": "disabled"}` so reasoning tokens cannot eat the
  output budget. It parses `choices[0].message.content`.
- A provider registry mapping model id → (label, env key, factory):
  `deepseek-flash` → "DeepSeek Flash" (`DEEPSEEK_API_KEY`),
  `claude-haiku-5-5` → "Claude Haiku 5.5" (`ANTHROPIC_API_KEY`), and under
  `FAKE_PROVIDERS=1` exactly `fake` → "Fake (dev)". A model is *advertised*
  only when its key is set; no new enablement env var.
- `Settings.answer_model` from `ANSWER_MODEL` env, default
  `ANSWER_MODEL = "deepseek-flash"` in `app/config.py`.
- `GET /models` returns `[{id, label, default}]` for advertised models.
- `POST /ask` accepts optional `model`:
  - omitted → the configured default;
  - unknown id → 422 before any provider call;
  - known but keyless → unconfigured placeholder (existing pattern), so
    show validation still 404s first and use surfaces the generic 503;
  - `AskResponse` echoes the resolved `model` id.
  The daily-allowance check still runs before any provider construction.
- `live_eval.py` gains `--model <id>` (default: configured default) and
  wraps whichever registry client it selects; its docstring names
  `DEEPSEEK_API_KEY`.

### Web (`apps/web`)

- `fetchModels()` + `ModelSummary` in `lib/api.ts`; `AskRequest.model?`
  and `AskResponse.model`.
- One more `.field` select (`model-select`) in the ask form next to the
  existing selects, populated from `GET /models`, defaulting to the
  server's default entry; omitted from the payload when unset/failed to
  load (server default applies). The answer panel shows which model
  answered. Choice lives in component state only — no persistence.

### Docs/config

- `.env.example`: add `DEEPSEEK_API_KEY=` (keep `ANTHROPIC_API_KEY=` as
  the optional second provider), note `ANSWER_MODEL` override.
- `AGENTS.md` "locked" section, `apps/api/README.md`, and
  `docs/Codemap.md` updated in the same change: embeddings stay
  Voyage/`voyage-4-lite`/1024 unchanged; answers default to DeepSeek
  Flash with Haiku selectable when keyed.

## 6. Spoiler-safety notes

Retrieval SQL, the cutoff, `build_prompt`, and question sanitisation are
untouched. The only new surface is prompt *transport* (system as a chat
message vs Anthropic's top-level `system` field), so tests assert both
real clients receive byte-identical `(system, user)` for the same seeded
ask, and the existing cutoff/canary suites run unchanged. Whether Flash
*follows* the anti-speculation rules as reliably as Haiku is a quality
question `live_eval --run` answers; it cannot leak chunks retrieval
already excluded.

## 7. Verification

Backend: DeepSeek client tests mirroring the Anthropic `MockTransport`
suite (key required, request shape, response parsing/rejection); registry
advertising from env keys and fake mode; `/models`; `/ask` unknown-model
422, explicit-model echo, omitted-model default; keyless unknown-show 404
ordering preserved. Web: `fetchModels` and payload coverage in
`api.test.ts`, lint/typecheck, Playwright smoke. Then spoiler suites
first (`test_retrieval.py`, `test_answering.py`, demo eval with db up),
followed by a paid `live_eval --run` once `DEEPSEEK_API_KEY` is set —
flagged to the operator, not run blind.
