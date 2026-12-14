---
description: Prune dead code and scratch notes, then run lint, typecheck, and tests
agent: build
---

Do a cleanup pass over $ARGUMENTS (or the whole repo if no argument given):

1. Find dead code, unused imports/exports, stray scratch/debug notes, and
   leftover `console.log`/`debugger` (TS) or `breakpoint()`/`pdb` (Python).
   Confirm each item is truly unused (search references) before deleting.
2. Delete only what you confirmed dead. Keep changes mechanical; do not
   refactor behavior in a cleanup pass.
3. Run the canonical verification order from AGENTS.md: lint, then
   typecheck, then tests. If a suite cannot run yet (not scaffolded), say
   so explicitly instead of reporting success.
4. If retrieval, prompting, or chunking code was touched, also run the
   spoiler-leakage tests and note the result.
5. Report a short list: removed items (file:line), suites run with pass/fail,
   and anything you deliberately left alone and why.
