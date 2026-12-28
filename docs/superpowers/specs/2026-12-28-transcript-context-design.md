# Transcript Context Design

Status: approved 2026-12-28; implemented 2026-12-28 (commits `e1c0f43`..`4e2ae02`).
Live eval 11/11: `docs/evals/2026-12-28-transcript-eval.md`.

## Why

`/ask` nearly always answered "not enough information". It searched for the
8 closest chunks and dropped any beyond a fixed cosine distance. Broad
questions ("what is going on here?") resemble no line of dialogue, the
search ignores the viewer's position, and fake vectors never match at all
(closest measured distance 0.924 against a 0.55 threshold).

## Design

- **Context:** the model gets every chunk the spoiler cutoff allows, in
  story order, up to `MAX_TRANSCRIPT_CHARS` (default 400,000 characters
  including per-chunk headers, roughly 100k tokens).
- **Long shows:** over the budget, keep the most recent chunks and add the
  40 closest older chunks by vector search. Say in the prompt that earlier
  dialogue is omitted. Under the budget, asking needs no embedding call.
- **Cutoff:** both paths use `cutoff_predicate` inside the SQL, before the
  running total, ranking and `LIMIT`. The invariant is unchanged.
- **Refusals:** `MAX_CONTEXT_DISTANCE` is removed. With no allowed chunk the
  fixed answer is returned without a model call. Otherwise the model decides,
  and uses that same fixed sentence when the context has nothing relevant.
- **Citations:** excerpts are numbered; the model marks the ones it used
  (`[3]`, `[3, 5]`, `[3-5]`). The server maps the markers to citations and
  strips them from the answer. Unknown numbers are ignored.
- **Vector labels:** each embedder has a `model` name, stored on ingest and
  matched on search. Fake vectors are labelled `fake`.

## Not included

UI changes, speaker detection, summaries, a reranker, conversation history,
and any change to chunking.

## Known limits

- A chunk still in progress at the viewer's position is withheld, so the
  last few seconds (at most about 30) can be missing.
- Only the prompt stops a model using what it already knows of a famous show.
- Worst-case input cost per question rises from about 1k to 100k tokens.
