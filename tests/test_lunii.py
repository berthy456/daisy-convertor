"""The Lunii export: the same story in the shape Lunii's own tools read."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from daisy2telmi.extractor import AudioSegment, Book, Chapter
from daisy2telmi.lunii import LuniiError, build_story_json, write_studio_zip
from daisy2telmi.telmi_builder import build_metadata, build_nodes
from lunii_validator import NODE_SIZE, ni_bytes, validate_studio_zip

PNG = bytes([0x89, 0x50, 0x4E, 0x47]) + b"\x00" * 24
MP3 = b"\xff\xfb\x50\xc0" + b"\x00" * 200


@pytest.fixture()
def story(tmp_path: Path) -> Path:
    """A converted Telmi folder: three parts, their media, and the two JSON files."""
    book = Book(
        title="Wesh la fée",
        chapters=tuple(Chapter(f"Partie {k}", (AudioSegment(tmp_path / f"a{k}.mp3"),)) for k in range(3)),
    )
    directory = tmp_path / "story"
    (directory / "audios").mkdir(parents=True)
    (directory / "images").mkdir(parents=True)
    (directory / "title.mp3").write_bytes(MP3)
    (directory / "title.png").write_bytes(PNG)
    (directory / "cover.png").write_bytes(PNG)
    for k in range(3):
        (directory / "audios" / f"s{k}.mp3").write_bytes(MP3)
        (directory / "audios" / f"c{k}.mp3").write_bytes(MP3)
        (directory / "images" / f"m{k}.png").write_bytes(PNG)

    (directory / "metadata.json").write_text(json.dumps(build_metadata(book)), encoding="utf-8")
    nodes = build_nodes([f"s{k}" for k in range(3)], [f"c{k}.mp3" for k in range(3)])
    (directory / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")
    return directory


def read(directory: Path) -> tuple[dict, dict]:
    return (
        json.loads((directory / "metadata.json").read_text(encoding="utf-8")),
        json.loads((directory / "nodes.json").read_text(encoding="utf-8")),
    )


def test_the_archive_carries_the_story_a_lunii_reads(tmp_path, story) -> None:
    archive = write_studio_zip(story)
    with zipfile.ZipFile(archive) as zip_file:
        names = zip_file.namelist()
        story_json = json.loads(zip_file.read("story.json").decode("utf-8"))

    assert names[0] == "story.json"
    assert "thumbnail.png" in names
    assert story_json["format"] == "v1"
    assert story_json["title"] == "Wesh la fée"
    # One cover plus the six stages of the Telmi graph.
    assert len(story_json["stageNodes"]) == 7
    assert story_json["stageNodes"][0]["type"] == "cover"
    assert validate_studio_zip(archive) == []


def test_the_two_archives_describe_the_same_story(story) -> None:
    """The Lunii pack is the Telmi pack unfolded backwards: same nodes, same media."""
    metadata, nodes = read(story)
    story_json, assets = build_story_json(metadata, nodes, story)

    media = {p.name for folder in ("audios", "images") for p in (story / folder).iterdir()}
    media |= {"title.mp3", "title.png"}
    assert {source.name for source in assets.values()} == media
    assert story_json["actionNodes"][0]["id"] == "m"
    assert len(story_json["actionNodes"][0]["options"]) == 3


def test_the_items_a_story_lists_stop_at_the_lunii_export(story, caplog) -> None:
    """A Lunii card has no inventory, so the items a Telmi story carries cannot travel to
    one — nor the pictures that draw them. The export says so, rather than letting them
    vanish between the two formats without a word."""
    _, nodes = read(story)
    nodes["inventory"] = [{"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "i0.png"}]
    nodes["stages"]["s0"]["items"] = [{"type": 1, "item": 0, "number": 2}]
    (story / "images" / "i0.png").write_bytes(PNG)
    (story / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")

    with caplog.at_level("WARNING"):
        story_json, assets = build_story_json(*read(story), story)

    assert "inventory" not in story_json
    assert all("inventory" not in node and "items" not in node for node in story_json["stageNodes"])
    assert not any(source.name == "i0.png" for source in assets.values())
    assert "a Lunii card has no inventory: 1 item(s) and 1 stage(s)" in caplog.text


def test_converting_twice_writes_the_same_archive(story) -> None:
    metadata, nodes = read(story)
    first, _ = build_story_json(metadata, nodes, story)
    second, _ = build_story_json(metadata, nodes, story)
    assert first == second


def test_the_device_index_resolves_every_reference(story) -> None:
    """`ni` is 0x200 of header plus 0x2C per node, and its indices have to land."""
    metadata, nodes = read(story)
    story_json, _ = build_story_json(metadata, nodes, story)
    ni = ni_bytes(story_json)

    assert len(ni) == 0x200 + NODE_SIZE * len(story_json["stageNodes"])
    assert int.from_bytes(ni[4:8], "little") == 0x200
    assert int.from_bytes(ni[8:12], "little") == NODE_SIZE
    assert int.from_bytes(ni[12:16], "little") == len(story_json["stageNodes"])
    # The cover's own image and audio are the first two entries of the asset tables.
    assert int.from_bytes(ni[0x200 : 0x204], "little", signed=True) == 0


def test_home_leaves_the_story_the_way_the_device_expects(story) -> None:
    """A lit home with nothing behind it is the firmware's exit; a card keeps it."""
    metadata, nodes = read(story)
    story_json, _ = build_story_json(metadata, nodes, story)
    cards = [node for node in story_json["stageNodes"] if node["name"].startswith("m")]
    assert all(node["controlSettings"]["home"] and node["homeTransition"] is None for node in cards)


