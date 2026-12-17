# Real Provider Validation and Tuning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the relevance threshold env-tunable, extend the live evaluation tool with a threshold override and distance reporting, and record a real-provider validation run with explicit tuning decisions.

**Architecture:** `Settings` gains `max_context_distance` (env `MAX_CONTEXT_DISTANCE`, default `0.5`), passed by `POST /ask` to `answer_question` (which already accepts `max_distance`). `live_eval.py` gains `--threshold` and prints per-case target distances. The paid live run is executed manually once and its results/decisions go into `docs/evals/2026-12-17-live-eval.md`.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy/Alembic, httpx, pytest; existing Voyage/DeepSeek/Anthropic clients (no new dependencies).

**Spec:** `docs/superpowers/specs/2026-12-17-production-readiness-design.md` (§6 Item 1)

## Global Constraints

- Spoiler invariant unchanged: `app/retrieval.py`, `app/chunking.py` defaults, `build_prompt`, `SYSTEM_PROMPT`, and the SQL cutoff stay untouched unless a documented live-eval finding requires a chunk-constant change.
- Relevance threshold is relevance-only; it must never be used as the spoiler cutoff.
- Default `MAX_CONTEXT_DISTANCE` stays `0.5` unless live evidence justifies a change.
- No test may call a paid API; live runs are opt-in commands, never pytest.
- Env parsing mirrors existing `_env_int` behavior: blank/invalid values fall back to the default.
- `FAKE_PROVIDERS=1` remains dev-only and untouched.

## Review Focus

- `MAX_CONTEXT_DISTANCE` set to garbage, blank, negative, or above 2: expect fallback to `0.5`, never a crash or a threshold that grounds everything.
- `/ask` with an overridden threshold: expect every retrieve/answer path to use the env value, not the module constant.
- `--threshold` on the live dry-run without `--run`: expect the plan to print the effective threshold and make zero network/DB calls.
- Live grounded case whose target chunk is retrieved but outside the top-3 printout: expect its target distance still reported so tuning is not blind.
- Live run with missing keys or Postgres down: expect exit code 2 and no partial eval-log commit.

## File Structure

- Modify: `apps/api/app/config.py` — `_env_float`/range-checked `MAX_CONTEXT_DISTANCE`, `Settings.max_context_distance`.
- Modify: `apps/api/app/api.py` — pass `max_distance=settings.max_context_distance` to `answer_question`.
- Modify: `apps/api/live_eval.py` — `--threshold`, `effective_threshold`, threshold-aware `evaluate_case`/`run_live`/`print_plan`, target-distance reporting.
- Modify: `apps/api/tests/test_config.py`, `apps/api/tests/test_answering.py`, `apps/api/tests/test_live_eval.py`.
- Create: `docs/evals/2026-12-17-live-eval.md` (live run log + decisions).
- Modify: `.env.example`, `apps/api/README.md`, `AGENTS.md`, `docs/Codemap.md`, `docs/superpowers/README.md` — document the env var, record the run/status.

---

### Task 1: Env-configurable relevance threshold wired through `/ask`

**Files:**
- Modify: `apps/api/app/config.py` (`_env_float`, `Settings`, `from_env`)
- Modify: `apps/api/app/api.py:279-288` (`answer_question` call)
- Test: `apps/api/tests/test_config.py`, `apps/api/tests/test_answering.py`

**Interfaces:**
- Consumes: `answer_question(..., max_distance: float = MAX_CONTEXT_DISTANCE)` (existing).
- Produces: `Settings.max_context_distance: float = 0.5`; `_env_float(name: str, default: float) -> float`; env var `MAX_CONTEXT_DISTANCE`.

- [ ] **Step 1: Write the failing tests**

In `test_config.py`:
- `test_max_context_distance_defaults_to_half`: `monkeypatch.delenv("MAX_CONTEXT_DISTANCE", raising=False)` → `Settings.from_env().max_context_distance == 0.5`.
- `test_max_context_distance_env_override`: `monkeypatch.setenv("MAX_CONTEXT_DISTANCE", "0.35")` → `0.35`.
- Parametrize `("", "  ", "abc", "-0.1", "2.5", "nan")` → `0.5`.

In `test_answering.py`:
- `test_ask_endpoint_passes_configured_max_context_distance(api_client, seeded, monkeypatch)`:
  set `MAX_CONTEXT_DISTANCE="0.25"`, `config.get_settings.cache_clear()`, replace `app.api.answer_question` with a spy returning
  `AnswerResult(answer="ok", insufficient_context=False, citations=(), cutoff=Cutoff(show_slug=show.slug, season=1, episode=1, timestamp_sec=NOW))`
  (import `AnswerResult`, `Cutoff` from `app.answering`; restore via monkeypatch), `client.post("/ask", json=ask_payload(show))`; assert 200 and the spy received `max_distance == 0.25`. Clear the settings cache in a `finally` (or reuse a fixture) so later tests are unaffected.

