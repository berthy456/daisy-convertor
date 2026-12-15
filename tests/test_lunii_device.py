"""Writing a story onto the Lunii: its keys, its story folder and its story list."""

from __future__ import annotations

import shutil
import zipfile
from collections import namedtuple
from pathlib import Path
from uuid import UUID as record

import pytest

from daisy2telmi import lunii_device, settings, story_names, story_origin, tea

UUID = bytes.fromhex("3f2a1b4c5d6e7f8091a2b3c4d5e6f708")
FOLDER = "D5E6F708"
OTHER = bytes.fromhex("00112233445566778899aabbccddeeff")
DEVICE_KEY = bytes.fromhex("9e3779b9c2b2ae3549f2f0b8c1c2d3e4")
STEMS = ["0a1b2c3d", "1e2f3a4b", "5c6d7e8f", "90a1b2c3", "44d5e6f7", "88a9b0c1"]


def _md(
    version: int = 1,
    firmware: tuple[int, int] = (1, 0),
    snu: bytes = bytes(range(1, 9)),
    vid: int = 0x0C45,
    pid: int = 0x6820,
    key: bytes = DEVICE_KEY,
    size: int = 512,
) -> bytes:
    md = bytearray(max(size, 512))
    md[0:2] = version.to_bytes(2, "little")
    md[6:8] = firmware[0].to_bytes(2, "little")
    md[8:10] = firmware[1].to_bytes(2, "little")
    md[0x0A:0x12] = snu
    md[0x12:0x14] = vid.to_bytes(2, "little")
    md[0x14:0x16] = pid.to_bytes(2, "little")
    # The firmware reads the device key out of these 256 bytes with its halves swapped.
    plain = key[8:16] + key[0:8] + bytes(240)
    md[0x100:0x200] = tea.encrypt(plain, lunii_device.GENERIC_KEY)
    return bytes(md[:size])


def _device() -> lunii_device.Device:
    return lunii_device.Device(1, "1.0", "0102030405060708", DEVICE_KEY)


def _block(size: int, seed: int) -> bytes:
    return bytes((index * 13 + seed * 29 + 7) % 256 for index in range(size))


