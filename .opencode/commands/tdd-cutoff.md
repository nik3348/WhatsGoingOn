---
description: TDD workflow for spoiler-cutoff work — failing boundary tests first, then implement
agent: build
---

Work on $ARGUMENTS using strict test-first order:

1. Load the `spoiler-guard` skill and re-read the cutoff invariant in AGENTS.md.
2. Write or update failing tests FIRST, covering: same-episode chunk with
   `end_sec == now` (allowed), `end_sec == now + 1` (denied), a chunk spanning
   `now` (denied), next episode from second 0 (denied), next season (denied),
   and previous episode (allowed). Use canary marker text in future chunks
   and assert it never reaches retrieved context or the answer.
3. Run those tests and show them failing for the expected reason.
4. Implement the minimal change so they pass. The bound must be enforced in
   SQL before vector ranking/LIMIT, on `end_sec <= timestamp_sec`.
5. Run lint, then typecheck, then the full test suite (spoiler tests first).
6. Report: tests added, the exact filter/query changed, and any leakage path
   you checked but did not find. Do not weaken a test to make it pass; if a
   test expectation conflicts with AGENTS.md, stop and surface the conflict.