- [ ] **Step 2: Run to verify failure**

Run: `cd apps/api && uv run pytest tests/test_config.py tests/test_answering.py -k max_context -q`
Expected: FAIL (`Settings` has no `max_context_distance` / attribute error).

- [ ] **Step 3: Implement**

In `config.py`, add `_env_float(name: str, default: float) -> float` (parse `float(os.getenv(name, str(default)))`, `ValueError` → default) and in `from_env` build `max_context_distance` accepting only `0.0 <= value <= 2.0` (NaN/out-of-range → default `0.5`). Add `max_context_distance: float = 0.5` to `Settings`.
In `api.py` `ask`, pass `max_distance=settings.max_context_distance` to `answer_question(...)`.

- [ ] **Step 4: Run to verify pass**

Run: `cd apps/api && uv run pytest tests/test_config.py tests/test_answering.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add apps/api/app/config.py apps/api/app/api.py apps/api/tests/test_config.py apps/api/tests/test_answering.py && git commit -m "make MAX_CONTEXT_DISTANCE env-configurable via settings"`

---

### Task 2: `live_eval --threshold` and target-distance reporting

**Files:**
- Modify: `apps/api/live_eval.py`
- Test: `apps/api/tests/test_live_eval.py`

**Interfaces:**
- Consumes: `Settings.max_context_distance` from Task 1; `answer_question(..., max_distance=...)`.
- Produces:
  - `effective_threshold(override: float | None) -> float` — override when given, else `get_settings().max_context_distance`.
  - `evaluate_case(..., max_distance: float)` — passes `max_distance` to `answer_question`; prints `target distance: d=<x.xxx>` or `target distance: (not in retrieved list)` when `case.target_key` is set.
  - `run_live(*, cleanup: bool, model_id: str | None, threshold: float) -> int`.
  - `print_plan(threshold: float) -> int` — prints `Relevance threshold: <value>`.
  - CLI `--threshold` (float, optional; valid range `0.0..2.0`; invalid via `parser.error`, exit 2).

- [ ] **Step 1: Write the failing tests**

In `test_live_eval.py` (add `monkeypatch`, `config.get_settings.cache_clear()` cleanup where env is touched):
- `test_dry_run_prints_default_threshold`: delete `MAX_CONTEXT_DISTANCE`, run `main([])`, assert output contains `Relevance threshold: 0.5`.
- `test_threshold_override_shows_in_dry_run_and_env_applies`: `main(["--threshold", "0.25"])` → output contains `0.25`, exit 0; with `MAX_CONTEXT_DISTANCE=0.4` and no flag, `effective_threshold(None) == 0.4`.
- `test_invalid_threshold_is_rejected`: parametrize `"-0.1"`, `"2.5"`, `"abc"` → `pytest.raises(SystemExit)` with `code == 2`.

- [ ] **Step 2: Run to verify failure**

Run: `cd apps/api && uv run pytest tests/test_live_eval.py -q`
Expected: FAIL (unknown `--threshold`, missing `effective_threshold`/output line).

- [ ] **Step 3: Implement**

In `live_eval.py`: add `effective_threshold`, thread `max_distance` through `evaluate_case`/`answer_question`; after the existing `top retrieval:` line print the target distance by matching `case.target_key` against `retrieved` citations; print the resolved threshold in `print_plan` and `run_live`; add `--threshold` argparse option with range validation. `main` calls `effective_threshold(args.threshold)` and passes it through.

- [ ] **Step 4: Run to verify pass**

Run: `cd apps/api && uv run pytest tests/test_live_eval.py tests/test_demo_eval.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add apps/api/live_eval.py apps/api/tests/test_live_eval.py && git commit -m "live_eval: --threshold override and target distance reporting"`

---

### Task 3: Run live eval with real providers and record decisions

**Files:**
- Create: `docs/evals/2026-12-17-live-eval.md`
- Modify: `docs/Codemap.md` (Open TODOs), `.env.example`, `apps/api/README.md`, `docs/superpowers/README.md`

**Interfaces:**
- Consumes: root `.env` keys (`VOYAGE_API_KEY`, `DEEPSEEK_API_KEY`; `ANTHROPIC_API_KEY` optional), DB up with migrations, `live_eval --run`.
- Produces: recorded evidence + decisions for threshold (`MAX_CONTEXT_DISTANCE`), chunk constants, and ANN index.

- [ ] **Step 1: Verify prerequisites**

