# Transcript Context Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answer from the whole spoiler-safe transcript instead of a few closest chunks.

**Architecture:** `load_transcript` returns allowed chunks newest-first up to a size budget; `answer_question` adds vector search only when that is incomplete. The model marks the excerpts it used and the server turns those into citations.

**Tech Stack:** FastAPI, SQLAlchemy 2, pgvector, pytest (inside `apps/api`).

**Spec:** `docs/superpowers/specs/2026-12-28-transcript-context-design.md`

## Global Constraints

- Every path filters with `cutoff_predicate` in SQL before ranking or limiting.
- No test calls a paid API. No new dependency, no migration.
- `MAX_TRANSCRIPT_CHARS` default `400000`; invalid or below 1 falls back.

## Review Focus

- One chunk larger than the budget: the current scene is still sent (Task 2).
- Viewer at second 0 of a later episode: earlier episodes are sent (Task 3 sweep).
- Model cites a number that does not exist: ignored, not an error (Task 3).
- Model gives no markers: answer shown with no citations (Task 3).
- Short show with no Voyage key: still answers (Task 3).

### Task 1: Label vectors by embedder

**Files:** `app/embeddings.py`, `app/ingestion.py`, `app/retrieval.py`, `app/api.py`; tests `test_ingestion.py`, `test_retrieval.py`, `test_answering.py`, `test_demo_eval.py`

**Produces:** `Embedder.model: str` (read-only property); `FAKE_EMBEDDING_MODEL = "fake"`.

- [ ] Test: ingesting with `FakeEmbedder` stores `embedding_model == "fake"`; a query from an embedder with another `model` returns no chunks.
- [ ] Run `uv run pytest tests/test_ingestion.py tests/test_retrieval.py`; expect those to fail.
- [ ] Implement; store and filter on `embedder.model`.
- [ ] Run the full suite; expect pass. Commit.

### Task 2: `load_transcript`

**Files:** `app/retrieval.py`, `tests/test_retrieval.py`

**Produces:**
- `AllowedChunk(id, season, episode, start_sec, end_sec, text)`; `RetrievedChunk(AllowedChunk)` adds `distance`.
- `Transcript(chunks: tuple[AllowedChunk, ...], complete: bool)`
- `load_transcript(session, *, show_id, season, episode, timestamp_sec, max_chars) -> Transcript`
- `retrieve_chunks(..., exclude_ids: Collection[int] = ())`

- [ ] Tests: returns exactly the allowed canaries, in story order; a tiny budget keeps only the newest chunk with `complete=False`; future chunks neither use budget nor affect `complete`; `exclude_ids` applies before `LIMIT`; bad positions and `max_chars < 1` raise `ValueError`.
- [ ] Run; expect import failure.
- [ ] Implement with window functions over the filtered rows: a chunk is kept when the total of *newer* chunks is below `max_chars`. Do not select embeddings.
- [ ] Run; expect pass. Commit.

### Task 3: Answer from the transcript

**Files:** `app/answering.py`, `app/config.py`, `app/api.py`, `live_eval.py`, their tests, `tests/test_demo_eval.py`

**Consumes:** Task 2. **Produces:** `answer_question(..., max_transcript_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS)`; `extract_citations(answer, chunks) -> tuple[str, tuple[AllowedChunk, ...]]`; `Settings.max_transcript_chars`.

- [ ] Tests: unrelated question still reaches the model with all allowed chunks and no canary; complete transcript makes no embedding call; over-budget adds older matches and the omission note; marker parsing for `[1]`, `[1, 2]`, `[1-3]`, `[99]` and none; fixed refusal sets `insufficient_context`; sweep at full and tiny budgets.
- [ ] Run; expect failures.
- [ ] Implement; remove `MAX_CONTEXT_DISTANCE` and `--threshold`.
- [ ] Run ruff, mypy and pytest; expect clean. Commit.

### Task 4: Docs and browser smoke test

**Files:** `AGENTS.md`, `docs/Codemap.md`, `docs/superpowers/README.md`, `apps/api/README.md`, `data/demo/README.md`, `.env.example`

- [ ] Update every mention of the threshold, citations and fake-vector matching.
- [ ] Run the Playwright smoke test; expect 3 passed. Commit.
