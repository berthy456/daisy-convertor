"""Reading the four tables a Lunii story is written from back into a story graph."""

from __future__ import annotations

import json
import os
import struct
import zipfile
from pathlib import Path

import pytest

import lunii_tables_story as story
from daisy2telmi import audio, detector, images, lunii_pk, lunii_tables, story_reader
from daisy2telmi.detector import DaisyPackError
from daisy2telmi.extractor import AudioSegment, Book, Chapter
from daisy2telmi.telmi_builder import build_metadata, build_nodes

SAMPLE = Path(
    os.environ.get(
        "LUNII_SAMPLE", "~/chatterbox/Les Aventures Intergalacbriques.72275E37.plain.pk"
    )
).expanduser()
requires_sample = pytest.mark.skipif(not SAMPLE.is_file(), reason=f"published Lunii pack missing: {SAMPLE}")

MP3 = b"\xff\xfb\x50\xc0" + b"\x00" * 200


def read(root: Path) -> dict:
    return lunii_tables.read_tables(story.plain_folder(root))


# The tables.


def test_every_stage_is_named_by_its_place_in_the_records(tmp_path: Path) -> None:
    graph = read(tmp_path)

    assert sorted(graph["stages"]) == [f"s{index}" for index in range(len(story.STAGES))]
    assert graph["stages"]["s2"] == {
        "audio": "sf/000/33333333.mp3",
        "image": "rf/000/CCCCCCCC.bmp",
        "ok": {"action": "a3", "index": 0},
        "home": {"action": "a1", "index": 0},
        "control": {"autoplay": True},
    }


def test_the_cover_is_the_first_record(tmp_path: Path) -> None:
    graph = read(tmp_path)

    assert graph["start"] == {"action": "a0", "index": 0}
    assert graph["title"] == {
        "image": "rf/000/AAAAAAAA.bmp",
        "audio": "sf/000/11111111.mp3",
    }


def test_an_action_is_the_run_of_stages_its_options_land_on(tmp_path: Path) -> None:
    """Two stages whose Back leads to the same run of `li` walk back to the same menu."""
    graph = read(tmp_path)

    assert graph["actions"] == {
        "a0": [{"stage": "s1"}],
        "a1": [{"stage": "s2"}, {"stage": "s3"}],
        "a3": [{"stage": "s4"}],
        "a4": [{"stage": "s4"}],
    }


def test_a_stage_naming_no_picture_keeps_the_one_it_was_reached_on(tmp_path: Path) -> None:
    """`-1` is the device's "keep what is on the screen": the branch's own scene, which only
    the walk from the cover says which one is."""
    graph = read(tmp_path)

    assert story.STAGES[4][0] == story.NO
    assert graph["stages"]["s4"]["image"] == "rf/000/CCCCCCCC.bmp"


def test_the_title_is_the_one_the_story_is_listed_under(tmp_path: Path) -> None:
    assert read(tmp_path)["meta"]["title"] == story.TITLE


def test_the_names_a_card_writes_are_read_too(tmp_path: Path) -> None:
    """A card holds the tables under their own names and its media without a suffix."""
    story.plain_folder(tmp_path)
    for name in ("li", "ri", "si"):
        (tmp_path / f"{name}.plain").rename(tmp_path / name)
    for stem in story.PICTURES:
        (tmp_path / "rf" / "000" / f"{stem}.bmp").rename(tmp_path / "rf" / "000" / stem)
    for stem in story.SOUNDS:
        (tmp_path / "sf" / "000" / f"{stem}.mp3").rename(tmp_path / "sf" / "000" / stem)
    (tmp_path / "info.plain").rename(tmp_path / "info")

    graph = lunii_tables.read_tables(tmp_path)

    assert graph["stages"]["s2"]["image"] == "rf/000/CCCCCCCC"
    assert graph["stages"]["s2"]["audio"] == "sf/000/33333333"
    assert graph["meta"]["title"] == story.TITLE


@pytest.mark.parametrize(
    "name",
    [
        "ni",
        "li.plain",
        "ri.plain",
        "si.plain",
    ],
)
def test_a_story_without_one_of_the_four_tables_is_refused(tmp_path: Path, name: str) -> None:
    story.plain_folder(tmp_path)
    (tmp_path / name).unlink()

    with pytest.raises(DaisyPackError):
        lunii_tables.read_tables(tmp_path)