def _pack(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for name, data in entries:
            # A ZipInfo keeps writestr from reading the name's last character, which
            # a 3.11 answers with an IndexError of its own when the name is empty.
            archive.writestr(zipfile.ZipInfo(name), data)
    return path


def _records() -> bytes:
    return b"".join(b"000\\" + stem.encode("ascii") for stem in STEMS)


def _story_entries() -> list[tuple[str, bytes]]:
    return (
        [
            ("nm", b""),
            ("li.plain", b"Le loup et le renard".ljust(512, b"\x00")),
            ("ni", _block(96, 1)),
            ("ri.plain", _records()),
            ("si.plain", _records()),
            ("bt", bytes(64)),
        ]
        + [(f"rf/000/{stem}.bmp", _block(600, index)) for index, stem in enumerate(STEMS)]
        + [(f"sf/000/{stem}.mp3", _block(700, index)) for index, stem in enumerate(STEMS)]
        + [
            ("uuid.bin", UUID),
            ("_metadata.json", b"{}"),
            ("_thumbnail.png", b"\x89PNG"),
        ]
    )


def _card(tmp_path: Path, name: str = "LUNII", key: bytes = DEVICE_KEY) -> Path:
    root = tmp_path / name
    (root / ".content").mkdir(parents=True)
    (root / ".md").write_bytes(_md(key=key))
    (root / ".pi").write_bytes(OTHER)
    return root


def _zip_names(pack: Path) -> list[str]:
    with zipfile.ZipFile(pack) as archive:
        return sorted(archive.namelist())


def _zip_entries(pack: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(pack) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


# The card's own file.


def test_the_md_gives_the_version_the_firmware_the_serial_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / ".md"
    path.write_bytes(_md())
    device = lunii_device.read_md(path)
    assert device.version == lunii_device.LUNII_V1
    assert device.firmware == "1.0"
    assert device.snu == "0102030405060708"
    assert device.device_key == DEVICE_KEY
    assert "1.0" in repr(device)
    assert DEVICE_KEY.hex() not in repr(device)


def test_a_v2_card_is_read_too(tmp_path: Path) -> None:
    path = tmp_path / ".md"
    path.write_bytes(_md(vid=0x0483, pid=0xA341, firmware=(2, 14)))
    device = lunii_device.read_md(path)
    assert device.version == lunii_device.LUNII_V2
    assert device.firmware == "2.14"


@pytest.mark.parametrize("size", [112, 128])
def test_a_v3_card_is_refused(tmp_path: Path, size: int) -> None:
    path = tmp_path / ".md"
    path.write_bytes(_md(version=6, size=size))
    with pytest.raises(lunii_device.LuniiDeviceError, match="AES"):
        lunii_device.read_md(path)


@pytest.mark.parametrize(
    "vid, pid", [(0x0C45, 0x1234), (0x1234, 0x6820), (0x0C45, 0x6830), (0x0000, 0x0000)]
)
def test_a_card_of_an_unknown_make_is_refused(tmp_path: Path, vid: int, pid: int) -> None:
    path = tmp_path / ".md"
    path.write_bytes(_md(vid=vid, pid=pid))
    with pytest.raises(lunii_device.LuniiDeviceError, match="USB"):
        lunii_device.read_md(path)


@pytest.mark.parametrize("version, size", [(0, 512), (5, 256), (8, 512), (1, 511), (1, 1024)])
def test_an_md_that_is_not_a_v1_or_v2_cards_own_is_refused(tmp_path: Path, version: int, size: int) -> None:
    path = tmp_path / ".md"
    path.write_bytes(_md(version=version, size=size))
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.read_md(path)


def test_a_md_that_cannot_be_read_is_refused(tmp_path: Path) -> None:
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.read_md(tmp_path / "absent")


# The story folder and the names inside it.


def test_the_folder_is_the_uuids_last_eight_characters() -> None:
    assert lunii_device.story_folder(UUID) == FOLDER
    assert lunii_device.story_folder(OTHER) == "CCDDEEFF"
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.story_folder(UUID[:15])


@pytest.mark.parametrize(
    "entry, name",
    [
        ("li.plain", "li"),
        ("LI.PLAIN", "li"),
        ("ri.plain", "ri"),
        ("si.plain", "si"),
        ("ni", "ni"),
        ("nm", "nm"),
        ("bt", "bt"),
        ("rf/000/0a1b2c3d.bmp", "rf/000/0A1B2C3D"),
        ("rf/000/0A1B2C3D.BMP", "rf/000/0A1B2C3D"),
        ("sf/000/0a1b2c3d.mp3", "sf/000/0A1B2C3D"),
        ("rf/000/abcd.bmp", "rf/000/abcd"),
        ("rf/000/abcdefg.mp3", "rf/000/abcdefg"),
        ("rf\\000\\0a1b2c3d.bmp", "rf/000/0A1B2C3D"),
    ],
)
def test_a_pack_name_becomes_the_cards_own_name(entry: str, name: str) -> None:
    assert lunii_device.card_name(entry) == name


@pytest.mark.parametrize(
    "entry, key",
    [
        ("ni", None),
        ("nm", None),
        ("bt", "device"),
        ("li", "generic"),
        ("ri", "generic"),
        ("si", "generic"),
        ("rf/000/0A1B2C3D", "generic"),
        ("sf/000/0A1B2C3D", "generic"),
    ],
)
def test_the_key_each_file_is_ciphered_with(entry: str, key: str) -> None:
    device = _device()
    found = lunii_device.story_key(entry, device)
    if key == "generic":
        assert found == lunii_device.GENERIC_KEY
    elif key == "device":
        assert found == DEVICE_KEY
    else:
        assert found is None


@pytest.mark.parametrize(
    "entry",
    ["../escape", "/absolute", ".hidden", "rf/../escape", "rf/000/a:b.bmp", "rf//a.bmp", ""],
)
def test_a_name_the_card_cannot_hold_is_refused(tmp_path: Path, entry: str) -> None:
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries() + [(entry, b"x")])
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.install(pack, _device(), _card(tmp_path))


# Writing the pack onto the card.


def test_a_pack_is_written_ciphered_onto_the_card(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    folder = lunii_device.install(pack, _device(), card)

    assert folder == card / ".content" / FOLDER
    made = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert made == (
        {"li", "ni", "ri", "si", "bt", "nm"}
        | {f"rf/000/{stem.upper()}" for stem in STEMS}
        | {f"sf/000/{stem.upper()}" for stem in STEMS}
    )
    plain = dict(_story_entries())
    assert folder.joinpath("ni").read_bytes() == plain["ni"]
    assert folder.joinpath("nm").read_bytes() == b""
    assert folder.joinpath("li").read_bytes() == tea.cipher_head(plain["li.plain"], lunii_device.GENERIC_KEY)
    ciphered_ri = tea.cipher_head(plain["ri.plain"], lunii_device.GENERIC_KEY)
    assert folder.joinpath("ri").read_bytes() == ciphered_ri
    assert folder.joinpath("bt").read_bytes() == tea.encrypt(ciphered_ri[:0x40], DEVICE_KEY)
    for stem in STEMS:
        source = plain[f"rf/000/{stem}.bmp"]
        written = folder.joinpath(f"rf/000/{stem.upper()}").read_bytes()
        assert written[:0x200] == tea.encrypt(source[:0x200], lunii_device.GENERIC_KEY)
        assert written[0x200:] == source[0x200:]
    for name in ("uuid.bin", "_metadata.json", "_thumbnail.png"):
        assert not (card / ".content" / name).exists()
    assert not list((card / ".content").glob(".partiel-*"))


def test_the_story_joins_the_story_list(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    lunii_device.install(pack, _device(), card)

    assert (card / ".pi").read_bytes() == OTHER + UUID
    assert not (card / ".pi.hidden").exists()
    assert not list(card.glob(".pi.*"))


def test_installing_twice_replaces_the_folder_and_leaves_the_list_alone(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    lunii_device.install(pack, _device(), card)
    (card / ".content" / FOLDER / "left.over").write_bytes(b"from the first run")

    lunii_device.install(pack, _device(), card)
    assert not (card / ".content" / FOLDER / "left.over").exists()
    assert not list((card / ".content").glob(".remplace-*"))
    assert (card / ".pi").read_bytes() == OTHER + UUID


def test_a_backup_carries_the_story_and_not_the_cards_own_bt(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    folder = lunii_device.install(pack, _device(), card)

    backed = lunii_device.backup(card, record(bytes=UUID), tmp_path / "backup")
    entries = _zip_entries(backed)

    assert backed.name == f"story.lunii.{FOLDER}.plain.pk"
    assert _zip_names(backed) == sorted(
        {"li.plain", "ni", "ri.plain", "si.plain", "nm", "uuid.bin"}
        | {f"rf/000/{stem.upper()}.bmp" for stem in STEMS}
        | {f"sf/000/{stem.upper()}.mp3" for stem in STEMS}
    )
    assert "bt" not in entries
    plain = dict(_story_entries())
    for name in ("li.plain", "ri.plain", "si.plain"):
        assert entries[name] == plain[name]
    for name in ("ni", "nm"):
        assert entries[name] == plain[name]
    for stem in STEMS:
        assert entries[f"rf/000/{stem.upper()}.bmp"] == plain[f"rf/000/{stem}.bmp"]
        assert entries[f"sf/000/{stem.upper()}.mp3"] == plain[f"sf/000/{stem}.mp3"]
    assert entries["uuid.bin"] == UUID
    assert DEVICE_KEY.hex().encode() not in backed.read_bytes()
    assert (folder / "bt").read_bytes() == tea.encrypt(
        tea.cipher_head(plain["ri.plain"], lunii_device.GENERIC_KEY)[:0x40], DEVICE_KEY
    )


def test_a_backed_up_story_goes_onto_another_lunii(tmp_path: Path) -> None:
    other = bytes.fromhex("11111111222222223333333344444444")
    first, second = _card(tmp_path), _card(tmp_path, "LUNII2", other)
    folder = lunii_device.install(_pack(tmp_path / "story.lunii.pk", _story_entries()), _device(), first)
    backed = lunii_device.backup(first, record(bytes=UUID), tmp_path / "backup")

    moved = lunii_device.install(backed, lunii_device.Device(1, "1.0", "0102030405060708", other), second)
    assert moved.name == folder.name
    assert moved.joinpath("bt").read_bytes() != folder.joinpath("bt").read_bytes()
    assert moved.joinpath("bt").read_bytes() == tea.encrypt(moved.joinpath("ri").read_bytes()[:0x40], other)
    assert (second / ".pi").read_bytes() == OTHER + UUID


def test_the_stories_list_names_each_story_the_card_can_play(tmp_path: Path) -> None:
    card = _card(tmp_path)
    lunii_device.install(_pack(tmp_path / "story.lunii.pk", _story_entries()), _device(), card)

    stories = lunii_device.stories(card)
    assert [story.uuid for story in stories] == [str(record(bytes=UUID))]
    assert stories[0].folder == FOLDER and stories[0].name == FOLDER
    assert stories[0].bytes == sum(
        entry.stat().st_size for entry in (card / ".content" / FOLDER).rglob("*") if entry.is_file()
    )
    assert lunii_device.free_space(card) == shutil.disk_usage(card).free


def test_a_lunii_story_is_named_by_the_story_lists(tmp_path: Path, monkeypatch) -> None:
    """A Lunii card keeps no title, so the lists the stores publish are the only name it has."""
    card = _card(tmp_path)
    lunii_device.install(_pack(tmp_path / "story.lunii.pk", _story_entries()), _device(), card)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")
    story_names._write(
        {str(record(bytes=UUID)).lower(): {"title": "Treasure", "locales": {"fr_FR": "Le trésor"}}}
    )

    assert lunii_device.stories(card, "fr")[0].name == "Le trésor"
    assert lunii_device.stories(card)[0].name == "Treasure"


def test_a_lunii_story_no_list_names_keeps_its_folder(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    lunii_device.install(_pack(tmp_path / "story.lunii.pk", _story_entries()), _device(), card)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")

    story = lunii_device.stories(card)[0]
    assert story.title == "" and story.name == FOLDER


def test_a_lunii_story_is_marked_by_the_list_that_knows_it(tmp_path: Path, monkeypatch) -> None:
    """Every story here uses the layout the Lunii app writes, so only the lists tell the two
    origins apart: the store's own catalogue, or the community list."""
    card = _card(tmp_path)
    lunii_device.install(_pack(tmp_path / "story.lunii.pk", _story_entries()), _device(), card)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")
    story_names._write({str(record(bytes=UUID)).lower(): {"title": "Treasure", "source": "official"}})

    assert lunii_device.stories(card)[0].origin == story_origin.LUNII

    story_names._write({str(record(bytes=UUID)).lower(): {"title": "Treasure", "source": "community"}})
    assert lunii_device.stories(card)[0].origin == story_origin.UNOFFICIAL

    # No list knows it: the card's own list is what put it there, so it stays the store's.
    story_names._write({})
    assert lunii_device.stories(card)[0].origin == story_origin.LUNII


@pytest.mark.parametrize("missing", ["uuid.bin", "li.plain", "ni", "ri.plain", "si.plain"])
def test_a_pack_that_is_not_complete_is_refused(tmp_path: Path, missing: str) -> None:
    card = _card(tmp_path)
    entries = [pair for pair in _story_entries() if pair[0] != missing]
    pack = _pack(tmp_path / "story.lunii.pk", entries)
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.install(pack, _device(), card)
    assert not list((card / ".content").iterdir())


def test_two_names_that_collide_are_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    entries = _story_entries() + [("rf/000/0A1B2C3D.bmp", b"the same picture twice")]
    pack = _pack(tmp_path / "story.lunii.pk", entries)
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.install(pack, _device(), card)
    assert not list((card / ".content").iterdir())


def test_a_card_with_too_little_room_is_refused(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(lunii_device.shutil, "disk_usage", lambda path: usage(0, 0, 64))
    with pytest.raises(lunii_device.LuniiDeviceError, match="free"):
        lunii_device.install(pack, _device(), card)
    assert not list((card / ".content").iterdir())


def test_a_folder_that_is_not_a_lunii_is_refused(tmp_path: Path) -> None:
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.install(pack, _device(), tmp_path)
    (tmp_path / ".content").mkdir()
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.install(pack, _device(), tmp_path)


# The story list.


def test_the_story_list_is_raw_uuid_records(tmp_path: Path) -> None:
    path = tmp_path / ".pi"
    path.write_bytes(OTHER + UUID)
    assert lunii_device.read_index(tmp_path) == [record(bytes=OTHER), record(bytes=UUID)]


def test_an_absent_story_list_is_an_empty_menu(tmp_path: Path) -> None:
    assert lunii_device.read_index(tmp_path) == []


def test_a_hidden_story_list_is_read_too(tmp_path: Path) -> None:
    (tmp_path / ".pi.hidden").write_bytes(OTHER)
    assert lunii_device.read_hidden(tmp_path) == [record(bytes=OTHER)]
    assert lunii_device.read_hidden(tmp_path / "absent") == []


@pytest.mark.parametrize("body", [b"\x00" * 15, b"just words", b"\x00" * 17])
def test_a_story_list_the_device_cannot_read_is_refused(tmp_path: Path, body: bytes) -> None:
    (tmp_path / ".pi").write_bytes(body)
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.read_index(tmp_path)


def test_a_story_is_added_at_the_end_of_the_list(tmp_path: Path) -> None:
    card = _card(tmp_path)
    assert lunii_device.add_story(card, record(bytes=UUID)) is True
    assert (card / ".pi").read_bytes() == OTHER + UUID
    assert lunii_device.add_story(card, record(bytes=UUID)) is False
    assert lunii_device.add_story(card, record(bytes=OTHER)) is False
    assert (card / ".pi").read_bytes() == OTHER + UUID


def test_the_list_is_written_through_a_replacement_and_a_backup(tmp_path: Path) -> None:
    card = _card(tmp_path)
    lunii_device.add_story(card, record(bytes=UUID))
    assert not (card / ".pi.new").exists()
    assert not (card / ".pi.bak").exists()


def test_a_write_left_by_an_interrupted_write_stops_the_next_one(tmp_path: Path) -> None:
    card = _card(tmp_path)
    (card / ".pi.new").write_bytes(b"")
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.add_story(card, record(bytes=UUID))
    (card / ".pi.new").unlink()
    (card / ".pi.bak").write_bytes(b"")
    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.add_story(card, record(bytes=UUID))


# Where the machine put the device.


def test_a_folder_holding_the_md_and_a_story_list_is_a_lunii(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    other = tmp_path / "OTHER"
    other.mkdir()
    (other / ".md").write_bytes(_md())
    monkeypatch.setattr(lunii_device, "mount_roots", lambda: [card, other, tmp_path / "gone"])
    assert lunii_device.find_mounts() == [card]
    assert lunii_device.mount_report() == [(card, True), (other, False)]


def test_a_folder_this_user_cannot_read_is_not_a_lunii(tmp_path: Path, monkeypatch) -> None:
    """The mount table holds folders this user has no leave to look into — Debian's
    `/boot/efi` among them — and they answer with a refusal rather than an absence."""
    card = _card(tmp_path)
    efi = tmp_path / "efi"
    efi.mkdir()
    real = Path.is_file

    def refused(self: Path) -> bool:
        if self.parent == efi:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "is_file", refused)
    monkeypatch.setattr(lunii_device, "mount_roots", lambda: [efi, card])
    assert lunii_device.find_mounts() == [card]
    assert lunii_device.mount_report() == [(efi, False), (card, True)]


def test_a_folder_named_by_hand_is_taken_only_when_it_holds_the_card(tmp_path: Path) -> None:
    card = _card(tmp_path)
    (tmp_path / "OTHER").mkdir()
    assert lunii_device.named_mount(str(card)) == card
    assert lunii_device.named_mount(card) == card
    assert lunii_device.named_mount(str(tmp_path / "OTHER")) is None
    assert lunii_device.named_mount(str(tmp_path / "gone")) is None
    assert lunii_device.named_mount(None) is None
    assert lunii_device.named_mount("") is None


def test_deleting_a_story_takes_its_folder_and_its_record(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    lunii_device.install(pack, _device(), card)
    (card / ".pi.hidden").write_bytes(OTHER)

    lunii_device.delete(card, record(bytes=UUID))

    assert not (card / ".content" / FOLDER).exists()
    assert (card / ".pi").read_bytes() == OTHER
    assert (card / ".pi.hidden").read_bytes() == OTHER
    assert not (card / ".pi.new").exists()
    assert not (card / ".pi.bak").exists()


def test_deleting_one_story_leaves_the_other_record(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    lunii_device.install(pack, _device(), card)
    other = card / ".content" / "CCDDEEFF"
    other.mkdir()
    (other / "nm").write_bytes(b"une autre")
    (card / ".pi").write_bytes(UUID + OTHER)

    lunii_device.delete(card, record(bytes=UUID))

    assert (other / "nm").read_bytes() == b"une autre"
    assert (card / ".pi").read_bytes() == OTHER


def test_a_story_named_as_text_is_deleted_too(tmp_path: Path) -> None:
    """The window holds the uuid as the text the card's list carries it in."""
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.lunii.pk", _story_entries())
    lunii_device.install(pack, _device(), card)

    lunii_device.delete(card, "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f708")

    assert not (card / ".content" / FOLDER).exists()
    assert (card / ".pi").read_bytes() == OTHER


def test_a_story_the_card_does_not_hold_leaves_the_list_alone(tmp_path: Path) -> None:
    """`.pi` is only rewritten once the folder it names is known to be there: a card that
    cannot answer for the folder keeps the menu it had."""
    card = _card(tmp_path)

    with pytest.raises(lunii_device.LuniiDeviceError):
        lunii_device.delete(card, record(bytes=UUID))

    assert (card / ".pi").read_bytes() == OTHER
