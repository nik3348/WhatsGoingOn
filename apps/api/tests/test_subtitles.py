"""Parser tests: exact timings, SRT/VTT quirks, and clear errors."""

from pathlib import Path

import pytest

from app.subtitles import (
    ParsedCue,
    SubtitleParseError,
    parse_file,
    parse_srt,
    parse_subtitles,
    parse_vtt,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_srt_fixture_preserves_exact_timings_and_text() -> None:
    cues = parse_file(FIXTURES / "sample.srt")

    assert cues == [
        ParsedCue(1.0, 3.25, "First line\nsecond line"),
        ParsedCue(4.0, 6.5, "Hello & welcome"),
        ParsedCue(3600.0, 3602.125, "Hour boundary"),
    ]


def test_parse_srt_handles_bom_and_crlf() -> None:
    cues = parse_file(FIXTURES / "crlf.srt")

    assert cues == [
        ParsedCue(10.5, 12.0, "CRLF line one\nCRLF line two"),
        ParsedCue(12.0, 13.999, "Ends at 13.999"),
    ]


def test_parse_vtt_skips_header_metadata_notes_styles_and_regions() -> None:
    cues = parse_file(FIXTURES / "sample.vtt")

    assert cues == [
        ParsedCue(1.0, 3.5, "Welcome to\nthe demo."),
        ParsedCue(4.0, 6.0, "Short form timestamp with bold text."),
        ParsedCue(60.0, 62.5, "After an hour."),
    ]


def test_parse_srt_keeps_millisecond_precision_without_shortening() -> None:
    cues = parse_srt("1\n00:00:01,001 --> 00:00:01,234\nAlmost one and a quarter\n")

    assert cues[0].start_sec == 1.001
    assert cues[0].end_sec == 1.234
    assert cues[0].end_sec != 1.233


def test_parse_srt_pads_short_millisecond_fields_as_a_fraction() -> None:
    cues = parse_srt("1\n00:00:01,5 --> 00:00:02,50\nTolerant timing\n")

    assert cues[0].start_sec == 1.5
    assert cues[0].end_sec == 2.5


def test_parse_vtt_accepts_optional_identifier_and_settings() -> None:
    cues = parse_vtt(
        "WEBVTT\n\n"
        "intro\n"
        "00:00:02.250 --> 00:00:04.750 align:start line:90%\n"
        "<v Speaker>Hello</v> <i>there</i>\n"
    )

    assert cues == [ParsedCue(2.25, 4.75, "Hello there")]


def test_parse_subtitles_dispatches_on_format_name() -> None:
    assert parse_subtitles("1\n00:00:01,000 --> 00:00:02,000\nHi\n", ".SRT") == [
        ParsedCue(1.0, 2.0, "Hi")
    ]
    assert parse_subtitles("WEBVTT\n\n00:01.000 --> 00:02.000\nHi\n", "vtt") == [
        ParsedCue(1.0, 2.0, "Hi")
    ]


@pytest.mark.parametrize(
    "content",
    ["", "   \n\r\n", "not a subtitle file"],
)
def test_parse_srt_rejects_empty_or_malformed_input(content: str) -> None:
    with pytest.raises(SubtitleParseError):
        parse_srt(content)


def test_parse_vtt_rejects_missing_header() -> None:
    with pytest.raises(SubtitleParseError, match="WEBVTT"):
        parse_vtt("00:00:01.000 --> 00:00:02.000\nHi\n")


def test_parse_vtt_rejects_header_without_cues() -> None:
    with pytest.raises(SubtitleParseError, match="no cues"):
        parse_vtt("WEBVTT\n\nNOTE nothing here\n")


def test_parse_srt_rejects_cue_ending_before_it_starts() -> None:
    with pytest.raises(SubtitleParseError, match="ends before it starts"):
        parse_srt("1\n00:00:05,000 --> 00:00:01,000\nBackwards\n")


def test_parse_srt_rejects_empty_cue_text() -> None:
    with pytest.raises(SubtitleParseError, match="empty cue text"):
        parse_srt("1\n00:00:01,000 --> 00:00:02,000\n<i></i>\n")


def test_parse_subtitles_rejects_unknown_format() -> None:
    with pytest.raises(SubtitleParseError, match="unsupported"):
        parse_subtitles("WEBVTT\n", "ass")


def test_parse_file_rejects_unsupported_extension(tmp_path: Path) -> None:
    path = tmp_path / "subtitles.txt"
    path.write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n")

    with pytest.raises(SubtitleParseError, match="extension"):
        parse_file(path)


def test_parse_file_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SubtitleParseError, match="cannot read"):
        parse_file(tmp_path / "missing.srt")
