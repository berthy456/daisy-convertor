"""The timed text written beside a part's audio: where each line sits on that part."""

from __future__ import annotations

from pathlib import Path

import pytest

from daisy2telmi import textfiles
from daisy2telmi.extractor import AudioSegment, Chapter, Span


def spans(*words: str, length: float = 2.0) -> tuple[Span, ...]:
    return tuple(Span(word, Path("a.mp3"), i * length, (i + 1) * length) for i, word in enumerate(words))


def test_the_synced_lines_follow_the_clips_they_were_read_over() -> None:
    chapter = Chapter("Un", (), spans=spans("Un agneau", "buvait", "a la riviere"))
    lines = textfiles.timings(chapter, 6.0)
    assert [line.text for line in lines] == ["Un agneau", "buvait", "a la riviere"]
    assert [(line.start, line.end) for line in lines] == [(0.0, 2.0), (2.0, 4.0), (4.0, 6.0)]


def test_the_lines_are_stretched_to_the_chapter_that_was_written() -> None:
    # The pack rounds its times, so its own sum falls short of the mp3 it produced.
    chapter = Chapter("Un", (), spans=spans("Un agneau", "buvait"))
    lines = textfiles.timings(chapter, 20.0)
    assert lines[-1].end == 20.0
    assert lines[1].start == pytest.approx(10.0)


def test_a_heading_repeated_over_every_clip_of_its_level_becomes_one_line() -> None:
    chapter = Chapter("Chap 1", (), spans=spans("Chap 1", "Chap 1", "Chap 1"))
    lines = textfiles.timings(chapter, 6.0)
    assert [line.text for line in lines] == ["Chap 1"]
    assert (lines[0].start, lines[0].end) == (0.0, 6.0)


def test_a_pause_between_two_marks_leaves_the_second_where_the_pack_put_it() -> None:
    """The part is its clips end to end, so a clip the pack left unmarked still takes its
    place: the line after the pause starts where the pack put it, not where the marked
    clips add up to."""
    chapter = Chapter(
        "Un",
        (
            AudioSegment(Path("a.mp3"), 0.0, 5.0),
            AudioSegment(Path("pause.mp3"), 0.0, 3.0),
            AudioSegment(Path("b.mp3"), 0.0, 4.0),
        ),
        spans=(
            Span("Un loup dormait.", Path("a.mp3"), 0.0, 5.0),
            Span("Il rêvait.", Path("b.mp3"), 0.0, 4.0),
        ),
    )
    lines = textfiles.timings(chapter, 12.0)
    assert [(line.start, line.end) for line in lines] == [(0.0, 5.0), (8.0, 12.0)]


def test_the_pause_keeps_its_share_when_the_lines_are_stretched() -> None:
    chapter = Chapter(
        "Un",
        (
            AudioSegment(Path("a.mp3"), 0.0, 5.0),
            AudioSegment(Path("pause.mp3"), 0.0, 3.0),
            AudioSegment(Path("b.mp3"), 0.0, 4.0),
        ),
        spans=(
            Span("Un loup dormait.", Path("a.mp3"), 0.0, 5.0),
            Span("Il rêvait.", Path("b.mp3"), 0.0, 4.0),
        ),
    )
    lines = textfiles.timings(chapter, 24.0)
    assert lines[1].start == pytest.approx(16.0)


def test_a_mark_no_clip_of_the_part_carries_is_laid_after_the_last_one() -> None:
    chapter = Chapter(
        "Un",
        (AudioSegment(Path("a.mp3"), 0.0, 5.0), AudioSegment(Path("b.mp3"), 0.0, 4.0)),
        spans=(
            Span("Un loup dormait.", Path("a.mp3"), 0.0, 5.0),
            Span("Il rêvait.", Path("missing.mp3"), 0.0, 2.0),
        ),
    )
    lines = textfiles.timings(chapter, 9.0)
    assert [(line.start, line.end) for line in lines] == [(0.0, 5.0), (5.0, 9.0)]


def test_a_chapter_with_no_synced_text_gets_no_lyric_file(tmp_path: Path) -> None:
    chapter = Chapter("Chap 1", ())
    assert textfiles.synced_text(chapter, tmp_path, "001 - Chap 1", 6.0, "Book", "") == []
    assert not list(tmp_path.iterdir())


def test_the_lyric_and_subtitle_files_share_the_chapters_name_and_words(tmp_path: Path) -> None:
    chapter = Chapter("Un", (), spans=spans("Un agneau", "buvait"))
    written = textfiles.synced_text(chapter, tmp_path, "001 - Un - Book", 4.0, "Le loup", "La Fontaine")
    assert [p.name for p in written] == ["001 - Un - Book.lrc", "001 - Un - Book.srt"]
    lyric = written[0].read_text(encoding="utf-8")
    assert lyric.splitlines()[:2] == ["[ti:Le loup]", "[au:La Fontaine]"]
    assert lyric.splitlines()[2:] == ["[00:00.00]Un agneau", "[00:02.00]buvait"]
    subtitle = written[1].read_text(encoding="utf-8")
    assert subtitle.splitlines()[:3] == ["1", "00:00:00,000 --> 00:00:02,000", "Un agneau"]
