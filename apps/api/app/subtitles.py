"""Parse ``.srt``/``.vtt`` subtitles into cues with exact millisecond timings.

The chunker copies the last cue's ``end_sec`` into a chunk's ``end_sec``,
which is the retrieval cutoff (see AGENTS.md). Timings are therefore kept
as exact as the input allows: milliseconds are converted with integer
arithmetic and a single correctly-rounded division, never truncated or
rounded to whole seconds.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SubtitleFormat = Literal["srt", "vtt"]


class SubtitleParseError(ValueError):
    """Raised when subtitle content is empty, malformed, or unsupported."""


@dataclass(frozen=True, slots=True)
class ParsedCue:
    """A single subtitle cue. ``end_sec`` is the cue's exact end time."""

    start_sec: float
    end_sec: float
    text: str


# ``HH:MM:SS,mmm`` (SRT) or ``MM:SS.mmm`` (VTT). One to three millisecond
# digits are accepted and right-padded, so ``,5`` means 500 ms.
_TIMESTAMP_TOKEN = (
    r"(?:(?P<{name}_hours>\d{{1,4}}):)?"
    r"(?P<{name}_minutes>[0-5]\d):"
    r"(?P<{name}_seconds>[0-5]\d)"
    r"[.,](?P<{name}_millis>\d{{1,3}})"
)
_TIMING_LINE_RE = re.compile(
    rf"^\s*{_TIMESTAMP_TOKEN.format(name='start')}\s*-->\s*"
    rf"{_TIMESTAMP_TOKEN.format(name='end')}(?:\s+.*)?$"
)
_BLOCK_SEPARATOR_RE = re.compile(r"\n[ \t]*\n")
_HEADER_METADATA_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*[:=]")

# Inline formatting used by SRT/WebVTT. Tags are stripped, dialogue kept.
_FORMATTING_TAG_RE = re.compile(
    r"</?(?:b|br|c|em|font|i|lang|rp|rt|ruby|s|span|strong|u|v)\b[^>]*>",
    re.IGNORECASE,
)
_VTT_TIMESTAMP_TAG_RE = re.compile(r"<(?:\d+:)?\d{2}:\d{2}\.\d{3}>")
_ASS_TAG_RE = re.compile(r"\{\\[^}]*\}")

_KNOWN_BLOCK_KEYWORDS = ("NOTE", "STYLE", "REGION")


def parse_srt(content: str) -> list[ParsedCue]:
    """Parse SRT content into cues, preserving exact timings.

    Raises ``SubtitleParseError`` (a ``ValueError``) for empty or malformed
    input.
    """
    text = _normalise(content, "SRT")
    cues: list[ParsedCue] = []

    for block in _split_blocks(text):
        lines = block.split("\n")
        timing_index = _find_timing_line(lines, max_index=1)
        if timing_index is None:
            raise SubtitleParseError(
                f"SRT cue {len(cues) + 1}: missing a valid timing line"
            )
        start_sec, end_sec = _parse_timing_line(lines[timing_index], "SRT")
        cue_text = _clean_cue_text(lines[timing_index + 1 :])
        if not cue_text:
            raise SubtitleParseError(f"SRT cue {len(cues) + 1}: empty cue text")
        cues.append(ParsedCue(start_sec=start_sec, end_sec=end_sec, text=cue_text))

    if not cues:
        raise SubtitleParseError("SRT content contains no cues")
    return cues


def parse_srt_lenient(content: str) -> list[ParsedCue]:
    """Parse a downloaded SRT file, dropping bad cues instead of the file.

    Cues are found by their timing lines, not by blank lines: when a blank
    line is missing, the next cue's dialogue must not join this one, or it
    would be allowed before it is spoken.
    """
    lines = _normalise(content, "SRT").split("\n")
    starts = [i for i, line in enumerate(lines) if _TIMING_LINE_RE.match(line)]
    cues: list[ParsedCue] = []
    for start, end in zip(starts, [*starts, len(lines)][1:], strict=True):
        body = lines[start + 1 : end]
        if end < len(lines) and body and body[-1].strip().isdigit():
            body.pop()
        text = _clean_cue_text(body)
        try:
            start_sec, end_sec = _parse_timing_line(lines[start], "SRT")
        except SubtitleParseError:
            continue
        if text:
            cues.append(ParsedCue(start_sec=start_sec, end_sec=end_sec, text=text))
    if not cues:
        raise SubtitleParseError("SRT content contains no cues")
    return cues