def test_records_the_header_counts_but_the_table_does_not_hold_are_refused(tmp_path: Path) -> None:
    story.plain_folder(tmp_path)
    (tmp_path / "ni").write_bytes((tmp_path / "ni").read_bytes()[: story.HEAD_LENGTH + 44])

    with pytest.raises(DaisyPackError):
        lunii_tables.read_tables(tmp_path)


def test_a_table_that_is_not_a_whole_stage_index_is_refused(tmp_path: Path) -> None:
    story.plain_folder(tmp_path)
    (tmp_path / "li.plain").write_bytes(b"\x01\x00\x00")

    with pytest.raises(DaisyPackError):
        lunii_tables.read_tables(tmp_path)


# The story the tables describe.


def test_a_pack_of_tables_reads_back_as_a_story(tmp_path: Path) -> None:
    story.plain_folder(tmp_path)

    with detector.open_pack(tmp_path) as pack:
        assert pack.layout == "lunii"
        book = story_reader.read_story(pack)

    assert book.title == story.TITLE
    assert book.cover.name == "AAAAAAAA.bmp"
    # The menu screen names no Back of its own: the player is already on it, so it is a card
    # the parts hang off, not a part itself.
    assert [chapter.title for chapter in book.chapters] == ["Part 1", "Part 2", "Part 3"]
    assert [chapter.image.name for chapter in book.chapters] == [
        "CCCCCCCC.bmp",
        "DDDDDDDD.bmp",
        "CCCCCCCC.bmp",
    ]
    # Both chapters walk onto the last screen: the first names it across the other chapter,
    # the second is simply followed by it.
    assert [chapter.next for chapter in book.chapters] == [(2,), None, ()]
    assert [chapter.autoplay for chapter in book.chapters] == [True, True, True]


def test_a_story_is_read_with_the_player_that_lists_its_parts(tmp_path: Path) -> None:
    story.plain_folder(tmp_path)

    with detector.open_pack(tmp_path) as pack:
        assert story_reader.player_of(pack) == "lunii"


@requires_sample
def test_a_published_pack_reads_back_as_the_story_it_plays() -> None:
    """The pack a published Lunii story ships in: its own tables, not ones this tool wrote."""
    with zipfile.ZipFile(SAMPLE) as archive:
        _, _, _, _, stages, pictures, sounds = struct.unpack("<HHIIIII", archive.read("ni")[:24])

    with detector.open_pack(SAMPLE) as pack:
        assert pack.layout == "lunii"
        book = story_reader.read_story(pack)

    assert (stages, pictures, sounds) == (31, 15, 26)
    assert len(book.chapters) == 26
    assert all(chapter.segments for chapter in book.chapters)
    assert all(chapter.image is not None for chapter in book.chapters)


def test_the_pack_this_tool_writes_reads_back_as_the_same_story(tmp_path: Path, monkeypatch) -> None:
    """The writer and the reader agree: a story sent to a Lunii comes back with its parts."""
    monkeypatch.setattr(audio, "probe", lambda src: ("mp3", 44100, "mono"))
    card = images.placeholder_png(320, 240, "bw")
    directory = tmp_path / "story"
    (directory / "audios").mkdir(parents=True)
    (directory / "images").mkdir(parents=True)
    (directory / "title.mp3").write_bytes(MP3)
    (directory / "title.png").write_bytes(card)
    (directory / "cover.png").write_bytes(card)
    for index in range(3):
        (directory / "audios" / f"s{index}.mp3").write_bytes(MP3)
        (directory / "audios" / f"c{index}.mp3").write_bytes(MP3)
        (directory / "images" / f"m{index}.png").write_bytes(card)
    book = Book(
        title="Wesh la fée",
        chapters=tuple(
            Chapter(f"Partie {index}", (AudioSegment(tmp_path / f"a{index}.mp3"),))
            for index in range(3)
        ),
    )
    (directory / "metadata.json").write_text(json.dumps(build_metadata(book)), encoding="utf-8")
    nodes = build_nodes([f"s{k}" for k in range(3)], [f"c{k}.mp3" for k in range(3)])
    (directory / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")

    with detector.open_pack(lunii_pk.write_pack(directory)) as pack:
        assert pack.layout == "lunii"
        read = story_reader.read_story(pack)

    assert read.title == "Wesh la fée"
    assert len(read.chapters) == 3
