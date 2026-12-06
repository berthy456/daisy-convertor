"""Writing a story onto a Merlin card: its records, its files and the card's own content."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import pytest

from daisy2telmi import merlin, merlin_device
from daisy2telmi.cli import main
from daisy2telmi.merlin import Item

CARD_BOOK = "Le loup et les sept chevreaux"
CARD_PARTS = ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222")
OUR_PARTS = ("33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444")


def _card(tmp_path: Path) -> Path:
    """A card as the device left it: its own files at the root, and a story already on it."""
    root = tmp_path / "MERLIN"
    root.mkdir()
    (root / "sleep.cfg").write_bytes(b"the device made this")
    (root / "wifi.cfg").write_bytes(b"the device made this")
    (root / "default").mkdir()
    (root / "default" / "sleep.mp3").write_bytes(b"the device made this")
    card = merlin.Playlist()
    book = card.folder(card.add(0, merlin.KIND_ROOT, "Root").id, CARD_BOOK)
    for at, name in enumerate(CARD_PARTS):
        card.audio(book.id, f"Partie {at + 1}", name).add_time = 1_700_000_000 + at
        (root / f"{name}.mp3").write_bytes(b"mp3-" + name.encode())
    card.write(root / merlin.PLAYLIST)
    return root


def _ours(merge_into: Path | None = None) -> merlin.Playlist:
    """The records the Merlin export writes for one story: a root, the book, one record per part."""
    card = merlin.Playlist(merlin.read_playlist(merge_into) if merge_into else ())
    root = card.root() or card.add(0, merlin.KIND_ROOT, "Root")
    book = card.folder(root.id, "Calico Jack")
    for at, name in enumerate(OUR_PARTS):
        card.audio(book.id, f"Part {at + 1}", name).add_time = 1_800_000_000 + at
    return card


def _pack(tmp_path: Path, playlist: merlin.Playlist, extra: dict[str, bytes] = {}) -> Path:
    """The zip the export writes: the card's files flat, its playlist, and the note for a copy by hand."""
    made = tmp_path / "card"
    made.mkdir(exist_ok=True)
    playlist.write(made / merlin.PLAYLIST)
    path = tmp_path / "calico-jack-merlin.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(merlin.PLAYLIST, (made / merlin.PLAYLIST).read_bytes())
        archive.writestr(merlin.IMPORT_FILE, merlin.IMPORT_NOTE)
        for name in OUR_PARTS:
            archive.writestr(f"{name}.mp3", b"mp3-" + name.encode())
            archive.writestr(f"{name}.jpg", b"jpg-" + name.encode())
        for name, data in extra.items():
            archive.writestr(name, data)
    return path


def _install(tmp_path: Path, card: Path, playlist: merlin.Playlist | None = None, extra: dict[str, bytes] = {}):
    pack = _pack(tmp_path, playlist or _ours(), extra)
    return merlin_device.install(pack, merlin_device.read_card(card), card)


# The card.


def test_a_card_is_the_one_carrying_the_menu_the_device_reads(tmp_path) -> None:
    assert merlin_device.is_merlin(_card(tmp_path))

    stick = tmp_path / "USB"
    stick.mkdir()
    (stick / "notes.txt").write_bytes(b"x")
    assert not merlin_device.is_merlin(stick)

    broken = tmp_path / "BROKEN"
    broken.mkdir()
    (broken / merlin.PLAYLIST).write_bytes(b"not a whole record")
    assert not merlin_device.is_merlin(broken), "a file the device cannot read is not a card's menu"

    menu = tmp_path / "MENU"
    menu.mkdir()
    (menu / merlin.PLAYLIST).write_bytes(
        merlin.pack(Item(id=1, parent=0, order=0, kind=merlin.KIND_FOLDER, title="Contes"))
    )
    assert not merlin_device.is_merlin(menu), "a playlist with no root record is not a card's menu"


def test_a_folder_this_user_cannot_read_is_not_a_card(tmp_path, monkeypatch) -> None:
    efi = tmp_path / "efi"
    efi.mkdir()
    real = Path.is_file

    def refused(self: Path) -> bool:
        if self.parent == efi:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "is_file", refused)
    assert not merlin_device.is_merlin(efi)


