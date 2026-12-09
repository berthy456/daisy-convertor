"""The Yoto export a card's servers give back, read as a story.

The card itself is a link and holds no audio, so the export is the only Yoto story this
tool can open. The published sample is not committed: point YOTO_SAMPLE at a local copy
of one to run the last two checks.
"""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest

from daisy2telmi import detector, story_reader, yoto
from daisy2telmi.detector import DaisyPackError

SAMPLE = Path(os.environ.get("YOTO_SAMPLE", "~/yoto")).expanduser()
requires_sample = pytest.mark.skipif(not SAMPLE.is_dir(), reason=f"published Yoto card missing: {SAMPLE}")

LINEAR = {
    "title": "Test Card",
    "cardId": "2yUhw",
    "slug": "test-card",
    "metadata": {"author": "Someone", "category": "stories", "languages": ["fr"]},
    "content": {
        "playbackType": "linear",
        "chapters": [
            {"key": "aKey1", "title": "One", "tracks": [{"key": "aKey1", "title": "Chapter 1", "format": "aac"}]},
            {
                "key": "aKey2",
                "title": "Two",
                "tracks": [
                    {"key": "aKey2", "title": "Chapter 2", "format": "aac"},
                    {"key": "aKey3", "title": "Chapter 2 bis", "format": "aac"},
                ],
            },
            {"key": "aKey4", "title": "Three", "tracks": [{"key": "aKey4", "title": "Chapter 3", "format": "aac"}]},
        ],
    },
}
AUDIO = ("aKey1-One.mp3", "aKey2-Two.mp3", "aKey3-Two bis.mp3", "aKey4-Three.mp3")

# The shape an interactive card takes: each chapter answers the left button, the right
# button and the end of its own audio.
CHOOSING = {
    "title": "Choose",
    "cardId": "3xVgp",
    "slug": "choose",
    "metadata": {"author": "Someone", "languages": ["en"]},
    "content": {
        "playbackType": "interactive",
        "config": {"disableTrackNav": True, "disableChapterNav": True, "autoadvance": "none"},
        "chapters": [
            {
                "key": "start",
                "title": "Start",
                "tracks": [
                    {
                        "key": "start",
                        "title": "Start",
                        "events": {
                            "onLhb": {"cmd": "goto", "params": {"chapterKey": "left", "trackKey": "left"}},
                            "onRhb": {"cmd": "goto", "params": {"chapterKey": "right", "trackKey": "right"}},
                            "onEnd": {"cmd": "stop"},
                        },
                    }
                ],
            },
            {
                "key": "left",
                "title": "Left",
                "tracks": [{"key": "left", "title": "Left", "events": {"onEnd": {"cmd": "goto", "params": {"chapterKey": "right"}}}}],
            },
            {
                "key": "right",
                "title": "Right",
                "tracks": [{"key": "right", "title": "Right", "events": {"onEnd": {"cmd": "stop"}}}],
            },
        ],
    },
}


def write_export(root: Path, card: dict, audio: tuple[str, ...], name: str = "card-data.json") -> Path:
    for folder in ("data", "audio", "cover", "icons"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "data" / name).write_text(json.dumps(card), encoding="utf-8")
    for file in audio:
        (root / "audio" / file).write_bytes(b"\x00")
    (root / "cover" / "cover.png").write_bytes(b"cover")
    return root


def test_the_export_is_found_as_a_story(tmp_path: Path) -> None:
    root = write_export(tmp_path / "Test Card", LINEAR, AUDIO)

    assert detector.find_story(root) == (root, "yoto")
    with detector.open_pack(root) as pack:
        assert pack.layout == "yoto"
        assert pack.cover == root / "cover" / "cover.png"
        assert story_reader.player_of(pack) == "yoto"


def test_the_export_reads_as_the_parts_it_was_written_from(tmp_path: Path) -> None:
    with detector.open_pack(write_export(tmp_path / "Test Card", LINEAR, AUDIO)) as pack:
        book = story_reader.read_story(pack)

    assert book.title == "Test Card"
    assert book.author == "Someone"
    assert book.language == "fr"
    assert book.identifier == "test-card"
    assert book.card_uuid == "2yUhw"
    assert book.source == "yoto"
    assert [chapter.title for chapter in book.chapters] == ["One", "Two", "Three"]
    assert [len(chapter.segments) for chapter in book.chapters] == [1, 2, 1]
    assert [segment.src.name for segment in book.chapters[1].segments] == ["aKey2-Two.mp3", "aKey3-Two bis.mp3"]
    assert all(chapter.next is None and chapter.autoplay for chapter in book.chapters)


