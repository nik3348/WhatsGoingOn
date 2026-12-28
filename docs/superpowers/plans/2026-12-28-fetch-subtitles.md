# Fetch Subtitles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Any show can be picked and asked about; the app gets the subtitles.

**Architecture:** `app/tvmaze.py` and `app/opensubtitles.py` are thin httpx clients. `app/library.py` owns adding shows, fetching one episode, and catching up. `/ask` calls it before `answer_question`. Unfetched episodes are ordinary `Episode` rows with `subtitles = "wanted"`, so the picker needs no new shape.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, httpx; React. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-28-fetch-subtitles-design.md`

## Global Constraints

- Margin 30 s until confirmed; 3 downloads kept back; 3 tries per episode; missing episodes retried after 1 day.
- Titles and summaries from TVmaze are never stored or returned, except show title and year.
- Never log keys, passwords or provider response bodies.

## Review Focus

- Subtitle file missing a blank line between cues: the later line must not join the earlier cue (Task 1).
- Asking twice at once on a new episode: one download (Task 3, row lock).
- Double tap on a timing correction: moves once (Task 3).
- Earlier episode with no subtitles: answered anyway, and says so (Task 3).
- Limit reached on the current episode: clear message, question kept (Tasks 3, 4).

### Task 1: Tolerant SRT reader
**Produces:** `parse_srt_lenient(content: str) -> list[ParsedCue]` in `app/subtitles.py`. A timing line starts a cue; a lone number just before a timing line is its index; empty or backwards cues are dropped.
- [ ] Tests: missing separator, blank line inside text, empty cue, backwards cue, no cues raises.
- [ ] Implement, run, commit.

### Task 2: Provider clients
**Produces:** `tvmaze.TvMazeClient.search(query) -> list[FoundShow]`, `.show(tvmaze_id) -> ShowDetails | None`; `opensubtitles.OpenSubtitlesClient.find(imdb_id, season, episode) -> list[int]`, `.download(file_id) -> str`, `.remaining: int | None`; errors `SubtitleSourceError(RuntimeError)`, `DownloadLimitError(SubtitleSourceError)`. Fakes for `FAKE_PROVIDERS=1`.
- [ ] Tests with `httpx.MockTransport`: file choice, headers, credentials never sent to the file host, 406 is the limit, unaired and special episodes left out.
- [ ] Implement, run, commit.

### Task 3: Library, `/ask`, `/shows/search`, `POST /shows`, `POST /timing`
**Produces:** migration `0004_fetched_subtitles` (`shows.imdb_id`; `episodes.subtitles`, `subtitles_checked_at`, `runtime_min`, `timing_confirmed`); `AskResponse.timing {chunk_id, start_sec, text, confirmed} | null`, `earlier_waiting`, `earlier_missing`; error reasons `no_subtitles`, `download_limit`, `subtitles_unavailable`; `EpisodeSummary.ready`.
- [ ] Spoiler tests: margin applies, confirming lifts it, canary at `now + 1` after a shift, catch-up never fetches the current-or-later episodes.
- [ ] Implement, run all API tests, commit.

### Task 4: Page
**Produces:** `components/FindShow.tsx`, `components/TimingCheck.tsx`.
- [ ] Browser test: find a show, ask, confirm timing.
- [ ] Implement, run lint, types, unit, build and browser tests, screenshots; commit.

### Task 5: Real check and docs
- [ ] With the owner's key: one real show end to end. Update AGENTS.md, Codemap, README, `.env.example`, index.
