"""Chunker tests: pinned limits, split rules, and exact cutoff ends."""

from app.chunking import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_DURATION_SEC,
    DEFAULT_MAX_GAP_SEC,
    Chunk,
    ChunkingConfig,
    chunk_cues,
)
from app.subtitles import ParsedCue


def cue(start_sec: float, end_sec: float, text: str = "line") -> ParsedCue:
    return ParsedCue(start_sec=start_sec, end_sec=end_sec, text=text)


def test_default_chunking_limits_are_pinned() -> None:
    config = ChunkingConfig()

    assert DEFAULT_MAX_GAP_SEC == 1.5
    assert DEFAULT_MAX_DURATION_SEC == 30.0
    assert DEFAULT_MAX_CHARS == 500
    assert config.max_gap_sec == 1.5
    assert config.max_duration_sec == 30.0
    assert config.max_chars == 500


def test_gap_at_threshold_splits_chunks() -> None:
    cues = [cue(0.0, 1.0, "first"), cue(2.5, 3.0, "second")]

    chunks = chunk_cues(cues)

    assert len(chunks) == 2
    assert [chunk.text for chunk in chunks] == ["first", "second"]


def test_gap_below_threshold_keeps_one_chunk() -> None:
    cues = [cue(0.0, 1.0, "first"), cue(2.499, 3.0, "second")]

    chunks = chunk_cues(cues)

    assert chunks == [Chunk(0.0, 3.0, "first\nsecond")]


def test_gap_at_threshold_survives_millisecond_float_error() -> None:
    cues = [cue(0.0, 0.502, "first"), cue(2.002, 2.5, "second")]

    chunks = chunk_cues(cues)

    assert len(chunks) == 2


def test_duration_at_threshold_survives_millisecond_float_error() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=30.0,
        max_chars=10_000,
    )
    cues = [cue(2.001, 3.0, "a"), cue(3.0, 32.001, "b")]

    chunks = chunk_cues(cues, config)

    assert len(chunks) == 2


def test_duration_at_threshold_splits_chunks() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=30.0,
        max_chars=10_000,
    )
    cues = [cue(0.0, 10.0, "a"), cue(10.0, 20.0, "b"), cue(20.0, 30.0, "c")]

    chunks = chunk_cues(cues, config)

    assert chunks == [Chunk(0.0, 20.0, "a\nb"), Chunk(20.0, 30.0, "c")]


def test_single_cue_longer_than_duration_is_kept_whole() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=30.0,
        max_chars=10_000,
    )

    chunks = chunk_cues([cue(0.0, 45.0, "long"), cue(45.0, 46.0, "next")], config)

    assert chunks == [Chunk(0.0, 45.0, "long"), Chunk(45.0, 46.0, "next")]


def test_text_length_at_threshold_splits_chunks() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=1000.0,
        max_chars=10,
    )
    cues = [cue(0.0, 1.0, "abcdefgh"), cue(1.0, 2.0, "abc")]

    chunks = chunk_cues(cues, config)

    assert chunks == [Chunk(0.0, 1.0, "abcdefgh"), Chunk(1.0, 2.0, "abc")]


def test_single_cue_longer_than_max_chars_is_not_trimmed() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=1000.0,
        max_chars=10,
    )
    cues = [cue(0.0, 1.0, "abcdefghij"), cue(1.0, 2.0, "k")]

    chunks = chunk_cues(cues, config)

    assert chunks[0].text == "abcdefghij"
    assert len(chunks) == 2


def test_chunk_end_sec_is_the_max_cue_end_in_the_chunk() -> None:
    cues = [
        cue(10.001, 12.345, "one"),
        cue(12.5, 13.999, "two"),
    ]

    chunks = chunk_cues(cues)

    assert len(chunks) == 1
    assert chunks[0].start_sec == 10.001
    assert chunks[0].end_sec == 13.999
    assert chunks[0].end_sec == max(item.end_sec for item in cues)


def test_overlapping_long_cue_never_understates_chunk_end_sec() -> None:
    # Overlapping cues are common in real subtitles ("previously on").
    # The 590-640 cue outlives the 600-601 cue, so the chunk must end at
    # 640; a viewer at 605 must not receive it.
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=1000.0,
        max_chars=10_000,
    )
    cues = [
        cue(590.0, 640.0, "future dialogue"),
        cue(600.0, 601.0, "current line"),
    ]

    chunks = chunk_cues(cues, config)

    assert chunks == [Chunk(590.0, 640.0, "future dialogue\ncurrent line")]
    now = 605.0
    assert [chunk for chunk in chunks if chunk.end_sec <= now] == []


def test_out_of_order_cues_are_sorted_with_max_end_sec() -> None:
    config = ChunkingConfig(
        max_gap_sec=1000.0,
        max_duration_sec=1000.0,
        max_chars=10_000,
    )

    chunks = chunk_cues(
        [cue(100.0, 110.0, "later"), cue(50.0, 60.0, "earlier")],
        config,
    )

    assert chunks == [Chunk(50.0, 110.0, "earlier\nlater")]


def test_empty_cue_list_produces_no_chunks() -> None:
    assert chunk_cues([]) == []


def test_chunk_spanning_query_timestamp_is_excluded_by_end_sec() -> None:
    config = ChunkingConfig(
        max_gap_sec=2.0,
        max_duration_sec=60.0,
        max_chars=500,
    )
    cues = [cue(590.0, 600.0, "before"), cue(600.5, 630.0, "future")]

    chunks = chunk_cues(cues, config)

    assert chunks == [Chunk(590.0, 630.0, "before\nfuture")]
    now = 600.0
    assert chunks[0].end_sec > now
    assert [chunk for chunk in chunks if chunk.end_sec <= now] == []


def test_chunk_ending_exactly_at_query_timestamp_is_allowed() -> None:
    chunks = chunk_cues([cue(590.0, 600.0, "at cutoff")])

    now = 600.0
    assert chunks[0].end_sec == now
    assert [chunk for chunk in chunks if chunk.end_sec <= now] == chunks


def test_chunk_ending_just_after_query_timestamp_is_denied() -> None:
    chunks = chunk_cues([cue(590.0, 600.001, "just after")])

    now = 600.0
    assert chunks[0].end_sec > now
    assert [chunk for chunk in chunks if chunk.end_sec <= now] == []


def test_chunking_two_episode_calls_keeps_chunks_separate() -> None:
    episode_one = [cue(0.0, 1.0, "episode one")]
    episode_two = [cue(0.0, 1.0, "episode two")]

    first = chunk_cues(episode_one)
    second = chunk_cues(episode_two)

    assert first == [Chunk(0.0, 1.0, "episode one")]
    assert second == [Chunk(0.0, 1.0, "episode two")]
