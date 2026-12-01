"""The book's own words, kept beside the audio they were read over.

A DAISY pack syncs its text to its audio. Every pack this tool writes keeps that
text: the whole book as plain text, and one `.lrc` and `.srt` per part, timed
against the file that part was rendered into. A story teller plays none of it —
it is the archive of what the pack said.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from . import audio
from .extractor import AudioSegment, Book, Chapter, Span


@dataclass(frozen=True)
class Line:
    """One synced line of the part's text, on that part's own timeline."""

    start: float
    end: float
    text: str


def digits(total: int) -> int:
    """How many digits the part numbers need: three, or as many as the book has parts.

    A book cut at sentences runs past a thousand parts, and `999` sorts after `1000`:
    the padding has to cover the largest number the pack will write.
    """
    return max(3, len(str(total)))


def book_text(book: Book) -> str:
    """The book as plain text, part by part, from the pack's own words."""
    blocks = []
    for index, chapter in enumerate(book.chapters, start=1):
        body = (chapter.body or chapter.text).strip()
        if not body:
            continue
        heading = chapter.title or f"{index}"
        blocks.append(f"{index:0{digits(len(book.chapters))}}  {heading}\n{'-' * 40}\n{body}")
    return "\n\n".join(blocks) + "\n" if blocks else ""


# How far off a clip's own trim points a mark may sit and still be read as part of it:
# the reader merges back-to-back clips at this tolerance, so the same slack covers here.
TRIM_EPSILON = 0.005


def clip_length(clip: Span | AudioSegment) -> float | None:
    """Seconds one synced clip plays: the pack's trim points, or the whole file."""
    if clip.begin is not None and clip.end is not None:
        return clip.end - clip.begin
    total = audio.duration(clip.src)
    if total is None:
        return None
    if clip.begin is not None:
        return total - clip.begin
    if clip.end is not None:
        return clip.end
    return total


def timeline(chapter: Chapter) -> list[tuple[AudioSegment, float]]:
    """Each clip of the chapter's audio, and the second it starts at.

    Empty when a clip has no trim points and no readable length: a hole in the middle
    moves every clip after it, so none of them can be timed.
    """
    track: list[tuple[AudioSegment, float]] = []
    elapsed = 0.0
    for segment in chapter.segments:
        length = clip_length(segment)
        if length is None or length <= 0:
            return []
        track.append((segment, elapsed))
        elapsed += length
    return track


def mark_position(span: Span, track: list[tuple[AudioSegment, float]]) -> tuple[float, float] | None:
    """Where one mark sits on the chapter's audio, when one of its clips carries it."""
    if span.begin is None or span.end is None:
        return None
    for segment, offset in track:
        if segment.src != span.src or segment.begin is None or segment.end is None:
            continue
        if segment.begin - TRIM_EPSILON <= span.begin and span.end <= segment.end + TRIM_EPSILON:
            return offset + span.begin - segment.begin, offset + span.end - segment.begin
    return None


def timings(chapter: Chapter, length: float | None) -> list[Line]:
    """Put the pack's synced spans on the timeline of the mp3 they were rendered into.

    The part is the chapter's clips end to end, so each mark is put where the clip that
    carries it sits: the clips the pack left unmarked - its pauses - are counted too, and
    do not drag the marks after them early. A chapter whose clips were not kept is timed
    off its marks alone, which is all that is left of it.

    The pack rounds its times, so the sum lands a little short of the file that was
    written: scaling by the measured length keeps the last line inside the part instead
    of after it.
    """
    marks = [span for span in chapter.spans if span.text]
    if not marks:
        return []
    track = timeline(chapter)
    starts: list[float] = []
    ends: list[float] = []
    after = 0.0
    for span in marks:
        placed = mark_position(span, track)
        if placed is None or placed[0] < after:
            # A mark no clip of the chapter carries is laid after the last one instead.
            begin = after
            placed = (begin, begin + max(clip_length(span) or 0.0, 0.0))
        starts.append(placed[0])
        ends.append(max(placed[1], placed[0]))
        after = max(after, placed[1])
    if track:
        last = track[-1]
        total = last[1] + (clip_length(last[0]) or 0.0)
    else:
        total = ends[-1]
    scale = length / total if length and total > 0 else 1.0
    starts = [start * scale for start in starts]
    ends = [end * scale for end in ends]
    ends[-1] = max(length or total, ends[-1])

    # A pack that synced only its headings repeats the heading over every clip of the
    # level; those clips are one line of text, so they become one line covering them.
    lines: list[Line] = []
    for start, end, span in zip(starts, ends, marks):
        text = " ".join(span.text.split())
        if lines and lines[-1].text == text:
            lines[-1] = replace(lines[-1], end=end)
        else:
            lines.append(Line(start, end, text))
    return lines


def _lrc_clock(seconds: float) -> str:
    hundredths = int(round(seconds * 100))
    minutes, rest = divmod(hundredths, 6000)
    return f"[{minutes:02d}:{rest // 100:02d}.{rest % 100:02d}]"


def _srt_clock(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d},{rest % 1000:03d}"


def lrc(lines: list[Line], title: str, byline: str) -> str:
    """LRC: one `[mm:ss.xx]` stamp per line, which is what a lyric screen reads."""
    head = [f"[ti:{title}]"]
    if byline:
        head.append(f"[au:{byline}]")
    body = [f"{_lrc_clock(line.start)}{line.text}" for line in lines]
    return "\n".join(head + body) + "\n"


def srt(lines: list[Line]) -> str:
    """SubRip: the numbered block most video players already know how to show."""
    blocks = [
        f"{index}\n{_srt_clock(line.start)} --> {_srt_clock(line.end)}\n{line.text}"
        for index, line in enumerate(lines, start=1)
    ]
    return "\n\n".join(blocks) + "\n"


def synced_text(
    chapter: Chapter, folder: Path, stem: str, length: float | None, title: str, byline: str
) -> list[Path]:
    """The part's text as a lyric file and as a subtitle file, named after its mp3.

    Players look for these beside the audio: VLC and mpv pick up the `.srt`, most
    lyric screens pick up the `.lrc`. A pack that synced nothing gets neither.
    """
    lines = timings(chapter, length)
    if not lines:
        return []
    folder.mkdir(parents=True, exist_ok=True)
    lyric = folder / f"{stem}.lrc"
    lyric.write_text(lrc(lines, title, byline), encoding="utf-8")
    subtitle = folder / f"{stem}.srt"
    subtitle.write_text(srt(lines), encoding="utf-8")
    return [lyric, subtitle]