def test_the_wheel_turns_where_a_picture_shows_and_the_pause_where_sound_plays(story) -> None:
    """Read off a published card: the wheel is switched on where a picture shows, so the
    chapter choices scroll, and pause on the stages that are nothing but sound, so a
    chapter can be stopped."""
    metadata, nodes = read(story)
    story_json, _ = build_story_json(metadata, nodes, story)
    cards = [node for node in story_json["stageNodes"] if node["name"].startswith("m")]
    audio = [node for node in story_json["stageNodes"] if node["name"].startswith("s")]

    assert len(cards) >= 2, "the story offers more than one chapter to scroll between"
    assert all(node["image"] is not None and node["controlSettings"]["wheel"] for node in cards)
    assert all(not node["controlSettings"]["pause"] for node in cards)
    assert all(node["image"] is None and not node["controlSettings"]["wheel"] for node in audio)
    assert all(node["controlSettings"]["pause"] for node in audio)

    ni = ni_bytes(story_json)
    for index, node in enumerate(story_json["stageNodes"]):
        at = 0x200 + NODE_SIZE * index
        for offset, key in ((32, "wheel"), (38, "pause")):
            on = int.from_bytes(ni[at + offset : at + offset + 2], "little") != 0
            assert on == node["controlSettings"][key], f"{node['name']} carries the {key} where the card reads it"


def test_a_chapter_that_carries_the_cover_keeps_its_pause(story) -> None:
    """A chapter here shows the plain cover while it plays. The wheel and the pause
    follow the controls, not the picture: a chapter that plays on its own is still
    a chapter you can stop, and still one the wheel does not scroll away from."""
    metadata, nodes = read(story)
    for key, stage in nodes["stages"].items():
        if key.startswith("s"):
            stage["image"] = "play.png"
    (story / "images" / "play.png").write_bytes(PNG)
    story_json, _ = build_story_json(metadata, nodes, story)
    chapters = [node for node in story_json["stageNodes"] if node["name"].startswith("s")]

    assert all(node["image"] is not None for node in chapters)
    assert all(not node["controlSettings"]["wheel"] and node["controlSettings"]["pause"] for node in chapters)


def test_the_story_offers_itself_to_the_bedtime_playlist(story) -> None:
    """The flag only says the story can be followed without touching the machine,
    and a converted audiobook never asks for anything but the next chapter."""
    metadata, nodes = read(story)
    assert build_story_json(metadata, nodes, story)[0]["nightModeAvailable"] is True


def test_a_story_without_its_title_audio_is_refused(story) -> None:
    (story / "title.mp3").unlink()
    with pytest.raises(LuniiError, match="title.mp3"):
        write_studio_zip(story)


def test_a_folder_that_is_not_a_converted_story_is_refused(tmp_path) -> None:
    with pytest.raises(LuniiError, match="not a converted story"):
        write_studio_zip(tmp_path)
