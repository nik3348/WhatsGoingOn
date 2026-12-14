"""Group one episode's cues into small, gap-based retrieval chunks.

A chunk never spans an episode: callers pass only one episode's cues, and
:func:`chunk_cues` keeps no cross-call state. Each chunk's ``end_sec`` is
the **maximum** cue end in the chunk (not merely the last cue's end), so an
overlapping or out-of-order cue can never understate the retrieval cutoff
(AGENTS.md → "Spoiler invariant"). Cues are processed in chronological
order; identical timings keep their relative order.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from app.subtitles import ParsedCue

# Defaults are pinned by tests. Tune them here, not at call sites.
DEFAULT_MAX_GAP_SEC: Final = 1.5
DEFAULT_MAX_DURATION_SEC: Final = 30.0
DEFAULT_MAX_CHARS: Final = 500

# Timings are millisecond-precision floats. Subtracting two such floats can
# land a hair below an exact threshold; this epsilon restores the intended
# inclusive comparison without blurring a whole millisecond.
_EPSILON: Final = 1e-9


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    """Limits that force a chunk boundary.

    A cue starts a new chunk when the gap from the previous cue is at
    least ``max_gap_sec``, when adding it would make the chunk span reach
    ``max_duration_sec``, or when adding it would make the joined text
    reach ``max_chars``. A single cue that alone exceeds a limit is kept
    whole; cues are never split or trimmed.
    """

    max_gap_sec: float = DEFAULT_MAX_GAP_SEC
    max_duration_sec: float = DEFAULT_MAX_DURATION_SEC
    max_chars: int = DEFAULT_MAX_CHARS


DEFAULT_CHUNKING_CONFIG: Final = ChunkingConfig()


@dataclass(frozen=True, slots=True)
class Chunk:
    """A chunk of consecutive cues from a single episode."""

    start_sec: float
    end_sec: float
    text: str


def chunk_cues(
    cues: Sequence[ParsedCue],
    config: ChunkingConfig = DEFAULT_CHUNKING_CONFIG,
) -> list[Chunk]:
    """Return chunks for one episode's cues, preserving cue boundaries."""
    chunks: list[Chunk] = []
    current: list[ParsedCue] = []

    for cue in sorted(cues, key=lambda item: (item.start_sec, item.end_sec)):
        if current and _must_split(current, cue, config):
            chunks.append(_build_chunk(current))
            current = []
        current.append(cue)

    if current:
        chunks.append(_build_chunk(current))
    return chunks


def _must_split(
    current: Sequence[ParsedCue],
    cue: ParsedCue,
    config: ChunkingConfig,
) -> bool:
    first = current[0]
    current_end = max(item.end_sec for item in current)

    if cue.start_sec - current_end >= config.max_gap_sec - _EPSILON:
        return True
    if max(current_end, cue.end_sec) - first.start_sec >= (
        config.max_duration_sec - _EPSILON
    ):
        return True

    joined_length = _joined_length(current)
    return joined_length + 1 + len(cue.text) >= config.max_chars


def _joined_length(cues: Sequence[ParsedCue]) -> int:
    if not cues:
        return 0
    return sum(len(cue.text) for cue in cues) + len(cues) - 1


def _build_chunk(cues: Sequence[ParsedCue]) -> Chunk:
    return Chunk(
        start_sec=min(cue.start_sec for cue in cues),
        end_sec=max(cue.end_sec for cue in cues),
        text="\n".join(cue.text for cue in cues),
    )
