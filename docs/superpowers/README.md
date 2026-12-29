# Specs and plans (SDD index)

Spec-driven work lives here: `specs/YYYY-MM-DD-<slug>-design.md` →
`plans/YYYY-MM-DD-<slug>.md`. Lifecycle: **draft → approved →
implemented** (date + commit recorded here and in the spec's Status
line). When a plan lands squashed or reordered, note that here instead
of retro-ticking its checkboxes, which stay frozen as written.

| Work | Spec | Plan | Status |
|---|---|---|---|
| Auth: guest taste, Google sign-in, per-identity caps | `specs/2026-12-16-auth-design.md` | `plans/2026-12-16-authentication.md` | Implemented 2026-12-16, commit `37002cd` (squashed from 16 per-task commits) |
| Audit must-fix (provider 503s, rate limiting, Postgres bind) | none — the plan is the spec (audit findings reproduced in its Goal/Constraints) | `plans/2026-12-16-audit-must-fix.md` | Tasks 1 & 3 implemented 2026-12-16, commit `37002cd`; Task 2 superseded by the auth design above |
| Model picker: DeepSeek Flash default, viewer-selectable answers | `specs/2026-12-16-model-picker-design.md` | `plans/2026-12-16-model-picker.md` | Implemented 2026-12-16, commit `2b9cd1b` (docs; feature + review-fix commits on `feature/model-picker`, see git log) |
| Production readiness roadmap (items 1–8) | `specs/2026-12-17-production-readiness-design.md` | Item 1: `plans/2026-12-17-real-provider-validation.md` | Spec approved 2026-12-17; item 1 implemented 2026-12-17 (commits `19516a8`..`2456313`; live eval 10/10, threshold 0.55); items 2–8 planned as each starts |
| Transcript context: answer from the whole allowed transcript | `specs/2026-12-28-transcript-context-design.md` | `plans/2026-12-28-transcript-context.md` | Implemented 2026-12-28, commits `e1c0f43`..`4e2ae02`; live eval 11/11. Removes item 1's threshold |
| Viewer UI: place sentence, one-tap questions, cited lines | `specs/2026-12-28-viewer-ui-design.md` | `plans/2026-12-28-viewer-ui.md` | Implemented 2026-12-28, commits `c8a2d61`..`d698757` |
| Fetch subtitles for any show | `specs/2026-12-28-fetch-subtitles-design.md` | `plans/2026-12-28-fetch-subtitles.md` | Implemented 2026-12-28, commit `ec3bea5`; checked against a real show (Severance S1E1–2) |
| Asking flow: fixed ask bar, change panel, folded extras | `specs/2026-12-29-asking-flow-design.md` | `plans/2026-12-29-asking-flow.md` | Implemented 2026-12-29, commits `0ba4717`..`b41c5fe`; phone keyboard checked on a real phone |
| "What do I need to know?" before an episode, with summaries for long shows | `specs/2026-12-29-before-you-start-design.md` | `plans/2026-12-29-before-you-start.md` | Implemented 2026-12-29, commits `6947385`..`91a74cb`; live eval 11/11. Open: real recaps cite no lines, and a search rate limit can fail an ask |

Steps 0–5 (schema, ingestion, retrieval, `/ask`, web UI, demo eval)
predate this index; their standing spec is `AGENTS.md` plus the test
suites, checkpointed in `docs/Codemap.md`.
