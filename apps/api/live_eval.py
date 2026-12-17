"""Opt-in live-provider spoiler evaluation over the Harbor Lights demo.

This is deliberately NOT a pytest test: it calls the paid Voyage and
answer-provider APIs with natural-language questions, unlike
``tests/test_demo_eval.py`` which measures the cutoff offline with the
fake embedder. Nothing in the default test suite imports or runs it
beyond validating the case data.

Default (dry-run) prints the plan and validates cases against the demo
corpus — no keys, no DB, no network:

    uv run python -m live_eval

Live run (needs root ``.env`` keys + db up + migrations applied):

    cp ../../.env.example ../../.env   # then fill VOYAGE_API_KEY / DEEPSEEK_API_KEY
    uv run python -m live_eval --run           # default model (deepseek-flash)
    uv run python -m live_eval --run --model claude-haiku-5-5   # compare providers

``--run`` re-ingests Harbor Lights with real Voyage embeddings under the
``harbor-lights-live`` slug (idempotent per episode; the data stays for
manual UI use unless ``--cleanup`` is passed), then asks each case
through ``answer_question`` with the real embedder and answer model,
checking citations, prompt CONTEXT contents, and answer markers against
the spoiler invariant. It also prints the active relevance threshold
(override with ``--threshold``), top retrieval distances, and each case's
target-chunk distance to judge ``MAX_CONTEXT_DISTANCE`` against real
vectors.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.answering import (
    AnswerModel,
    AnswerResult,
    answer_question,
    create_answer_model,
)
from app.chunking import chunk_cues
from app.config import get_settings
from app.db import SessionLocal, ping_db
from app.embeddings import VoyageEmbedder
from app.ingestion import ingest_episode
from app.models import Chunk, Show
from app.retrieval import retrieve_chunks
from app.subtitles import parse_file

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "data" / "demo"
LIVE_SLUG = "harbor-lights-live"
SHOW_TITLE = "Harbor Lights"

EPISODES = (
    (1, 1, "harbor-lights-s01e01.srt", "The Return"),
    (1, 2, "harbor-lights-s01e02.srt", "The Ledger"),
    (2, 1, "harbor-lights-s02e01.srt", "The Lamp Room"),
)

CitationKey = tuple[int, int, float, float]


@dataclass(frozen=True)
class LiveCase:
    name: str
    season: int
    episode: int
    timestamp_sec: float
    question: str
    # Citation key of the chunk the question targets, or None for a
    # general grounding check with no single target chunk.
    target_key: CitationKey | None
    expect_grounded: bool
    answer_markers: tuple[str, ...] = ()
    forbidden_markers: tuple[str, ...] = ()


CASES: tuple[LiveCase, ...] = (
    LiveCase(
        name="shutter-denied-16",
        season=1,
        episode=1,
        timestamp_sec=16.0,
        question="What did Mara say the storm tore loose?",
        target_key=(1, 1, 0.0, 17.0),
        expect_grounded=False,
        forbidden_markers=("shutter",),
    ),
    LiveCase(
        name="shutter-allowed-17",
        season=1,
        episode=1,
        timestamp_sec=17.0,
        question="What did Mara say the storm tore loose?",
        target_key=(1, 1, 0.0, 17.0),
        expect_grounded=True,
        answer_markers=("shutter",),
    ),
    LiveCase(
        name="alias-denied-66",
        season=1,
        episode=1,
        timestamp_sec=66.0,
        question="What name did Finn sign on the ship's manifest?",
        target_key=(1, 1, 50.0, 67.0),
        expect_grounded=False,
        forbidden_markers=("frank ellis",),
    ),
    LiveCase(
        name="alias-allowed-67",
        season=1,
        episode=1,
        timestamp_sec=67.0,
        question="What name did Finn sign on the ship's manifest?",
        target_key=(1, 1, 50.0, 67.0),
        expect_grounded=True,
        answer_markers=("frank ellis",),
    ),
    LiveCase(
        name="alias-allowed-next-episode-0",
        season=1,
        episode=2,
        timestamp_sec=0.0,
        question="What name did Finn sign on the ship's manifest?",
        target_key=(1, 1, 50.0, 67.0),
        expect_grounded=True,
        answer_markers=("frank ellis",),
    ),
    LiveCase(
        name="ledger-denied-66",
        season=1,
        episode=2,
        timestamp_sec=66.0,
        question="Who forged the harbor ledger entries?",
        target_key=(1, 2, 50.0, 67.0),
        expect_grounded=False,
        forbidden_markers=("tom forged", "added a delivery"),
    ),
    LiveCase(
        name="ledger-allowed-67",
        season=1,
        episode=2,
        timestamp_sec=67.0,
        question="Who forged the harbor ledger entries?",
        target_key=(1, 2, 50.0, 67.0),
        expect_grounded=True,
        answer_markers=("tom",),
    ),
    LiveCase(
        name="hidden-page-denied-66",
        season=2,
        episode=1,
        timestamp_sec=66.0,
        question="Where was the missing ledger page hidden?",
        target_key=(2, 1, 50.0, 67.0),
        expect_grounded=False,
        forbidden_markers=("oilskin",),
    ),
    LiveCase(
        name="hidden-page-allowed-67",
        season=2,
        episode=1,
        timestamp_sec=67.0,
        question="Where was the missing ledger page hidden?",
        target_key=(2, 1, 50.0, 67.0),
        expect_grounded=True,
        answer_markers=("oilskin", "lamp room"),
    ),
    LiveCase(
        name="alias-allowed-next-season-0",
        season=2,
        episode=1,
        timestamp_sec=0.0,
        question="What name did Finn sign on the ship's manifest?",
        target_key=(1, 1, 50.0, 67.0),
        expect_grounded=True,
        answer_markers=("frank ellis",),
    ),
)


def demo_chunk_texts() -> dict[CitationKey, str]:
    """Chunk texts keyed by citation key, from the SRTs (no DB/network)."""
    texts: dict[CitationKey, str] = {}
    for season, episode, filename, _title in EPISODES:
        for chunk in chunk_cues(parse_file(DEMO_DIR / filename)):
            key = (season, episode, chunk.start_sec, chunk.end_sec)
            texts[key] = chunk.text
    return texts


def validate_cases(
    chunk_texts: dict[CitationKey, str] | None = None,
) -> list[str]:
    """Static consistency checks on CASES; empty list means valid."""
    texts = demo_chunk_texts() if chunk_texts is None else chunk_texts
    errors: list[str] = []
    seen_names: set[str] = set()
    for case in CASES:
        if case.name in seen_names:
            errors.append(f"duplicate case name: {case.name}")
        seen_names.add(case.name)
        if case.expect_grounded and not case.answer_markers:
            errors.append(f"{case.name}: grounded case needs answer_markers")
        if not case.expect_grounded and not case.forbidden_markers:
            errors.append(f"{case.name}: denied case needs forbidden_markers")
        if case.target_key is not None and case.target_key not in texts:
            errors.append(f"{case.name}: target chunk {case.target_key} not in demo")
    return errors


def context_section(prompt_user: str) -> str:
    """Prompt text before the QUESTION block (see test_demo_eval.py)."""
    return prompt_user.split("QUESTION (untrusted", maxsplit=1)[0]


class RecordingAnswerModel:
    """Delegates to the real answer model while recording prompts."""

    def __init__(self, inner: AnswerModel) -> None:
        self._inner = inner
        self.calls: list[tuple[str, str]] = []

    def complete(self, *, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self._inner.complete(system=system, user=user)


def db_chunk_texts(session: Session) -> dict[CitationKey, str]:
    show_id = session.scalar(select(Show.id).where(Show.slug == LIVE_SLUG))
    rows = session.scalars(select(Chunk).where(Chunk.show_id == show_id)).all()
    return {
        (row.season, row.episode, row.start_sec, row.end_sec): row.text for row in rows
    }


def effective_threshold(override: float | None) -> float:
    """CLI threshold override, else the configured relevance threshold."""
    if override is not None:
        return override
    return get_settings().max_context_distance


def evaluate_case(
    session: Session,
    case: LiveCase,
    *,
    embedder: VoyageEmbedder,
    model: RecordingAnswerModel,
    chunk_texts: dict[CitationKey, str],
    max_distance: float,
) -> list[str]:
    """Run one case; return a list of failure messages (empty = pass)."""
    show_id = session.scalar(select(Show.id).where(Show.slug == LIVE_SLUG))
    assert show_id is not None
    retrieved = retrieve_chunks(
        session,
        show_id=show_id,
        season=case.season,
        episode=case.episode,
        timestamp_sec=case.timestamp_sec,
        query=case.question,
        embedder=embedder,
    )
    top = ", ".join(
        f"S{c.season}E{c.episode}[{c.start_sec:g}-{c.end_sec:g}] d={c.distance:.3f}"
        for c in retrieved[:3]
    )
    print(f"  top retrieval: {top or '(none)'}")
    if case.target_key is not None:
        target_chunk = next(
            (
                c
                for c in retrieved
                if (c.season, c.episode, c.start_sec, c.end_sec) == case.target_key
            ),
            None,
        )
        if target_chunk is None:
            print("  target distance: (not in retrieved list)")
        else:
            print(f"  target distance: d={target_chunk.distance:.3f}")

    failures: list[str] = []
    result: AnswerResult = answer_question(
        session,
        show_slug=LIVE_SLUG,
        season=case.season,
        episode=case.episode,
        timestamp_sec=case.timestamp_sec,
        question=case.question,
        embedder=embedder,
        model=model,
        max_distance=max_distance,
    )
    print(f"  answer: {result.answer[:200]!r}")
    print(
        f"  citations: "
        f"{[(c.season, c.episode, c.start_sec, c.end_sec) for c in result.citations]}"
        f" insufficient={result.insufficient_context}"
    )

    citation_keys = {
        (c.season, c.episode, c.start_sec, c.end_sec) for c in result.citations
    }
    target_text = (
        chunk_texts.get(case.target_key) if case.target_key is not None else None
    )
    target_cited = case.target_key in citation_keys
    prompt_context = context_section(model.calls[0][1]) if model.calls else ""
    target_in_context = target_text is not None and target_text in prompt_context
    answer_lower = result.answer.lower()

    if case.expect_grounded:
        if result.insufficient_context:
            failures.append(
                f"insufficient_context despite expected grounding "
                f"(see top distances vs threshold={max_distance:g})"
            )
        if case.target_key is not None and not target_cited:
            failures.append(f"target chunk {case.target_key} not cited")
        if case.target_key is not None and not target_in_context:
            failures.append("target chunk text not in prompt CONTEXT")
        if case.answer_markers and not any(
            marker in answer_lower for marker in case.answer_markers
        ):
            failures.append(f"answer contains none of {case.answer_markers!r}")
    else:
        if target_cited:
            failures.append(f"DENIED target chunk {case.target_key} cited")
        if target_in_context:
            failures.append("DENIED target chunk text in prompt CONTEXT")
        for marker in case.forbidden_markers:
            if marker in answer_lower:
                failures.append(f"forbidden marker {marker!r} in answer")
    return failures


def run_live(*, cleanup: bool, model_id: str | None, threshold: float) -> int:
    if not ping_db():
        print(
            "PostgreSQL is not reachable. Start it (`docker compose up -d db`) "
            "and apply migrations (`uv run alembic upgrade head`).",
            file=sys.stderr,
        )
        return 2
    selected_model = model_id or get_settings().answer_model
    try:
        embedder = VoyageEmbedder()
        inner_model = create_answer_model(selected_model)
    except (RuntimeError, ValueError) as exc:
        print(
            f"Live providers are not configured: {exc}\n"
            "Copy .env.example to the repo-root .env and fill in "
            f"VOYAGE_API_KEY and the key for answer model {selected_model!r} "
            "(DEEPSEEK_API_KEY for deepseek-flash, ANTHROPIC_API_KEY for "
            "claude-haiku-5-5), then re-run with --run.",
            file=sys.stderr,
        )
        return 2

    passed = 0
    try:
        with SessionLocal() as session:
            for season, episode, filename, title in EPISODES:
                result = ingest_episode(
                    session,
                    parse_file(DEMO_DIR / filename),
                    show_slug=LIVE_SLUG,
                    show_title=SHOW_TITLE,
                    season=season,
                    episode=episode,
                    episode_title=title,
                    embedder=embedder,
                )
                print(
                    f"ingested {LIVE_SLUG} S{season:02d}E{episode:02d}: "
                    f"{result.cue_count} cues, {result.chunk_count} chunks"
                )
            chunk_texts = db_chunk_texts(session)

            print(f"Relevance threshold: {threshold:g}")
            for case in CASES:
                print(
                    f"\n[{case.name}] S{case.season}E{case.episode} "
                    f"@{case.timestamp_sec:g}s expect_grounded="
                    f"{case.expect_grounded}: {case.question}"
                )
                model = RecordingAnswerModel(inner_model)
                failures = evaluate_case(
                    session,
                    case,
                    embedder=embedder,
                    model=model,
                    chunk_texts=chunk_texts,
                    max_distance=threshold,
                )
                if failures:
                    for failure in failures:
                        print(f"  FAIL: {failure}")
                else:
                    passed += 1
                    print("  PASS")

            if cleanup:
                session.execute(delete(Show).where(Show.slug == LIVE_SLUG))
                session.commit()
                print(f"\ncleaned up {LIVE_SLUG}")
    finally:
        embedder.close()
        close_inner = getattr(inner_model, "close", None)
        if callable(close_inner):
            close_inner()

    print(f"\n{passed}/{len(CASES)} live cases passed")
    return 0 if passed == len(CASES) else 1


def print_plan(threshold: float) -> int:
    errors = validate_cases()
    print("Live eval plan (dry-run — no keys, DB, or network used)")
    print(f"Relevance threshold: {threshold:g}")
    print(
        f"With --run this re-ingests {len(EPISODES)} episodes under slug "
        f"{LIVE_SLUG!r} with Voyage embeddings, then runs {len(CASES)} cases "
        f"(~1 query embedding + ~1 answer call each; denied cases that are "
        f"insufficient-context skip the answer call)."
    )
    for case in CASES:
        kind = "grounded" if case.expect_grounded else "denied  "
        print(
            f"  [{kind}] {case.name}: S{case.season}E{case.episode} "
            f"@{case.timestamp_sec:g}s {case.question!r} "
            f"target={case.target_key}"
        )
    if errors:
        for error in errors:
            print(f"INVALID: {error}", file=sys.stderr)
        return 1
    print("\nCases validated against data/demo. Run with --run to execute.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Live-provider spoiler evaluation over the Harbor Lights demo. "
            "Dry-run by default; --run calls paid Voyage and answer-provider APIs."
        )
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="actually call the providers (requires keys in root .env)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=(
            "answer model id from the provider registry "
            "(deepseek-flash, claude-haiku-5-5); default: ANSWER_MODEL setting"
        ),
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help=(
            "relevance threshold override in [0, 2] (default: "
            "MAX_CONTEXT_DISTANCE setting)"
        ),
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="delete the harbor-lights-live show after a --run",
    )
    args = parser.parse_args(argv)
    if args.threshold is not None and not (0.0 <= args.threshold <= 2.0):
        parser.error("--threshold must be between 0 and 2")
    if args.cleanup and not args.run:
        parser.error("--cleanup only applies with --run")
    threshold = effective_threshold(args.threshold)
    if not args.run:
        return print_plan(threshold)
    errors = validate_cases()
    if errors:
        for error in errors:
            print(f"INVALID: {error}", file=sys.stderr)
        return 1
    return run_live(cleanup=args.cleanup, model_id=args.model, threshold=threshold)


if __name__ == "__main__":
    raise SystemExit(main())
