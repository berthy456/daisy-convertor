"""The Flam `.plain.pk`: the same story in the layout the launcher loads off its card."""

from __future__ import annotations

import hashlib
import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from daisy2telmi import detector, flam_device, flam_pk, images, lif, lua_table, mp3map, story_reader
from daisy2telmi.detector import DaisyPackError
from daisy2telmi.extractor import AudioSegment, Book, Chapter, ItemOp
from daisy2telmi.flam_device import story_folder
from daisy2telmi.telmi_builder import build_metadata, build_nodes

FRAME = bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)
MP3 = FRAME * 6
CHAPTERS = 3


def _png(width: int, height: int, rows: list[bytes], depth: int = 8, colour: int = 2) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    data = b"".join(b"\x00" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(data))
        + chunk(b"IEND", b"")
    )


def _png16(values: list[list[int]]) -> bytes:
    height = len(values)
    width = len(values[0])
    rows = [b"".join(struct.pack(">H", value) for value in row) for row in values]
    return _png(width, height, rows, depth=16, colour=0)


def _pack_of(pk_path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(pk_path) as archive:
        return {info.filename: archive.read(info.filename) for info in archive.infolist()}


def _graph(pk_path: Path) -> str:
    return _body(_pack_of(pk_path))


def _body(files: dict[str, bytes]) -> str:
    return files["script/nodes.lua"].decode("utf-8")


SERIAL = "0123456789abcd"
KEY = bytes(range(16))
IV = bytes(range(16, 32))


def _device() -> flam_device.Device:
    return flam_device.Device("2.4.2", bytes.fromhex(SERIAL), KEY, IV)


def _card(tmp_path: Path, name: str = "FLAM", serial: str = SERIAL) -> Path:
    """A mounted Flam, holding the same keys `_device` writes with."""
    root = tmp_path / name
    (root / flam_device.STORIES_DIR).mkdir(parents=True)
    (root / "etc" / "library").mkdir(parents=True)
    field = bytearray(flam_device.MDF_MIN_LEN)
    field[0:2] = flam_device.MDF_HEADER
    field[flam_device.MDF_VERSION_START : flam_device.MDF_SERIAL_OFFSET] = b"main: 2.4.2-1199".ljust(48, b"\x00")
    start = flam_device.MDF_SERIAL_OFFSET
    field[start : start + flam_device.MDF_SERIAL_FIELD_LEN] = serial.encode("ascii").ljust(24, b"\x00")
    field[flam_device.MDF_KEY_OFFSET : flam_device.MDF_KEY_OFFSET + 16] = KEY
    field[flam_device.MDF_IV_OFFSET : flam_device.MDF_IV_OFFSET + 16] = IV
    (root / flam_device.MDF_FILE).write_bytes(bytes(field))
    return root


@pytest.fixture()
def story(tmp_path: Path) -> Path:
    """A converted Telmi folder: three chapters, their media, and the two JSON files.

    The pictures are real, because the pack draws every one of them again; the
    sound is a run of whole frames, so its seek table has something to walk.
    """
    directory = tmp_path / "story"
    (directory / "audios").mkdir(parents=True)
    (directory / "images").mkdir(parents=True)
    card = images.placeholder_png(320, 240)
    (directory / "title.mp3").write_bytes(MP3)
    (directory / "title.png").write_bytes(card)
    (directory / "cover.png").write_bytes(card)
    for k in range(CHAPTERS):
        (directory / "audios" / f"s{k}.mp3").write_bytes(MP3)
        (directory / "audios" / f"c{k}.mp3").write_bytes(MP3)
        (directory / "images" / f"m{k}.png").write_bytes(card)

    book = Book(
        title="Wesh la fée",
        chapters=tuple(Chapter(f"Partie {k}", (AudioSegment(directory / "audios" / f"s{k}.mp3"),)) for k in range(CHAPTERS)),
    )
    (directory / "metadata.json").write_text(json.dumps(build_metadata(book)), encoding="utf-8")
    nodes = build_nodes([f"s{k}" for k in range(CHAPTERS)], [f"c{k}.mp3" for k in range(CHAPTERS)])
    (directory / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")
    return directory


def _rewrite(story: Path, name: str, body: dict) -> None:
    (story / name).write_text(json.dumps(body), encoding="utf-8")


# The pack itself.


def test_the_pack_holds_the_files_the_launcher_reads(tmp_path, story) -> None:
    names = set(_pack_of(flam_pk.write_pack(story)))

    assert {"info.plain", "version", "uuid.bin", "main.lua", "script/nodes.lua", "script/story.lua"} <= names
    assert {"img/empty.lif", "img/title.lif", "img/thumbnail.lif"} <= names
    assert {"sounds/silent.mp3", "sounds/silent.mp3map", "sounds/title.mp3", "sounds/title.mp3map"} <= names
    assert {f"img/m{k}.lif" for k in range(CHAPTERS)} <= names
    for k in range(CHAPTERS):
        assert {f"sounds/s{k}.mp3", f"sounds/s{k}.mp3map"} <= names
        assert {f"sounds/c{k}.mp3", f"sounds/c{k}.mp3map"} <= names


def test_the_entries_are_stored_and_in_the_launchers_order(tmp_path, story) -> None:
    pack = flam_pk.write_pack(story)
    with zipfile.ZipFile(pack) as archive:
        infos = archive.infolist()

    assert [info.compress_type for info in infos] == [zipfile.ZIP_STORED] * len(infos)
    assert [info.filename for info in infos[:4]] == ["info.plain", "version", "main.lua", "script/nodes.lua"]
    assert infos[-1].filename == "uuid.bin"


def test_the_pack_is_named_after_its_title_and_its_id(tmp_path, story) -> None:
    pack = flam_pk.write_pack(story)
    assert pack.parent == tmp_path
    assert pack.name == flam_pk.pack_name("Wesh la fée", _pack_of(pack)["uuid.bin"])
    assert pack.name.startswith("Wesh_la_f_e.flam.")
    assert pack.name.endswith(".plain.pk")


def test_a_name_typed_with_the_launchers_tail_on_it_is_given_only_one(tmp_path) -> None:
    """A name typed out with the tail already on it keeps the story's own digest."""
    digest = bytes.fromhex("3f2a1b4c5d6e7f8091a2b3c4d5e6f708")
    assert flam_pk.pack_name("Mon hotel.plain.pk", digest) == "Mon_hotel.flam.3F2A1B4C.plain.pk"
    assert flam_pk.pack_name("Mon hotel.PLAIN.PK ", digest) == "Mon_hotel.flam.3F2A1B4C.plain.pk"


def test_the_pack_can_be_written_where_the_caller_asks(tmp_path, story) -> None:
    wanted = tmp_path / "elsewhere" / "story.plain.pk"
    assert flam_pk.write_pack(story, wanted) == wanted
    assert wanted.is_file()


def test_the_runtime_the_story_runs_on_is_inside_the_pack(tmp_path, story) -> None:
    files = _pack_of(flam_pk.write_pack(story))
    shipped = flam_pk._runtime()

    assert set(files) & set(shipped) == set(shipped)
    assert all(files[name] == body for name, body in shipped.items())
    assert files["main.lua"] == (flam_pk.RUNTIME / "engine" / "main.lua").read_bytes()


# What the launcher lists the story under.


def test_info_plain_is_the_four_lines_the_launcher_reads(tmp_path, story) -> None:
    lines = _pack_of(flam_pk.write_pack(story))["info.plain"].decode("utf-8").split("\n")
    assert lines == ["Wesh la fée", "Wesh la fée", flam_pk.INFO_ID, "Wesh la fée"]


def test_a_category_becomes_the_second_line(tmp_path, story) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["category"] = "Aventure"
    _rewrite(story, "metadata.json", metadata)
    lines = _pack_of(flam_pk.write_pack(story))["info.plain"].decode("utf-8").split("\n")
    assert lines[1] == "Aventure"


def test_version_is_the_container_the_launcher_opens(tmp_path, story) -> None:
    assert _pack_of(flam_pk.write_pack(story))["version"] == flam_pk.VERSION == b"1"


def test_uuid_bin_is_the_story_uuid_as_sixteen_bytes(tmp_path, story) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    digest = _pack_of(flam_pk.write_pack(story))["uuid.bin"]
    assert len(digest) == 16
    assert digest == hashlib.md5(metadata["uuid"].encode("utf-8")).digest()


def test_the_id_is_the_same_for_the_same_story_and_another_for_another(tmp_path, story) -> None:
    first = _pack_of(flam_pk.write_pack(story))["uuid.bin"]
    second = _pack_of(flam_pk.write_pack(story))
    assert first == second["uuid.bin"]

    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["uuid"] = "00000000-0000-0000-0000-000000000000"
    _rewrite(story, "metadata.json", metadata)
    assert _pack_of(flam_pk.write_pack(story))["uuid.bin"] != first


def test_a_story_that_says_no_uuid_still_gets_a_stable_one(tmp_path, story, caplog) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata.pop("uuid")
    _rewrite(story, "metadata.json", metadata)
    with caplog.at_level("WARNING"):
        first = _pack_of(flam_pk.write_pack(story))["uuid.bin"]
        second = _pack_of(flam_pk.write_pack(story))["uuid.bin"]
    assert first == second
    assert len(first) == 16
    assert "no uuid" in caplog.text


def test_a_story_read_off_a_card_keeps_the_id_the_card_named_it_by(tmp_path, story) -> None:
    """The card names its story folder by a hash of the uuid; hashing it again writes a second story."""
    card_uuid = "9a36cccd-1111-2222-3333-444444444444"
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["card_uuid"] = card_uuid
    _rewrite(story, "metadata.json", metadata)

    assert _pack_of(flam_pk.write_pack(story))["uuid.bin"] == bytes.fromhex(card_uuid.replace("-", ""))


def test_a_card_uuid_that_is_not_an_id_is_refused(tmp_path, story) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["card_uuid"] = "not a story id"
    _rewrite(story, "metadata.json", metadata)

    with pytest.raises(flam_pk.FlamError, match="card_uuid"):
        flam_pk.write_pack(story)


# The story graph, as Lua.


def test_the_graph_is_one_lua_table_the_launcher_returns(tmp_path, story) -> None:
    body = _graph(flam_pk.write_pack(story))
    assert body.startswith(flam_pk.NODES_LUA_HEADER + "{\n")
    assert body.endswith("\n")
    for key in ("meta = {", "totalChapters = ", "start = {", "stages = {", "actions = {", "selector = "):
        assert key in body
    assert '": ' not in body


def test_a_choice_shows_its_options_one_at_a_time_like_a_telmi(tmp_path, story) -> None:
    """A Telmi plays every option of an action full-screen, one at a time, each with its
    own picture. The Flam's carousel shrinks them to vignettes, so the pack asks the
    launcher for the full-screen choice."""
    assert 'selector = "image"' in _graph(flam_pk.write_pack(story))


def test_the_chapters_are_counted_whatever_led_the_player_there(tmp_path, story) -> None:
    """The gauge counts every part the pack reads aloud, the card announcing it included.

    The launcher adds one chapter for each stage it enters with audio, whatever led
    the player there, so a story of three parts read over three cards is six — unless
    the card carries the role that says it is only the part's title.
    """
    assert "totalChapters = 6" in _graph(flam_pk.write_pack(story))


def test_a_branching_story_counts_the_parts_of_every_branch(tmp_path, story) -> None:
    """The gauge's total is the whole story, not the longest way through it.

    The chapter book fills up across every run the player makes, so a choice whose two
    options lead to different parts counts both, even though one run walks only one.
    """
    (story / "audios" / "s3.mp3").write_bytes(MP3)
    (story / "audios" / "c3.mp3").write_bytes(MP3)
    (story / "images" / "m3.png").write_bytes(images.placeholder_png(320, 240))
    _rewrite(
        story,
        "nodes.json",
        build_nodes(
            [f"s{k}" for k in range(4)],
            [f"c{k}.mp3" for k in range(4)],
            chapter_next=[(1, 2), (3,), (3,), ()],
            card_role="title",
        ),
    )
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert graph["totalChapters"] == 4


def test_a_part_the_launcher_cannot_name_is_numbered(tmp_path, story) -> None:
    """A title the launcher's fonts cannot draw leaves the part with its number.

    `progressionManager` keeps one chapter book entry per label: six parts all labelled
    with the "?" a foreign title leaves behind would form one entry, and the launcher's
    own fallback - the stage id - is what the chapter book was not supposed to show.
    """
    _rewrite(story, "notes.json", {f"s{k}": {"title": "一", "notes": ""} for k in range(CHAPTERS)})
    _rewrite(
        story,
        "nodes.json",
        build_nodes([f"s{k}" for k in range(CHAPTERS)], [f"c{k}.mp3" for k in range(CHAPTERS)], card_role="title"),
    )
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert [graph["stages"][f"s{k}"]["text"] for k in range(CHAPTERS)] == ["1", "2", "3"]
    assert graph["totalChapters"] == CHAPTERS


def test_two_parts_sharing_a_title_are_told_apart(tmp_path, story) -> None:
    """A label two parts share carries the number of each, for the same reason."""
    _rewrite(story, "notes.json", {f"s{k}": {"title": "Le départ", "notes": ""} for k in range(CHAPTERS)})
    _rewrite(
        story,
        "nodes.json",
        build_nodes([f"s{k}" for k in range(CHAPTERS)], [f"c{k}.mp3" for k in range(CHAPTERS)], card_role="title"),
    )
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert [graph["stages"][f"s{k}"]["text"] for k in range(CHAPTERS)] == ["Le départ 1", "Le départ 2", "Le départ 3"]
    assert graph["totalChapters"] == CHAPTERS


def test_a_card_marked_a_spoken_title_is_not_a_chapter(tmp_path, story) -> None:
    """The card announcing a part is not a chapter of its own.

    `role = "title"` is the launcher's own marker: it reads the card and shows it, and
    leaves it out of the gauge and out of the chapter menu. A story of three parts read
    over three such cards counts three.
    """
    _rewrite(
        story,
        "nodes.json",
        build_nodes(
            [f"s{k}" for k in range(CHAPTERS)], [f"c{k}.mp3" for k in range(CHAPTERS)], card_role="title"
        ),
    )
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert graph["totalChapters"] == CHAPTERS
    assert [graph["stages"][f"m{k}"].get("role") for k in range(CHAPTERS)] == ["title"] * CHAPTERS
    assert all("role" not in graph["stages"][f"s{k}"] for k in range(CHAPTERS))


def test_the_pack_begins_on_one_chapter_and_keeps_its_menu(tmp_path, story) -> None:
    """The launcher waits on an action holding several stages, where Telmi enters the one
    the start names.

    A story whose start names its chapter menu would open on a wheel of every chapter,
    and the announcement of the first would be read twice: once by the wheel, once by
    the card. The pack begins on that chapter alone and leaves the menu for home.
    """
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert graph["actions"][graph["start"]["action"]] == [{"stage": "m0"}]
    assert [entry["stage"] for entry in graph["actions"]["m"]] == ["m0", "m1", "m2"]


def test_the_pack_begins_on_whichever_option_the_start_names(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["startAction"] = {"action": "m", "index": 2}
    _rewrite(story, "nodes.json", nodes)
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert graph["actions"][graph["start"]["action"]] == [{"stage": "m2"}]


def test_a_start_that_names_no_option_is_written_as_it_is(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["startAction"] = {"action": "m", "index": 9}
    _rewrite(story, "nodes.json", nodes)
    graph = lua_table.parse(_graph(flam_pk.write_pack(story)))
    assert graph["start"] == {"action": "m", "index": 9}


def test_a_stage_name_lua_cannot_read_is_written_as_a_key(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["end"] = dict(nodes["stages"]["m0"], image=None, audio=None)
    nodes["actions"]["m"].append({"stage": "end"})
    _rewrite(story, "nodes.json", nodes)
    body = _graph(flam_pk.write_pack(story))
    assert '["end"] = {' in body
    assert "\nend = {" not in body


def test_a_number_a_table_or_a_string_that_lua_cannot_hold_is_refused(tmp_path, story) -> None:
    with pytest.raises(flam_pk.FlamError):
        flam_pk._lua(float("inf"))
    with pytest.raises(flam_pk.FlamError):
        flam_pk._lua(object())
    assert flam_pk._lua({"end": 1, "a-b": 2}) == '{\n  ["end"] = 1,\n  ["a-b"] = 2\n}'
    assert flam_pk._lua([1, "two", True, None]) == "{\n  1,\n  \"two\",\n  true,\n  nil\n}"


def test_a_title_the_launchers_fonts_do_not_carry_is_replaced(tmp_path, story, caplog) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["title"] = "のね"
    _rewrite(story, "metadata.json", metadata)
    with caplog.at_level("WARNING"):
        pack = flam_pk.write_pack(story)
    assert _pack_of(pack)["info.plain"].decode("utf-8").split("\n")[0] == "??"
    assert "fonts do not carry" in caplog.text


def test_a_quote_or_a_backslash_survives_the_lua_string(tmp_path, story) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    metadata["title"] = 'a "quoted" \\ title'
    _rewrite(story, "metadata.json", metadata)
    assert 'meta = {\n    title = "a \\"quoted\\" \\\\ title",' in _graph(flam_pk.write_pack(story))


# The pictures.


def test_a_scene_is_drawn_at_the_flams_screen(tmp_path, story) -> None:
    files = _pack_of(flam_pk.write_pack(story))
    for k in range(CHAPTERS):
        assert lif.decode(files[f"img/m{k}.lif"]).size == flam_pk.SCENE == (320, 212)


def test_the_story_card_and_the_empty_picture_have_their_own_sizes(tmp_path, story) -> None:
    files = _pack_of(flam_pk.write_pack(story))
    assert lif.decode(files["img/thumbnail.lif"]).size == flam_pk.THUMBNAIL
    assert lif.decode(files["img/empty.lif"]).size == (flam_pk.EMPTY_SIDE, flam_pk.EMPTY_SIDE)
    width, height = lif.decode(files["img/title.lif"]).size
    assert width <= flam_pk.TITLE_SLOT[0] and height <= flam_pk.TITLE_SLOT[1]


@pytest.mark.parametrize("fit", ("bandes", "rogner", "flou"))
def test_each_card_fit_draws_the_card_at_the_same_size(tmp_path, story, fit: str) -> None:
    files = _pack_of(flam_pk.write_pack(story, thumb_fit=fit))
    assert lif.decode(files["img/thumbnail.lif"]).size == flam_pk.THUMBNAIL


def test_a_story_without_a_cover_keeps_its_chapter_pictures(tmp_path, story) -> None:
    (story / "cover.png").unlink()
    (story / "title.png").unlink()
    files = _pack_of(flam_pk.write_pack(story))
    assert "img/title.lif" not in files
    assert "img/thumbnail.lif" not in files
    body = _body(files)
    assert 'image = "title.lif"' not in body
    assert 'title = {\n    audio = "title.mp3"\n  }' in body
    assert {f"img/m{k}.lif" for k in range(CHAPTERS)} <= set(files)


def test_a_chapter_plays_over_the_picture_it_brought(tmp_path, story) -> None:
    """A part that came with its own illustration keeps it: the pack draws that picture
    beside the card, and the stage that plays the audio names it instead of the card, so
    the launcher shows it across the whole time the part is heard."""
    picture = images.placeholder_png(320, 212)
    for k in range(CHAPTERS):
        (story / "images" / f"s{k}.png").write_bytes(picture)
    _rewrite(
        story,
        "nodes.json",
        build_nodes(
            [f"s{k}" for k in range(CHAPTERS)],
            [f"c{k}.mp3" for k in range(CHAPTERS)],
            False,
            [f"s{k}.png" for k in range(CHAPTERS)],
        ),
    )

    files = _pack_of(flam_pk.write_pack(story))
    assert {f"img/s{k}.lif" for k in range(CHAPTERS)} <= set(files)
    body = _body(files)
    for k in range(CHAPTERS):
        assert f'image = "s{k}.lif"' in body, f"stage s{k} shows its own picture"
        assert f'image = "m{k}.lif"' in body, "the card keeps its lettered one"


def test_a_part_that_carries_only_a_picture_is_written_without_a_sound(tmp_path, story) -> None:
    """The part a game carries with no sound of its own keeps its place in the graph and
    the picture it shows: no MP3, no seek table, and the launcher plays it silent."""
    (story / "images" / "s1.png").write_bytes(images.placeholder_png(320, 212))
    _rewrite(
        story,
        "nodes.json",
        build_nodes(
            [f"s{k}" for k in range(CHAPTERS)],
            [f"c{k}.mp3" for k in range(CHAPTERS)],
            False,
            [None, "s1.png", None],
            chapter_audio=["s0.mp3", None, "s2.mp3"],
        ),
    )

    files = _pack_of(flam_pk.write_pack(story))
    assert "sounds/s1.mp3" not in files
    assert "sounds/s1.mp3map" not in files
    assert "img/s1.lif" in files
    assert 'image = "s1.lif"' in _body(files)


def test_a_16_bit_grey_picture_keeps_its_high_byte(tmp_path) -> None:
    """Pillow saturates a 16-bit grey image at 255; the launcher keeps its high byte."""
    path = tmp_path / "grey.png"
    path.write_bytes(_png16([[0, 32768], [65535, 255]]))
    image = flam_pk._open(path)
    assert image.mode == "RGBA"
    assert image.tobytes() == b"".join(bytes((value, value, value, 255)) for value in (0, 128, 255, 0))


# The sounds and their seek tables.


def test_every_sound_comes_with_the_table_the_flam_jumps_with(tmp_path, story) -> None:
    files = _pack_of(flam_pk.write_pack(story))
    sounds = sorted(name for name in files if name.endswith(".mp3"))
    assert sounds
    for name in sounds:
        assert f"{name}map" in files
        assert mp3map.build(files[name])[0] == files[f"{name}map"]


def test_a_stage_with_no_sound_and_no_picture_uses_the_launchers_own(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["quiet"] = {"ok": None, "home": None, "control": {}}
    nodes["actions"]["m"].append({"stage": "quiet"})
    _rewrite(story, "nodes.json", nodes)
    files = _pack_of(flam_pk.write_pack(story))
    body = _body(files)
    assert "quiet = {\n      ctrl = {" in body
    assert 'image = "empty.lif"' not in body


# The inventory.


def test_the_inventory_comes_across_with_its_icons(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["inventory"] = [{"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "m0.png"}]
    nodes["stages"]["s0"]["items"] = [{"type": 1, "item": 0, "number": 2}]
    nodes["stages"]["s1"]["inventoryReset"] = True
    _rewrite(story, "nodes.json", nodes)
    files = _pack_of(flam_pk.write_pack(story))
    body = files["script/nodes.lua"].decode("utf-8")

    assert 'name = "Épée"' in body
    assert "init = 1" in body and "max = 3" in body and "display = 1" in body
    assert "type = 1" in body and "item = 0" in body and "number = 2" in body
    assert "reset = true" in body
    icons = [name for name in files if name.endswith("_inv.lif")]
    assert len(icons) == 1
    width, height = lif.decode(files[icons[0]]).size
    assert width <= flam_pk.INVENTORY[0] and height <= flam_pk.INVENTORY[1]


def test_an_inventory_that_is_not_a_list_is_refused(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["inventory"] = {"name": "Épée"}
    _rewrite(story, "nodes.json", nodes)
    with pytest.raises(flam_pk.FlamError):
        flam_pk.write_pack(story)


def test_an_inventory_operation_that_is_not_one_is_refused(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["s0"]["items"] = ["give the sword"]
    _rewrite(story, "nodes.json", nodes)
    with pytest.raises(flam_pk.FlamError):
        flam_pk.write_pack(story)


# The names the pack hands out.


def test_the_launchers_own_names_are_left_free(tmp_path, story) -> None:
    (story / "images" / "title.png").write_bytes(images.placeholder_png(64, 64))
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["extra"] = {"image": "title.png", "ok": None, "home": None, "control": {}}
    nodes["actions"]["m"].append({"stage": "extra"})
    _rewrite(story, "nodes.json", nodes)
    files = _pack_of(flam_pk.write_pack(story))
    assert "img/title_2.lif" in files
    assert files["img/title_2.lif"] != files["img/title.lif"]


def test_a_name_a_card_cannot_hold_is_renamed(tmp_path, story) -> None:
    (story / "images" / "con.png").write_bytes(images.placeholder_png(64, 64))
    (story / "images" / "é.png").write_bytes(images.placeholder_png(64, 64))
    (story / "images" / "è.png").write_bytes(images.placeholder_png(64, 64))
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    for name in ("con", "é", "è"):
        nodes["stages"][name] = {"image": f"{name}.png", "ok": None, "home": None, "control": {}}
        nodes["actions"]["m"].append({"stage": name})
    _rewrite(story, "nodes.json", nodes)
    names = set(_pack_of(flam_pk.write_pack(story)))
    assert "img/con_2.lif" in names
    assert {"img/asset.lif", "img/asset_2.lif"} <= names


def test_a_picture_the_story_names_but_does_not_have_is_refused(tmp_path, story) -> None:
    (story / "images" / "m0.png").unlink()
    with pytest.raises(flam_pk.FlamError, match="m0.png"):
        flam_pk.write_pack(story)


# What is refused before anything is written.


def test_a_folder_that_is_not_a_story_is_refused(tmp_path) -> None:
    with pytest.raises(flam_pk.FlamError):
        flam_pk.write_pack(tmp_path)


def test_a_story_with_no_start_action_is_refused(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes.pop("startAction")
    _rewrite(story, "nodes.json", nodes)
    with pytest.raises(flam_pk.FlamError, match="startAction"):
        flam_pk.write_pack(story)


def test_a_stage_that_is_not_a_stage_is_refused(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["m0"] = "a card"
    _rewrite(story, "nodes.json", nodes)
    with pytest.raises(flam_pk.FlamError, match="stage m0"):
        flam_pk.write_pack(story)


def test_an_action_with_no_stage_to_reach_is_refused(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["actions"]["m"] = [{"index": 1}]
    _rewrite(story, "nodes.json", nodes)
    with pytest.raises(flam_pk.FlamError, match="no stage"):
        flam_pk.write_pack(story)


def test_a_mac_sidecar_is_never_a_picture(tmp_path, story) -> None:
    (story / "images" / "._m0.png").write_bytes(b"metadata")
    files = _pack_of(flam_pk.write_pack(story))
    assert not [name for name in files if "._" in name]


# Reading the pack back in.


def test_the_pack_is_read_as_a_flam_story(tmp_path, story) -> None:
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        assert pack.layout == "plain"
        assert story_reader.player_of(pack) == "flam"


def test_the_pack_gives_back_the_parts_it_was_written_from(tmp_path, story) -> None:
    _rewrite(story, "notes.json", {f"s{k}": {"title": f"Partie {k}", "notes": ""} for k in range(CHAPTERS)})
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert book.title == "Wesh la fée"
    assert [chapter.title for chapter in book.chapters] == [f"Partie {k}" for k in range(CHAPTERS)]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == [f"s{k}.mp3" for k in range(CHAPTERS)]
    assert [chapter.segments[0].src.parent.name for chapter in book.chapters] == ["sounds"] * CHAPTERS
    assert [segment.src.name for segment in book.front_matter] == ["title.mp3"]


def test_a_pack_naming_a_part_after_a_node_numbers_it_instead(tmp_path, story) -> None:
    _rewrite(story, "notes.json", {f"s{k}": {"title": f"s{k + 1}", "notes": ""} for k in range(CHAPTERS)})
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert [chapter.title for chapter in book.chapters] == [f"Part {k + 1}" for k in range(CHAPTERS)]


def test_the_pack_gives_back_the_id_its_launcher_lists_it_under(tmp_path, story) -> None:
    pack = flam_pk.write_pack(story)
    with detector.open_pack(pack) as read:
        book = story_reader.read_story(read)

    assert book.identifier == story_folder(_pack_of(pack)["uuid.bin"])


def test_the_cover_comes_back_as_a_png_the_crop_tools_can_read(tmp_path, story) -> None:
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        assert pack.cover is not None
        assert pack.cover.name == "cover.png"
        assert story_reader.png_size(pack.cover) == flam_pk.THUMBNAIL


def test_the_cards_the_converter_drew_are_not_read_back_as_the_pack_s_own(tmp_path, story) -> None:
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert [chapter.image for chapter in book.chapters] == [None] * CHAPTERS


def test_a_part_keeps_the_ground_the_pack_wrote_for_it(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["s0"]["image"] = "s0.png"
    _rewrite(story, "nodes.json", nodes)
    (story / "images" / "s0.png").write_bytes(images.placeholder_png(320, 212))
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == ["s0.lif", None, None]


def test_a_card_picture_the_pack_carries_comes_back_as_a_lif(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["stages"]["m0"]["image"] = "gon.png"
    (story / "images" / "gon.png").write_bytes(images.placeholder_png(320, 212))
    _rewrite(story, "nodes.json", nodes)
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == [
        "gon.lif",
        None,
        None,
    ]


def test_the_inventory_comes_back_from_the_pack_with_its_icon(tmp_path, story) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["inventory"] = [{"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "m0.png"}]
    nodes["stages"]["m0"]["items"] = [{"type": 1, "item": 0, "number": 2}]
    nodes["stages"]["s1"]["inventoryReset"] = True
    _rewrite(story, "nodes.json", nodes)
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    assert [(item.name, item.initial_number, item.max_number, item.display) for item in book.inventory] == [
        ("Épée", 1, 3, 1)
    ]
    assert book.inventory[0].image.suffix == ".lif"
    # `m0` is a card: its operation moves onto the part it leads into.
    assert book.chapters[0].items == (ItemOp(type=1, item=0, number=2),)
    assert book.chapters[1].inventory_reset is True


def test_a_choice_survives_the_trip_onto_the_card_and_back(tmp_path, story) -> None:
    _rewrite(
        story,
        "nodes.json",
        build_nodes(
            [f"s{k}" for k in range(CHAPTERS)],
            [f"c{k}.mp3" for k in range(CHAPTERS)],
            chapter_next=[(1, 2), (2,), ()],
        ),
    )
    with detector.open_pack(flam_pk.write_pack(story)) as pack:
        book = story_reader.read_story(pack)

    # The second part leads on to the one after it, which is what `None` means.
    assert [chapter.next for chapter in book.chapters] == [(1, 2), None, ()]


def test_a_pack_folder_on_a_card_is_read_without_being_written_into(tmp_path, story) -> None:
    archive = flam_pk.write_pack(story)
    folder = tmp_path / "str" / story_folder(_pack_of(archive)["uuid.bin"])
    folder.mkdir(parents=True)
    with zipfile.ZipFile(archive) as zip_archive:
        zip_archive.extractall(folder)
    written = sorted(p.name for p in folder.iterdir())

    with detector.open_pack(folder) as pack:
        assert pack.layout == "plain"
        assert pack.root == folder
        assert pack.cover is not None and not pack.cover.is_relative_to(folder)
        assert sorted(p.name for p in folder.iterdir()) == written


def test_a_pk_holding_nothing_the_launcher_reads_is_refused(tmp_path) -> None:
    archive = tmp_path / "other.pk"
    with zipfile.ZipFile(archive, "w") as zip_archive:
        zip_archive.writestr("story.bin", b"x")
    with pytest.raises(DaisyPackError, match="no table of contents"):
        with detector.open_pack(archive):
            pass


# Writing the pack onto the card.


def test_the_items_a_story_lists_reach_the_card_with_their_pictures(tmp_path, story) -> None:
    """The story the launcher lists is the story the pack was read back as.

    The graph is written whole, ciphered as the device reads it, and the picture an item
    names is written unciphered beside it: an install that dropped either would leave a
    story on the card that lists an item the launcher cannot draw.
    """
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["inventory"] = [{"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "m0.png"}]
    nodes["stages"]["m0"]["items"] = [{"type": 1, "item": 0, "number": 2}]
    _rewrite(story, "nodes.json", nodes)
    archive = flam_pk.write_pack(story)
    files = _pack_of(archive)
    with detector.open_pack(archive) as pack:
        book = story_reader.read_story(pack)
    icon = book.inventory[0].image
    card = _card(tmp_path)

    folder = flam_device.install(archive, _device(), card)

    assert (folder / "script" / "nodes.lsf").read_bytes() == _device().encrypt(files["script/nodes.lua"])
    assert (folder / "img" / icon.name).read_bytes() == files[f"img/{icon.name}"]
    assert flam_device.read_index(card) == [story_folder(files["uuid.bin"])]


def test_a_story_on_the_card_reads_back_as_the_story_that_was_written(tmp_path, story) -> None:
    """Opening the card gives back the part list the conversion put on it."""
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    nodes["inventory"] = [{"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "m0.png"}]
    nodes["stages"]["s1"]["control"] = {"ok": True, "home": True, "autoplay": False}
    _rewrite(story, "nodes.json", nodes)
    _rewrite(story, "notes.json", {f"s{k}": {"title": f"Partie {k}", "notes": ""} for k in range(CHAPTERS)})
    card = _card(tmp_path)
    folder = flam_device.install(flam_pk.write_pack(story), _device(), card)

    with detector.open_pack(story) as written, detector.open_pack(card) as back:
        first = story_reader.read_story(written)
        read = story_reader.read_story(back)

    assert back.layout == "plain"
    assert story_reader.player_of(back) == "flam"
    assert [chapter.title for chapter in read.chapters] == [c.title for c in first.chapters]
    assert [chapter.next for chapter in read.chapters] == [c.next for c in first.chapters]
    assert [chapter.autoplay for chapter in read.chapters] == [c.autoplay for c in first.chapters]
    assert [chapter.items for chapter in read.chapters] == [c.items for c in first.chapters]
    assert [(i.name, i.initial_number, i.max_number, i.display) for i in read.inventory] == [
        (i.name, i.initial_number, i.max_number, i.display) for i in first.inventory
    ]
    assert [item.image.name for item in read.inventory] == ["m0_inv.lif"]
    assert read.identifier == folder.name
    assert read.title == first.title
    assert read.card_uuid == folder.name


def test_a_story_read_off_the_card_is_written_back_on_its_own_folder(tmp_path, story) -> None:
    """Re-converting a card's story replaces it, instead of standing beside it."""
    card = _card(tmp_path)
    folder = flam_device.install(flam_pk.write_pack(story), _device(), card)
    with detector.open_pack(card) as back:
        read = story_reader.read_story(back)

    _rewrite(story, "metadata.json", build_metadata(read))
    assert _pack_of(flam_pk.write_pack(story))["uuid.bin"] == bytes.fromhex(folder.name.replace("-", ""))


def test_a_backup_carries_the_story_and_not_the_card(tmp_path, story) -> None:
    """The pack a backup writes is the story decrypted, with the card's own file left out."""
    card = _card(tmp_path)
    written = flam_pk.write_pack(story)
    files = _pack_of(written)
    folder = flam_device.install(written, _device(), card)

    pack = flam_device.backup(card, folder.name, tmp_path / "backup")

    backed = _pack_of(pack)
    assert pack.name == flam_pk.pack_name("Wesh la fée", bytes.fromhex(folder.name.replace("-", "")))
    assert backed == files
    assert flam_device.KEY_FILE.encode() not in pack.read_bytes()
    assert (folder / flam_device.KEY_FILE).read_bytes().startswith(SERIAL.encode("ascii"))


def test_a_backed_up_story_goes_onto_another_flam(tmp_path, story) -> None:
    """A story copied off one card lands on another, keyed to that one.

    The backup holds no serial, so the second card's `key` is its own: the file the
    device reads to tell a story written for it from one copied in from elsewhere.
    """
    other = "ffeeddccbbaa9988"
    first, second = _card(tmp_path), _card(tmp_path, "FLAM2", other)
    folder = flam_device.install(flam_pk.write_pack(story), _device(), first)
    pack = flam_device.backup(first, folder.name, tmp_path / "backup")

    moved = flam_device.install(pack, flam_device.Device("2.4.2", bytes.fromhex(other), KEY, IV), second)

    assert moved.name == folder.name
    assert (moved / flam_device.KEY_FILE).read_bytes().startswith(other.encode("ascii"))
    assert flam_device.read_index(second) == [folder.name]
    with detector.open_pack(first) as source, detector.open_pack(pack) as archive:
        assert [c.title for c in story_reader.read_story(source).chapters] == [
            c.title for c in story_reader.read_story(archive).chapters
        ]