Run: `docker compose up -d db` and `cd apps/api && uv run alembic upgrade head`, then `uv run python -m live_eval` (dry-run) — expect plan printed and `0` exit. Confirm keys are present without printing values (e.g., shell check that `VOYAGE_API_KEY`/`DEEPSEEK_API_KEY` are non-empty via `Settings`/env). If keys are missing, stop here and report the blocker; do not fabricate results.

- [ ] **Step 2: Run the paid live eval for default model**

Run: `cd apps/api && uv run python -m live_eval --run --cleanup`
Capture full output (pass/fail per case, top distances, target distances, answer markers). Expected: all cases pass at threshold `0.5`; any failures are evidence for Task 4.

- [ ] **Step 3: Run for the second provider if keyed**

If `ANTHROPIC_API_KEY` is non-empty: `cd apps/api && uv run python -m live_eval --run --cleanup --model claude-haiku-5-5`. Otherwise record "not run — no Anthropic key" in the log.

- [ ] **Step 4: Write the eval log**

Create `docs/evals/2026-12-17-live-eval.md` with: date, git commit, embedding model (`voyage-4-lite`, 1024 dims), answer models run, threshold used, per-case results and printed distances (verbatim table), and three explicit decisions:
- **Threshold:** keep `0.5` or change it to `<value>` with the observed target/noise distances that justify it.
- **Chunk constants:** keep current `ChunkingConfig` defaults or list the observed failure that requires changing them.
- **ANN index:** keep deferred (state chunk/episode count measured) or state why volume now warrants it.

- [ ] **Step 5: Update docs**

- `.env.example`: add `# MAX_CONTEXT_DISTANCE=0.5` under answer/model settings with one-line explanation (relevance threshold, lower = stricter).
- `apps/api/README.md`: mention `MAX_CONTEXT_DISTANCE` in Auth/ask config notes or the `/ask` section.
- `docs/Codemap.md`: update Open TODOs with the live-eval outcome and link to the log.
- `docs/superpowers/README.md`: ensure the roadmap spec row and item 1 plan link exist (status is finalized in Task 5).

- [ ] **Step 6: Commit**

`git add docs/evals/2026-12-17-live-eval.md .env.example apps/api/README.md docs/Codemap.md docs/superpowers/README.md && git commit -m "record live provider eval and tuning decisions"`

---

### Task 4 (conditional): Apply tuning decision

**Files (only if the live log decides a change):**
- Modify: `apps/api/app/config.py` / `apps/api/app/chunking.py` / `apps/api/app/answering.py` as decided.
- Update: matching tests and `docs/evals/2026-12-17-live-eval.md`.

- [ ] **Step 1: If the log keeps all defaults, skip this task and finish.**

- [ ] **Step 2: For a threshold change**

Update the `max_context_distance` default in `Settings` (and `MAX_CONTEXT_DISTANCE` comment in `answering.py` if it states `0.5`) plus the default assertions in `tests/test_config.py` and `tests/test_live_eval.py`; re-run `cd apps/api && uv run pytest -q` and re-run the live eval at the new default.

- [ ] **Step 3: For a chunk-constant change**

Change `ChunkingConfig` defaults in `apps/api/app/chunking.py`, update affected fixture expectations in `tests/test_chunking.py`/`tests/test_ingestion.py`/`tests/test_demo_eval.py`/`live_eval.py` target keys as needed, and re-run `uv run pytest -q` (spoiler tests first per AGENTS.md) and the live eval.

- [ ] **Step 4: Verify and commit**

Run: `cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest -q`
Commit the tuning change with the updated eval log:
`git add apps/api docs/evals/2026-12-17-live-eval.md && git commit -m "tune relevance threshold from live eval"` (adjust message if chunk constants changed).

---

### Task 5: Final verification and status close

**Files:**
- Modify: `docs/superpowers/README.md`, `docs/Codemap.md`, `docs/superpowers/specs/2026-12-17-production-readiness-design.md` (Status line/item 1 implemented note).

- [ ] **Step 1: Run full API checks**

Run: `cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest -q`
Expected: all pass.

- [ ] **Step 2: Run web checks unaffected by this plan**

Run from repo root: `pnpm --filter web lint && pnpm --filter web typecheck && pnpm --filter web test`
Expected: all pass.

- [ ] **Step 3: Update roadmap index**

Mark item 1 implemented in `docs/superpowers/README.md` with date and commit, update the spec Status line, and note in `docs/Codemap.md` that `MAX_CONTEXT_DISTANCE` is env-tunable and the live eval is recorded.

- [ ] **Step 4: Commit docs**

`git add docs/superpowers/README.md docs/Codemap.md docs/superpowers/specs/2026-12-17-production-readiness-design.md && git commit -m "docs: mark production-readiness item 1 implemented"`
