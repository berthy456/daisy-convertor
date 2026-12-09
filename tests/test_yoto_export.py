"""A story written out as the export a Yoto card's servers keep it in.

A Yoto card is a link rather than a container, so what this tool writes for one is the
payload an upload takes — the same shape `yoto` reads, which is why nearly every check
here writes a story and reads it back.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import pytest

from daisy2telmi import audio, detector, story_reader, yoto_export
from daisy2telmi.cli import main
from daisy2telmi.extractor import AudioSegment, Book, Chapter
from daisy2telmi.yoto_export import YotoError

_PACK_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "gon-ruby-mp3.zip",
    Path("~/daisy/gon-ruby-mp3.zip").expanduser(),
)
PACK = next((p for p in _PACK_CANDIDATES if p.exists()), _PACK_CANDIDATES[-1])
requires_pack = pytest.mark.skipif(not PACK.exists(), reason=f"test pack missing: {PACK}")


def sounds(tmp_path: Path, count: int = 4) -> list[Path]:
    folder = tmp_path / "clips"
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    for number in range(count):
        path = folder / f"c{number}.mp3"
        audio.render_silence(path, seconds=1.0 + number)
        made.append(path)
    return made


def story(*chapters: Chapter, **overrides) -> Book:
    return Book(
        title="Test Story", chapters=chapters, author="Someone", language="fr", **overrides
    )


def card(dest: Path) -> dict:
    return json.loads((dest / "data" / "card-data.json").read_text(encoding="utf-8"))


def read_back(dest: Path) -> Book:
    with detector.open_pack(dest) as pack:
        assert pack.layout == "yoto"
        return story_reader.read_story(pack)


def events_of(dest: Path) -> list[dict]:
    return [chapter["tracks"][0].get("events", {}) for chapter in card(dest)["content"]["chapters"]]


def test_a_sound_is_named_by_its_own_hash() -> None:
    reference = yoto_export.reference(bytes(range(32)))

    # The published card's own references are `yoto:#` beside 43 characters.
    assert reference.startswith("yoto:#")
    assert len(reference) == 49


def test_a_chapter_key_is_ten_letters_and_digits() -> None:
    key = yoto_export.card_key(0, "One")

    assert len(key) == 10
    assert key.isalnum()
    assert key == yoto_export.card_key(0, "One")
    assert key != yoto_export.card_key(1, "One")


def test_a_written_export_reads_back_as_the_story_it_was_written_from(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"

    yoto_export.export(
        story(
            Chapter("One", (AudioSegment(sound[0]),)),
            Chapter("Two", (AudioSegment(sound[1]), AudioSegment(sound[2]))),
        ),
        out,
    )
    book = read_back(out)

    assert book.title == "Test Story"
    assert book.author == "Someone"
    assert book.language == "fr"
    assert book.identifier == "test-story"
    assert [chapter.title for chapter in book.chapters] == ["One", "Two"]
    # Each chapter of a card is one sound, however many clips it was cut from.
    assert [len(chapter.segments) for chapter in book.chapters] == [1, 1]
    assert all(chapter.next is None for chapter in book.chapters)


def test_the_card_names_the_story_the_way_its_servers_do(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"cover")

    yoto_export.export(story(Chapter("One", (AudioSegment(sound[0]),))), out, cover=cover)
    draft = card(out)

    assert draft["title"] == "Test Story"
    assert draft["slug"] == draft["sortkey"] == "test-story"
    assert draft["metadata"] == {"category": "stories", "author": "Someone", "languages": ["fr"]}
    assert draft["content"]["config"]["resumeTimeout"] == 2592000
    assert draft["content"]["editSettings"]["transcodeAudioUploads"] is True
    assert (out / "cover" / "cover.png").read_bytes() == b"cover"
    track = draft["content"]["chapters"][0]["tracks"][0]
    assert track["type"] == "audio" and track["format"] == "mp3"
    assert track["channels"] == "mono"
    assert track["duration"] == 1 and track["fileSize"] > 0
    sound = next(iter(sorted((out / "audio").iterdir())))
    assert track["trackUrl"] == yoto_export.reference(hashlib.sha256(sound.read_bytes()).digest())


def test_a_story_named_in_other_letters_is_filed_under_a_hash(tmp_path: Path) -> None:
    sound = sounds(tmp_path, 1)

    first = yoto_export.slug("ごんぎつね")
    second = yoto_export.slug("雪女")

    assert len(first) == 12 and first != second
    assert first == yoto_export.slug("ごんぎつね")


def test_a_part_only_the_back_button_reaches_gets_no_chapter(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"

    yoto_export.export(
        story(
            Chapter("One", (AudioSegment(sound[0]),)),
            Chapter("A hint", (AudioSegment(sound[1]),), hidden=True),
            Chapter("Two", (AudioSegment(sound[2]),)),
        ),
        out,
    )

    assert [chapter["title"] for chapter in card(out)["content"]["chapters"]] == ["One", "Two"]
    assert [chapter["overlayLabel"] for chapter in card(out)["content"]["chapters"]] == ["1", "2"]
    assert [chapter.title for chapter in read_back(out).chapters] == ["One", "Two"]


def test_a_part_with_neither_a_sound_nor_words_gets_no_chapter(tmp_path: Path) -> None:
    sound = sounds(tmp_path, 1)
    out = tmp_path / "out"

    yoto_export.export(
        story(Chapter("One", (AudioSegment(sound[0]),)), Chapter("A door", ()) ),
        out,
    )

    assert [chapter["title"] for chapter in card(out)["content"]["chapters"]] == ["One"]


def test_a_story_with_nothing_to_play_is_refused(tmp_path: Path) -> None:
    with pytest.raises(YotoError, match="no part with a sound"):
        yoto_export.export(story(Chapter("A door", ())), tmp_path / "out")


def test_a_part_that_carries_only_words_is_spoken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spoken: list[tuple[str, Path]] = []

    def speak(text: str, announce, dest: Path) -> None:
        spoken.append((text, dest))
        audio.render_silence(dest, seconds=2.0)

    monkeypatch.setattr(yoto_export, "narrate", speak)
    out = tmp_path / "out"

    yoto_export.export(story(Chapter("One", (), body="Once there was a fox.")), out)

    assert [text for text, _ in spoken] == ["Once there was a fox."]
    assert spoken[0][1].parent == out / "audio"
    assert [chapter["duration"] for chapter in card(out)["content"]["chapters"]] == [2]


def test_a_choice_lands_on_the_card_s_own_buttons(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"
    chapters = (
        Chapter("Start", (AudioSegment(sound[0]),), next=(1, 2)),
        Chapter("Left", (AudioSegment(sound[1]),), next=()),
        Chapter("Right", (AudioSegment(sound[2]),), next=()),
    )

    yoto_export.export(story(*chapters), out)
    keys = [chapter["key"] for chapter in card(out)["content"]["chapters"]]
    first = events_of(out)[0]

    assert first["onLhb"] == {"cmd": "goto", "params": {"chapterKey": keys[1], "trackKey": keys[1]}}
    assert first["onRhb"]["params"]["chapterKey"] == keys[2]
    assert first["onEnd"] == {"cmd": "stop"}
    assert card(out)["content"]["playbackType"] == "interactive"
    # The player's own skipping would walk past the choice the card is asking for.
    assert card(out)["content"]["config"]["disableChapterNav"] is True
    assert card(out)["content"]["config"]["disableTrackNav"] is True
    assert [chapter.next for chapter in read_back(out).chapters] == [(1, 2), (), ()]


def test_a_third_answer_goes_on_the_end_of_the_sound(tmp_path: Path) -> None:
    sound = sounds(tmp_path, 5)
    out = tmp_path / "out"

    yoto_export.export(
        story(
            Chapter("Start", (AudioSegment(sound[0]),), next=(1, 2, 3)),
            Chapter("Left", (AudioSegment(sound[1]),), next=()),
            Chapter("Middle", (AudioSegment(sound[2]),), next=()),
            Chapter("Right", (AudioSegment(sound[3]),), next=()),
        ),
        out,
    )
    keys = [chapter["key"] for chapter in card(out)["content"]["chapters"]]

    assert [events_of(out)[0][button]["params"]["chapterKey"] for button in yoto_export.BUTTONS] == keys[1:]
    assert "stop" not in json.dumps(events_of(out)[0])
    assert read_back(out).chapters[0].next == (1, 2, 3)


def test_more_answers_than_the_card_can_give_are_said_and_dropped(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    sound = sounds(tmp_path, 6)
    out = tmp_path / "out"

    with caplog.at_level(logging.WARNING):
        yoto_export.export(
            story(
                Chapter("Start", (AudioSegment(sound[0]),), next=(1, 2, 3, 4)),
                Chapter("Left", (AudioSegment(sound[1]),), next=()),
                Chapter("Middle", (AudioSegment(sound[2]),), next=()),
                Chapter("Right", (AudioSegment(sound[3]),), next=()),
                Chapter("Over", (AudioSegment(sound[4]),), next=()),
            ),
            out,
        )

    assert "the rest is dropped" in caplog.text
    assert len(events_of(out)[0]) == 3
    assert read_back(out).chapters[0].next == (1, 2, 3)


def test_a_part_that_only_ends_the_story_stops(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"

    yoto_export.export(
        story(
            Chapter("One", (AudioSegment(sound[0]),)),
            Chapter("Two", (AudioSegment(sound[1]),), next=()),
        ),
        out,
    )

    assert events_of(out) == [{}, {"onEnd": {"cmd": "stop"}}]
    assert card(out)["content"]["playbackType"] == "linear"
    assert "disableChapterNav" not in card(out)["content"]["config"]


def test_a_jump_to_a_chapter_that_is_not_the_next_one_needs_the_buttons(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    out = tmp_path / "out"

    yoto_export.export(
        story(
            Chapter("One", (AudioSegment(sound[0]),), next=(2,)),
            Chapter("Two", (AudioSegment(sound[1]),)),
            Chapter("Three", (AudioSegment(sound[2]),)),
        ),
        out,
    )

    assert card(out)["content"]["playbackType"] == "interactive"
    assert events_of(out)[0] == {
        "onEnd": {
            "cmd": "goto",
            "params": {
                "chapterKey": card(out)["content"]["chapters"][2]["key"],
                "trackKey": card(out)["content"]["chapters"][2]["key"],
            },
        }
    }


def test_the_keys_are_the_same_on_every_run(tmp_path: Path) -> None:
    sound = sounds(tmp_path)
    chapters = (
        Chapter("One", (AudioSegment(sound[0]),), next=(1, 2)),
        Chapter("Two", (AudioSegment(sound[1]),), next=()),
        Chapter("Three", (AudioSegment(sound[2]),), next=()),
    )

    first, second = tmp_path / "first", tmp_path / "second"
    yoto_export.export(story(*chapters), first)
    yoto_export.export(story(*chapters), second)

    # A chapter's buttons name other chapters by key, so a story written twice has to
    # land on the same keys or its choices move.
    assert card(first) == card(second)


def test_the_export_is_written_by_the_command_line_and_read_back(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "yoto", "--announce", "off"]) == 0
    folder = tmp_path / "ごんぎつね"
    assert folder.is_dir(), f"expected the export named after the book, got {[p.name for p in tmp_path.iterdir()]}"

    assert sorted(p.name for p in (folder / "audio").iterdir()) == sorted(
        yoto_export.file_name(chapter["key"], chapter["title"])
        for chapter in card(folder)["content"]["chapters"]
    )
    assert (tmp_path / "ごんぎつね-yoto.zip").is_file()
    book = read_back(folder)
    assert [chapter.title for chapter in book.chapters] == ["一", "二", "三", "四", "五", "六"]
    assert book.card_uuid is None
