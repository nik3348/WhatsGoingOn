"""CLI: ingest one subtitle file for a show/season/episode.

Example (from ``apps/api``)::

    uv run python -m app.ingest ../../data/raw/ep01.srt \
        --show-slug demo --show-title "Demo Show" \
        --season 1 --episode 1 --episode-title "Pilot"

Add ``--fake-embedder`` for an offline run with deterministic vectors.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.db import SessionLocal
from app.embeddings import Embedder, FakeEmbedder, VoyageEmbedder
from app.ingestion import ingest_episode
from app.subtitles import parse_file


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        cues = parse_file(args.file)
        embedder = _make_embedder(args.fake_embedder)
        try:
            with SessionLocal() as session:
                result = ingest_episode(
                    session,
                    cues,
                    show_slug=args.show_slug,
                    show_title=args.show_title,
                    season=args.season,
                    episode=args.episode,
                    episode_title=args.episode_title,
                    embedder=embedder,
                )
        finally:
            if isinstance(embedder, VoyageEmbedder):
                embedder.close()
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Ingested {args.show_slug} "
        f"S{args.season:02d}E{args.episode:02d}: "
        f"{result.cue_count} cues, {result.chunk_count} chunks "
        f"(show_id={result.show_id}, episode_id={result.episode_id})"
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ingest",
        description="Ingest a .srt/.vtt subtitle file into cues and chunks.",
    )
    parser.add_argument("file", help="path to a .srt or .vtt file")
    parser.add_argument("--show-slug", required=True)
    parser.add_argument("--show-title", required=True)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--episode", type=int, required=True)
    parser.add_argument("--episode-title", default=None)
    parser.add_argument(
        "--fake-embedder",
        action="store_true",
        help="use deterministic offline embeddings (no Voyage API call)",
    )
    return parser


def _make_embedder(fake: bool) -> Embedder:
    return FakeEmbedder() if fake else VoyageEmbedder()


if __name__ == "__main__":
    raise SystemExit(main())
