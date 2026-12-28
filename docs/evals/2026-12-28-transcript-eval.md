# Live Provider Eval — 2026-12-28 (transcript context)

Branch `transcript-context`, `uv run python -m live_eval --run`, Harbor
Lights demo (12 chunks), `deepseek-flash`. `claude-haiku-5-5` not run (no key).

- 11/11 passed, including the new broad case "What is going on here?".
- 11/11 passed again after a prompt wording change (no more "the context
  doesn't say" in answers).
- Three free-form questions through `/ask` took 0.8–1.0s. "What happens next?"
  was declined without a leak.

Not covered: a real show, a transcript near the size budget, and the
over-budget path with real vectors.