def parse_vtt(content: str) -> list[ParsedCue]:
    """Parse WebVTT content into cues, preserving exact timings.

    Handles the ``WEBVTT`` header, header metadata, ``NOTE``/``STYLE``/
    ``REGION`` blocks, optional cue identifiers, cue settings, and inline
    formatting tags. Raises ``SubtitleParseError`` for empty/malformed input.
    """
    text = _normalise(content, "VTT")
    lines = text.split("\n")

    header = lines[0].strip()
    if not (header == "WEBVTT" or header.startswith(("WEBVTT ", "WEBVTT\t"))):
        raise SubtitleParseError("VTT content must start with a WEBVTT header")

    # Skip the optional header metadata (e.g. X-TIMESTAMP-MAP) up to the
    # first blank line, then any additional blank lines.
    body_start = 1
    while body_start < len(lines) and lines[body_start].strip():
        if not _HEADER_METADATA_RE.match(lines[body_start].strip()):
            break
        body_start += 1
    while body_start < len(lines) and not lines[body_start].strip():
        body_start += 1

    cues: list[ParsedCue] = []
    body = "\n".join(lines[body_start:])
    for block in _split_blocks(body):
        block_lines = block.split("\n")
        first = block_lines[0].strip()
        if _is_metadata_block(first):
            continue

        timing_index = _find_timing_line(block_lines, max_index=1)
        if timing_index is None:
            raise SubtitleParseError(
                f"VTT cue {len(cues) + 1}: missing a valid timing line"
            )
        start_sec, end_sec = _parse_timing_line(block_lines[timing_index], "VTT")
        cue_text = _clean_cue_text(block_lines[timing_index + 1 :])
        if not cue_text:
            raise SubtitleParseError(f"VTT cue {len(cues) + 1}: empty cue text")
        cues.append(ParsedCue(start_sec=start_sec, end_sec=end_sec, text=cue_text))

    if not cues:
        raise SubtitleParseError("VTT content contains no cues")
    return cues


def parse_subtitles(content: str, fmt: SubtitleFormat | str) -> list[ParsedCue]:
    """Dispatch to :func:`parse_srt` or :func:`parse_vtt`."""
    normalised = str(fmt).strip().lower().lstrip(".")
    if normalised == "srt":
        return parse_srt(content)
    if normalised == "vtt":
        return parse_vtt(content)
    raise SubtitleParseError(f"unsupported subtitle format: {fmt!r}")


def parse_file(path: str | Path) -> list[ParsedCue]:
    """Read a ``.srt``/``.vtt`` file and parse it into cues."""
    subtitle_path = Path(path)
    suffix = subtitle_path.suffix.lower()
    if suffix not in {".srt", ".vtt"}:
        raise SubtitleParseError(
            f"unsupported subtitle file extension: {subtitle_path.suffix!r}"
        )
    try:
        data = subtitle_path.read_bytes()
    except OSError as exc:
        raise SubtitleParseError(
            f"cannot read subtitle file {subtitle_path}: {exc}"
        ) from exc
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SubtitleParseError(
            f"subtitle file {subtitle_path} is not valid UTF-8: {exc}"
        ) from exc
    return parse_subtitles(content, suffix.lstrip("."))


def _normalise(content: str, label: str) -> str:
    if not isinstance(content, str):
        raise SubtitleParseError(f"{label} content must be a string")
    text = content.lstrip("\ufeff")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise SubtitleParseError(f"{label} content is empty")
    return text


def _split_blocks(text: str) -> list[str]:
    stripped = text.strip("\n")
    if not stripped:
        return []
    return [block for block in _BLOCK_SEPARATOR_RE.split(stripped) if block.strip()]


def _is_metadata_block(first_line: str) -> bool:
    return any(
        first_line == keyword or first_line.startswith((f"{keyword} ", f"{keyword}\t"))
        for keyword in _KNOWN_BLOCK_KEYWORDS
    )


def _find_timing_line(lines: list[str], max_index: int) -> int | None:
    for index, line in enumerate(lines[: max_index + 1]):
        if _TIMING_LINE_RE.match(line):
            return index
    return None


def _parse_timing_line(line: str, label: str) -> tuple[float, float]:
    match = _TIMING_LINE_RE.match(line)
    if match is None:
        raise SubtitleParseError(f"{label}: invalid timing line: {line.strip()!r}")
    start_sec = _timestamp_to_seconds(match, "start")
    end_sec = _timestamp_to_seconds(match, "end")
    if end_sec < start_sec:
        raise SubtitleParseError(
            f"{label}: cue ends before it starts ({start_sec} > {end_sec})"
        )
    return start_sec, end_sec


def _timestamp_to_seconds(match: re.Match[str], prefix: str) -> float:
    hours = int(match.group(f"{prefix}_hours") or 0)
    minutes = int(match.group(f"{prefix}_minutes"))
    seconds = int(match.group(f"{prefix}_seconds"))
    millis = int(match.group(f"{prefix}_millis").ljust(3, "0"))
    total_millis = ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis
    # Single correctly-rounded division: exact to the input millisecond and
    # never shorter than the parsed end time.
    return total_millis / 1000.0


def _clean_cue_text(lines: list[str]) -> str:
    cleaned: list[str] = []
    for line in lines:
        text = _VTT_TIMESTAMP_TAG_RE.sub("", line)
        text = _FORMATTING_TAG_RE.sub("", text)
        text = _ASS_TAG_RE.sub("", text)
        text = html.unescape(text).strip()
        if text:
            cleaned.append(text)
    return "\n".join(cleaned)