def test_the_export_is_read_from_its_archive(tmp_path: Path) -> None:
    root = write_export(tmp_path / "Test Card", LINEAR, AUDIO)
    archive = tmp_path / "Test Card.zip"
    with zipfile.ZipFile(archive, "w") as written:
        for file in sorted(root.rglob("*")):
            if file.is_file():
                written.write(file, file.relative_to(root).as_posix())

    with detector.open_pack(archive) as pack:
        assert pack.layout == "yoto"
        assert story_reader.read_story(pack).card_uuid == "2yUhw"


def test_the_stripped_export_names_no_tracks(tmp_path: Path) -> None:
    stripped = {"title": "Stripped", "cardId": "4yWhq", "chapters": [{"key": "aKey1", "title": "One"}]}
    root = write_export(tmp_path / "Stripped", stripped, ("aKey1-One.mp3",), name="simplified-card-data.json")

    with detector.open_pack(root) as pack:
        book = story_reader.read_story(pack)

    assert [segment.src.name for segment in book.chapters[0].segments] == ["aKey1-One.mp3"]


def test_an_interactive_card_leads_where_its_own_buttons_do(tmp_path: Path) -> None:
    keys = ("start", "left", "right")
    root = write_export(tmp_path / "Choose", CHOOSING, tuple(f"{key}-{key}.mp3" for key in keys))

    with detector.open_pack(root) as pack:
        book = story_reader.read_story(pack)

    start, left, right = book.chapters
    assert start.next == (1, 2)
    # A chapter whose only move is the chapter it already leads on to is no choice.
    assert left.next is None
    assert right.next == ()
    assert [chapter.autoplay for chapter in book.chapters] == [False, False, True]


def test_a_card_that_only_stops_ends_the_story(tmp_path: Path) -> None:
    card = json.loads(json.dumps(LINEAR))
    card["content"]["chapters"][2]["tracks"][0]["events"] = {"onEnd": {"cmd": "stop"}}
    root = write_export(tmp_path / "Test Card", card, AUDIO)

    with detector.open_pack(root) as pack:
        book = story_reader.read_story(pack)

    assert book.chapters[2].next == ()
    assert book.chapters[2].autoplay is True


def test_audio_named_after_other_chapters_is_refused(tmp_path: Path) -> None:
    root = write_export(tmp_path / "Test Card", LINEAR, ("otherKey-One.mp3",))

    with pytest.raises(DaisyPackError, match="named after"):
        with detector.open_pack(root) as pack:
            story_reader.read_story(pack)


def test_a_card_json_that_is_not_json_is_refused(tmp_path: Path) -> None:
    root = write_export(tmp_path / "Test Card", LINEAR, AUDIO)
    (root / "data" / "card-data.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(DaisyPackError, match="not readable JSON"):
        with detector.open_pack(root) as pack:
            yoto.card_json(pack.root)


@requires_sample
def test_a_published_card_reads_as_its_own_chapters() -> None:
    archive = next(iter(sorted(SAMPLE.glob("*.zip"))), None)
    assert archive is not None, f"no .zip export under {SAMPLE}"

    with detector.open_pack(archive) as pack:
        book = story_reader.read_story(pack)

    assert pack.layout == "yoto"
    assert book.title == "Let's Move - An Animal Dance"
    assert book.language == "en"
    assert len(book.chapters) == 7
    assert [len(chapter.segments) for chapter in book.chapters] == [1] * 7
    assert all(chapter.next is None and chapter.autoplay for chapter in book.chapters)


@requires_sample
def test_a_published_card_gives_its_cover_to_the_window() -> None:
    archive = next(iter(sorted(SAMPLE.glob("*.zip"))), None)

    with detector.open_pack(archive) as pack:
        assert pack.cover is not None
        assert story_reader.png_size(pack.cover) == (638, 1011)