def test_the_mount_report_names_each_disk_and_which_one_is_a_card(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    card = _card(tmp_path)
    stick = tmp_path / "USB"
    stick.mkdir()
    monkeypatch.setattr(merlin_device, "mount_roots", lambda: [card, stick])
    assert merlin_device.mount_report() == [(card, True), (stick, False)]
    assert merlin_device.find_mounts() == [card]
    assert merlin_device.named_mount(str(card)) == card
    assert merlin_device.named_mount(str(stick)) is None
    assert merlin_device.named_mount(None) is None


def test_the_card_is_named_by_its_root_record_and_how_many_it_holds(tmp_path) -> None:
    card = merlin_device.read_card(_card(tmp_path))
    assert card.root.kind == merlin.KIND_ROOT
    assert card.records == 4, "a root, the book and its two parts"
    assert "4 record(s)" in repr(card)

    stick = tmp_path / "USB"
    stick.mkdir()
    with pytest.raises(merlin_device.MerlinDeviceError, match="not a mounted Merlin"):
        merlin_device.read_card(stick)


# The records.


def test_the_story_s_records_join_the_card_s_own(tmp_path) -> None:
    card = _card(tmp_path)
    before = merlin.read_playlist(card / merlin.PLAYLIST)

    _install(tmp_path, card)

    written = merlin.read_playlist(card / merlin.PLAYLIST)
    assert len(written) == len(before) + 1 + len(OUR_PARTS)
    assert written[1 : len(before)] == before[1:], (
        "every record of the card's own comes back as it was, its root's count aside"
    )
    assert written[0].children == before[0].children + 1, "the card's root gained our story"

    ours = written[len(before) :]
    book, *parts = ours
    assert book.title == "Calico Jack"
    assert book.parent == before[0].id, "our story hangs under the card's own root"
    assert book.order == 1, "and after the story the card already held"
    assert book.children == len(OUR_PARTS)
    assert [part.parent for part in parts] == [book.id] * len(parts)
    assert [part.order for part in parts] == [0, 1]
    assert [part.name for part in parts] == list(OUR_PARTS)
    assert len({item.id for item in written}) == len(written), "no two records share an id"


def test_a_playlist_written_over_the_card_s_own_is_installed_as_it_stands(tmp_path) -> None:
    """`--merlin-merge` already read this card's file, so its records are installed, not merged again."""
    card = _card(tmp_path)
    before = merlin.read_playlist(card / merlin.PLAYLIST)

    _install(tmp_path, card, _ours(merge_into=card / merlin.PLAYLIST))

    written = merlin.read_playlist(card / merlin.PLAYLIST)
    assert len(written) == len(before) + 1 + len(OUR_PARTS)
    assert written[1 : len(before)] == before[1:], "the card's own records appear once each"
    assert written[0].children == before[0].children + 1, "and the merged file already counted ours"


def test_a_card_holding_nothing_but_its_root_still_takes_the_story(tmp_path) -> None:
    card = _card(tmp_path)
    merlin.write_playlist(card / merlin.PLAYLIST, merlin.read_playlist(card / merlin.PLAYLIST)[:1])

    _install(tmp_path, card)

    written = merlin.read_playlist(card / merlin.PLAYLIST)
    assert [item.title for item in written] == ["Root", "Calico Jack", "Part 1", "Part 2"]
    assert written[1].order == 0


# The files.


def test_the_card_files_land_at_its_root_and_the_note_for_a_copy_by_hand_stays_off_it(tmp_path) -> None:
    card = _card(tmp_path)

    _install(tmp_path, card)

    for name in OUR_PARTS:
        assert (card / f"{name}.mp3").read_bytes() == b"mp3-" + name.encode()
        assert (card / f"{name}.jpg").read_bytes() == b"jpg-" + name.encode()
    assert not (card / merlin.IMPORT_FILE).exists()
    assert not (card / f"{merlin.PLAYLIST}.new").exists()
    assert not (card / f"{merlin.PLAYLIST}.bak").exists()


def test_the_files_the_device_made_are_left_alone(tmp_path) -> None:
    card = _card(tmp_path)
    kept = {name: (card / name).read_bytes() for name in ("sleep.cfg", "wifi.cfg")}
    kept["default/sleep.mp3"] = (card / "default" / "sleep.mp3").read_bytes()

    _install(tmp_path, card)

    assert kept["sleep.cfg"] == (card / "sleep.cfg").read_bytes()
    assert kept["wifi.cfg"] == (card / "wifi.cfg").read_bytes()
    assert kept["default/sleep.mp3"] == (card / "default" / "sleep.mp3").read_bytes()


def test_a_pack_naming_a_file_the_device_made_is_refused(tmp_path) -> None:
    card = _card(tmp_path)
    with pytest.raises(merlin_device.MerlinDeviceError, match="the device made"):
        _install(tmp_path, card, extra={"sleep.cfg": b"ours"})


def test_a_pack_naming_a_file_the_card_already_holds_is_refused(tmp_path) -> None:
    """Every name the export writes is a uuid it made, so this is a hand-built pack."""
    card = _card(tmp_path)
    with pytest.raises(merlin_device.MerlinDeviceError, match="already on the card"):
        _install(tmp_path, card, extra={f"{CARD_PARTS[0]}.mp3": b"ours"})
    assert (card / f"{CARD_PARTS[0]}.mp3").read_bytes() == b"mp3-" + CARD_PARTS[0].encode()


def test_a_pack_holding_a_folder_is_refused(tmp_path) -> None:
    card = _card(tmp_path)
    with pytest.raises(merlin_device.MerlinDeviceError, match="no folders|has none"):
        _install(tmp_path, card, extra={"audios/one.mp3": b"ours"})


def test_a_pack_with_no_playlist_is_refused(tmp_path) -> None:
    card = _card(tmp_path)
    pack = tmp_path / "story.zip"
    with zipfile.ZipFile(pack, "w") as archive:
        archive.writestr(f"{OUR_PARTS[0]}.mp3", b"mp3")
    with pytest.raises(merlin_device.MerlinDeviceError, match="missing from the pack"):
        merlin_device.install(pack, merlin_device.read_card(card), card)


def test_a_card_that_is_not_a_card_refuses_the_pack(tmp_path) -> None:
    stick = tmp_path / "USB"
    stick.mkdir()
    pack = _pack(tmp_path, _ours())
    with pytest.raises(merlin_device.MerlinDeviceError, match="not a mounted Merlin"):
        merlin_device.install(pack, merlin_device.Device([Item(1, 0, 0, merlin.KIND_ROOT, title="Root")]), stick)


def test_a_menu_that_cannot_be_written_takes_its_media_back_off_the_card(tmp_path, monkeypatch) -> None:
    card = _card(tmp_path)
    before = (card / merlin.PLAYLIST).read_bytes()

    def refuse(path: Path, body: bytes) -> None:
        raise OSError(30, "Read-only file system", str(path))

    monkeypatch.setattr(merlin_device, "_write_verified", refuse)
    with pytest.raises(OSError):
        _install(tmp_path, card)

    assert (card / merlin.PLAYLIST).read_bytes() == before, "the card's own menu is untouched"
    for name in OUR_PARTS:
        assert not (card / f"{name}.mp3").exists(), "and the story's files are not left on it"
    assert (card / f"{CARD_PARTS[0]}.mp3").is_file()


def test_a_card_left_with_the_wreck_of_an_interrupted_write_is_refused(tmp_path) -> None:
    card = _card(tmp_path)
    (card / f"{merlin.PLAYLIST}.new").write_bytes(b"half a menu")
    with pytest.raises(merlin_device.MerlinDeviceError, match="interrupted write"):
        _install(tmp_path, card)


# The command line.


def test_the_command_lists_each_disk_and_says_which_one_is_a_card(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    card = _card(tmp_path)
    stick = tmp_path / "USB"
    stick.mkdir()
    monkeypatch.setattr(merlin_device, "mount_roots", lambda: [card, stick])
    assert main(["--merlin-mounts"]) == 0
    assert f"{card}: a Merlin's playlist.bin at its root" in caplog.text
    assert f"{stick}: no playlist.bin at its root" in caplog.text
    assert "1 Merlin mounted" in caplog.text


def test_the_command_says_so_when_no_disk_is_a_card(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    stick = tmp_path / "USB"
    stick.mkdir()
    monkeypatch.setattr(merlin_device, "mount_roots", lambda: [stick])
    assert main(["--merlin-mounts"]) == 1
    assert "0 Merlin mounted" in caplog.text


def test_a_command_naming_two_cards_is_refused(tmp_path) -> None:
    with pytest.raises(SystemExit) as stop:
        main(
            [
                "pack.zip",
                "out",
                "--install-merlin",
                "/media/user/MERLIN",
                "--install-flam",
                "/media/user/FLAM",
            ]
        )
    assert stop.value.code == 2
