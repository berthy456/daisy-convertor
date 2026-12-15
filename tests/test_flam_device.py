"""Writing a story onto the Flam: its keys, its story folder and its story list."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

import flam_store_story
import lunii_tables_story
from daisy2telmi import aes, detector, flam_device, settings, story_names, story_origin, story_reader

UUID = bytes.fromhex("3f2a1b4c5d6e7f8091a2b3c4d5e6f708")
UUID_TEXT = "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f708"
OTHER = "11111111-2222-3333-4444-555555555555"
SERIAL = "0123456789abcd"
KEY = bytes(range(16))
IV = bytes(range(16, 32))


def _mdf(
    version: bytes = b"main: 2.4.2-1199",
    serial: bytes = SERIAL.encode("ascii"),
    key: bytes = KEY,
    iv: bytes = IV,
    header: bytes = b"\x01\x00",
) -> bytes:
    field = bytearray(126)
    field[0:2] = header
    field[2 : flam_device.MDF_SERIAL_OFFSET] = version.ljust(48, b"\x00")[:48]
    field[0x32:0x32 + 24] = serial.ljust(24, b"\x00")[:24]
    field[0x4E:0x4E + 16] = key
    field[0x5E:0x5E + 16] = iv
    return bytes(field)


def _device() -> flam_device.Device:
    return flam_device.Device("2.4.2", bytes.fromhex(SERIAL), KEY, IV)


def _pack(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return path


def _story_entries() -> list[tuple[str, bytes]]:
    return [
        ("info.plain", b"Le loup et le renard\nLe loup et le renard\n000000\nLe loup et le renard"),
        ("version", b"1"),
        ("main.lua", b"return require('script/story.lua')\n"),
        ("script/nodes.lua", b"-- written by daisy2telmi, do not edit by hand\nreturn {}\n"),
        ("img/a.lif", b"liff" + bytes(range(256)) * 2),
        ("sounds/a.mp3", b"\xff\xfb\x90\x00" + b"\x00" * 40),
        ("sounds/a.mp3map", b"mp3map" + b"\x00" * 20),
        ("uuid.bin", UUID),
    ]


def _card(tmp_path: Path) -> Path:
    root = tmp_path / "FLAM"
    (root / "str").mkdir(parents=True)
    (root / "etc" / "library").mkdir(parents=True)
    (root / "usr" / "0").mkdir(parents=True)
    (root / ".mdf").write_bytes(_mdf())
    (root / "usr" / "0" / "library.cache").write_bytes(b"the firmware's cache")
    return root


STORE_BT = bytes(range(32, 64))
STORE_TITLE = "L'Hôtel Fantastique"


def _store_folder(card: Path, uuid: str = UUID_TEXT, bt: bytes = STORE_BT) -> Path:
    """A story the device's own store sold: ciphered with the `bt` its folder carries."""
    keys = flam_device.Cipher(bt[:16], bt[16:])
    story = card / "str" / uuid
    (story / "script").mkdir(parents=True)
    (story / "img").mkdir()
    for name, plain in (
        ("info", f"{STORE_TITLE}\n{STORE_TITLE}\n123345\n{STORE_TITLE}".encode()),
        ("main.lsf", b"return require('script/story.lua')\n"),
        ("script/story.lsf", b"-- the store's own script\n"),
    ):
        (story / name).write_bytes(aes.cbc_encrypt(aes.pad(plain), keys.key, keys.iv))
    (story / "version").write_bytes(b"1")
    (story / "img" / "a.lif").write_bytes(b"liff" + bytes(range(256)) * 2)
    (story / "key").write_bytes(_device().key_file)
    (story / "bt").write_bytes(bt)
    return story


def _sold_folder(card: Path, uuid: str = UUID_TEXT, bt: bytes = STORE_BT) -> Path:
    """A story the store sold, with the scripts its own launcher runs, ciphered with its `bt`."""
    keys = flam_device.Cipher(bt[:16], bt[16:])
    story = card / "str" / uuid
    for name, data in flam_store_story.files().items():
        if name == "info.plain":
            name, data = "info", aes.cbc_encrypt(aes.pad(data), keys.key, keys.iv)
        elif name.endswith(".lua"):
            name, data = f"{name[:-4]}.lsf", aes.cbc_encrypt(aes.pad(data), keys.key, keys.iv)
        target = story / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (story / "key").write_bytes(_device().key_file)
    (story / "bt").write_bytes(bt)
    return story


def _lunii_folder(card: Path, uuid: str = UUID_TEXT) -> Path:
    """A story the Lunii tools put on the card: its tables ciphered whole with the card's keys
    written word by word back to front, and each picture and sound only over its first block."""
    folder = card / "str" / uuid
    lunii_tables_story.card_folder(folder, _device().lunii_cipher)
    (folder / "key").write_bytes(_device().key_file)
    return folder


# The cipher.


def test_the_cipher_answers_the_published_question() -> None:
    """FIPS-197 appendix C.1: this key and this block give this block."""
    keys = aes.expand_key(bytes.fromhex("000102030405060708090a0b0c0d0e0f"))
    assert keys[1] == bytes.fromhex("d6aa74fdd2af72fadaa678f1d6ab76fe")
    assert keys[-1] == bytes.fromhex("13111d7fe3944a17f307a78b4d2b30c5")
    block = aes.encrypt_block(bytes.fromhex("00112233445566778899aabbccddeeff"), keys)
    assert block == bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")


def test_the_cipher_chains_block_on_block() -> None:
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    plain = bytes.fromhex(
        "6bc1bee22e5e6f36983638798265c4d0"
        "afe4f7713d3b6874309071d98cad9ae9"
    )
    keys = aes.expand_key(key)
    first = aes.encrypt_block(
        bytes(a ^ b for a, b in zip(plain[:16], iv)), keys
    )
    second = aes.encrypt_block(
        bytes(a ^ b for a, b in zip(plain[16:], first)), keys
    )
    assert aes.cbc_encrypt(plain, key, iv) == first + second


def test_the_cipher_holds_the_flam_padding_rule() -> None:
    assert aes.pad(b"abc") == b"abc" + b"\x00" * 13
    assert aes.pad(b"\x00" * 16) == b"\x00" * 16
    assert aes.pad(b"") == b""
    key = bytes(16)
    assert aes.cbc_encrypt(b"", key, bytes(16)) == b""
    with pytest.raises(ValueError):
        aes.cbc_encrypt(b"abc", key, bytes(16))


def test_the_cipher_refuses_a_key_of_the_wrong_size() -> None:
    with pytest.raises(ValueError):
        aes.expand_key(bytes(15))


def test_the_cipher_runs_backwards() -> None:
    """openssl aes-128-cbc on this key, this IV and this plain gives this cipher."""
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    plain = bytes.fromhex(
        "6bc1bee22e5e6f36983638798265c4d0"
        "afe4f7713d3b6874309071d98cad9ae9"
    )
    cipher = bytes.fromhex(
        "a57fe4bb42a93c195faa4b020ee4064e"
        "157ff3f84374f535375622788a1267cb"
    )
    assert aes.cbc_encrypt(plain, key, iv) == cipher
    assert aes.cbc_decrypt(cipher, key, iv) == plain
    keys = aes.expand_key(key)
    assert aes.decrypt_block(cipher[:16], keys) == bytes(
        a ^ b for a, b in zip(plain[:16], iv)
    )


def test_the_cipher_unpads_what_it_padded() -> None:
    key, iv = bytes(range(16)), bytes(range(16, 32))
    for text in (b"", b"abc", b"\x00" * 16, b"return {}\n" * 40):
        back = aes.unpad(aes.cbc_decrypt(aes.cbc_encrypt(aes.pad(text), key, iv), key, iv))
        assert back == text.rstrip(b"\x00")
    with pytest.raises(ValueError):
        aes.cbc_encrypt(b"", bytes(16), bytes(15))


# The device's own file.


def test_the_mdf_gives_the_version_the_serial_and_the_keys(tmp_path: Path) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf())
    device = flam_device.read_mdf(path)
    assert device.firmware == "2.4.2"
    assert device.serial_text == SERIAL
    assert device._key == KEY
    assert device._iv == IV
    assert "2.4.2" in repr(device)
    assert KEY.hex() not in repr(device)


def test_a_bare_version_is_read_too(tmp_path: Path) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf(version=b"2.1.0-999"))
    assert flam_device.read_mdf(path).firmware == "2.1.0"


def test_a_version_ending_in_a_dot_is_not_a_version_part(tmp_path: Path) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf(version=b"main: 2.4.2."))
    assert flam_device.read_mdf(path).firmware == "2.4.2"


@pytest.mark.parametrize(
    "version",
    [b"main: 1.15.14-1199", b"main: 3.0.0-1", b"main: 2..1", b"main: 02.1", b"comm: 9.9"],
)
def test_a_flam_that_is_not_2_x_is_refused(tmp_path: Path, version: bytes) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf(version=version))
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.read_mdf(path)


@pytest.mark.parametrize(
    "serial",
    [b"1234567890abc", b"1234567890abcd1", b"1234567890abcg", b"1234567890abc\x00defghi"],
)
def test_a_serial_that_is_not_14_hex_characters_is_refused(tmp_path: Path, serial: bytes) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf(serial=serial))
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.read_mdf(path)


def test_a_short_mdf_and_a_foreign_header_are_refused(tmp_path: Path) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf()[:100])
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.read_mdf(path)
    path.write_bytes(_mdf(header=b"\x00\x01"))
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.read_mdf(path)


def test_the_key_file_is_the_serial_twice_with_a_gap(tmp_path: Path) -> None:
    path = tmp_path / ".mdf"
    path.write_bytes(_mdf(serial=b"ABCDEF01234567"))
    device = flam_device.read_mdf(path)
    key = device.key_file
    assert len(key) == 32
    assert key[:14] == b"abcdef01234567"
    assert key[14:24] == b"\x00" * 10
    assert key[24:] == b"abcdef01"


# The story folder.


def test_the_folder_name_is_the_uuid_with_its_dashes() -> None:
    assert flam_device.story_folder(UUID) == UUID_TEXT
    assert flam_device.is_uuid(UUID_TEXT)
    assert flam_device.is_uuid(UUID_TEXT.upper())
    assert not flam_device.is_uuid(UUID_TEXT.replace("-", ""))
    assert not flam_device.is_uuid(UUID_TEXT[:-1])
    assert not flam_device.is_uuid(UUID_TEXT.replace("3", "z"))
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.story_folder(UUID[:15])


@pytest.mark.parametrize(
    "name, target, encrypted",
    [
        ("main.lua", "main.lsf", True),
        ("script/nodes.lua", "script/nodes.lsf", True),
        ("script/x.lua.plain", "script/x.lsf", True),
        ("main.LUA.plain", "main.lsf", True),
        ("info.plain", "info", True),
        ("img/a.lif.plain", "img/a.lif", True),
        ("img/a.b.plain", "img/a.b", True),
        ("img/a b.plain", "img/a b", True),
        ("img/.hidden.plain", "img/.hidden", True),
        ("img/a..lua", "img/a..lsf", True),
        ("img/a.lif", "img/a.lif", False),
        ("sounds/a.mp3", "sounds/a.mp3", False),
        ("sounds/a.mp3map", "sounds/a.mp3map", False),
        ("version", "version", False),
    ],
)
def test_an_entry_takes_its_place_on_the_device(name: str, target: str, encrypted: bool) -> None:
    assert flam_device._plan(name) == (target, encrypted)


@pytest.mark.parametrize("name", ["uuid.bin", "_metadata.json", "_thumbnail.png", "bt", "BT"])
def test_the_pack_owns_those_names_and_the_device_never_sees_them(name: str) -> None:
    assert flam_device._plan(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "img/a..plain",
        "a .plain",
        "img/ .plain",
        ".plain",
        "../escape",
        "/absolute",
        "img/..",
        "img\\a",
        "img/a:b",
        "img/a?b",
        "CON",
        "com1.lua",
        "img/LPT9.txt",
        "key",
        "KEY.plain",
        "img/" + "a" * 256,
    ],
)
def test_a_name_the_device_cannot_hold_is_refused(name: str) -> None:
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device._plan(name)


def test_a_pack_is_written_whole_into_the_story_folder(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    folder = flam_device.install(pack, _device(), card)

    assert folder == card / "str" / UUID_TEXT
    made = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert made == {
        "info",
        "key",
        "main.lsf",
        "script/nodes.lsf",
        "version",
        "img/a.lif",
        "sounds/a.mp3",
        "sounds/a.mp3map",
    }
    device = _device()
    plain = dict(_story_entries())
    assert folder.joinpath("info").read_bytes() == device.encrypt(plain["info.plain"])
    assert folder.joinpath("main.lsf").read_bytes() == device.encrypt(plain["main.lua"])
    assert folder.joinpath("script/nodes.lsf").read_bytes() == device.encrypt(plain["script/nodes.lua"])
    assert folder.joinpath("img/a.lif").read_bytes() == plain["img/a.lif"]
    assert folder.joinpath("sounds/a.mp3map").read_bytes() == plain["sounds/a.mp3map"]
    assert folder.joinpath("version").read_bytes() == b"1"
    assert folder.joinpath("key").read_bytes() == device.key_file
    assert not list((card / "str").glob(".partiel-*"))


def test_the_story_joins_the_list_and_the_cache_is_dropped(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)

    assert (card / "etc" / "library" / "list").read_bytes() == f"{UUID_TEXT}\n".encode()
    assert not (card / "usr" / "0" / "library.cache").exists()
    assert not list((card / "etc" / "library").glob("list.*"))


def test_installing_twice_replaces_the_folder_and_leaves_the_list_alone(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)
    (card / "str" / UUID_TEXT / "img" / "left.over").write_bytes(b"from the first run")

    flam_device.install(pack, _device(), card)
    assert not (card / "str" / UUID_TEXT / "img" / "left.over").exists()
    assert not list((card / "str").glob(".remplace-*"))
    assert (card / "etc" / "library" / "list").read_text() == f"{UUID_TEXT}\n"


def test_installing_over_a_listed_story_drops_the_cache_again(tmp_path: Path) -> None:
    """The story menu reads the firmware's cache. A story the device already lists keeps
    its line in `list`, yet its title and its cover just changed, so the cache goes again."""
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)
    (card / "usr" / "0" / "library.cache").write_bytes(b"rebuilt by the firmware")

    flam_device.install(pack, _device(), card)
    assert (card / "etc" / "library" / "list").read_text() == f"{UUID_TEXT}\n"
    assert not (card / "usr" / "0" / "library.cache").exists()


@pytest.mark.parametrize(
    "missing", ["uuid.bin", "info.plain", "main.lua", "version"]
)
def test_a_pack_that_is_not_complete_is_refused(tmp_path: Path, missing: str) -> None:
    card = _card(tmp_path)
    entries = [pair for pair in _story_entries() if pair[0] != missing]
    pack = _pack(tmp_path / "story.plain.pk", entries)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.install(pack, _device(), card)
    assert not list((card / "str").iterdir())


def test_two_names_that_collide_are_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    entries = _story_entries() + [("script/NODES.LUA", b"return 2\n")]
    pack = _pack(tmp_path / "story.plain.pk", entries)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.install(pack, _device(), card)
    assert not list((card / "str").iterdir())


def test_a_folder_that_is_not_a_flam_is_refused(tmp_path: Path) -> None:
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.install(pack, _device(), tmp_path)
    (tmp_path / "str").mkdir()
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.install(pack, _device(), tmp_path)


# Reading a story back off the card.


@pytest.mark.parametrize(
    "name, entry, encrypted",
    [
        ("main.lsf", "main.lua", True),
        ("script/nodes.lsf", "script/nodes.lua", True),
        ("info", "info.plain", True),
        ("img/a.lif", "img/a.lif", False),
        ("sounds/a.mp3", "sounds/a.mp3", False),
        ("sounds/a.mp3map", "sounds/a.mp3map", False),
        ("version", "version", False),
    ],
)
def test_a_device_file_maps_back_to_its_pack_entry(
    name: str, entry: str, encrypted: bool
) -> None:
    assert flam_device._unplan(name) == (entry, encrypted)


def test_the_key_file_belongs_to_the_card_not_to_the_pack() -> None:
    assert flam_device._unplan("key") is None
    assert flam_device._unplan("KEY") is None


@pytest.mark.parametrize(
    ("name", "entry"),
    [
        ("ni", ("ni", "plain")),
        ("info", ("info.plain", "plain")),
        ("li", ("li.plain", "table")),
        ("ri", ("ri.plain", "table")),
        ("si", ("si.plain", "table")),
        ("rf/000/1D20156D", ("rf/000/1D20156D.bmp", "head")),
        ("sf/000/1D20156D", ("sf/000/1D20156D.mp3", "head")),
        ("img/thumbnail.lif", ("img/thumbnail.lif", "plain")),
        ("key", None),
        ("bt", None),
    ],
)
def test_a_lunii_file_maps_back_to_its_pack_entry(name: str, entry: tuple[str, str] | None) -> None:
    assert flam_device._unplan_lunii(name) == entry


def test_a_story_read_off_the_card_is_the_pack_it_came_from(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)

    out = flam_device.unpack(card, UUID_TEXT, tmp_path / "back")
    read = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert read == dict(_story_entries())


def test_the_story_folder_gives_the_uuid_the_pack_held(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)

    out = flam_device.unpack(card, UUID_TEXT.upper(), tmp_path / "back")
    assert (out / "uuid.bin").read_bytes() == UUID


def test_a_card_lists_the_stories_it_holds(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)
    other = "00112233-4455-6677-8899-aabbccddeeff"
    (card / "str" / other).mkdir()
    (card / "str" / ".remplace-old").mkdir()

    assert flam_device.story_folders(card) == [other, UUID_TEXT]
    assert flam_device.story_folders(tmp_path) == []


def test_a_store_story_is_named_by_the_keys_in_its_own_folder(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    _store_folder(card)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")

    assert [story.title for story in flam_device.stories(card)] == [STORE_TITLE]


def test_a_card_names_the_stories_its_own_keys_cannot_read(tmp_path: Path, monkeypatch) -> None:
    """A story bought on another machine's account keeps no title these keys can open: the
    lists name it. Its own `bt` did not come with it."""
    card = _card(tmp_path)
    flam_device.install(_pack(tmp_path / "story.plain.pk", _story_entries()), _device(), card)
    foreign = "00112233-4455-6677-8899-aabbccddeeff"
    (card / "str" / foreign).mkdir()
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")
    story_names._write({foreign: {"title": "A store story", "locales": {"fr_FR": "Une histoire"}}})

    named = {story.uuid: story.title for story in flam_device.stories(card, "fr")}
    assert named[foreign] == "Une histoire"
    assert named[UUID_TEXT] == "Le loup et le renard"


def test_each_story_is_marked_by_the_tool_that_wrote_it(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    flam_device.install(_pack(tmp_path / "story.plain.pk", _story_entries()), _device(), card)
    sold = "00112233-4455-6677-8899-aabbccddeeff"
    _store_folder(card, sold)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")

    assert {story.uuid: story.origin for story in flam_device.stories(card)} == {
        UUID_TEXT: story_origin.CONVERTER,
        sold: story_origin.FLAM,
    }


def test_a_story_in_the_lunii_layout_is_named_by_the_list_that_knows_it(tmp_path: Path, monkeypatch) -> None:
    """The Lunii-layout folders a Flam card holds are the stories the Lunii app wrote onto it."""
    card = _card(tmp_path)
    sold = "00112233-4455-6677-8899-aabbccddeeff"
    kept = "11223344-5566-7788-99aa-bbccddeeff00"
    for uuid in (sold, kept):
        folder = card / "str" / uuid / "rf" / "000"
        folder.mkdir(parents=True)
        for name in ("li", "ni", "nm", "ri", "si"):
            (card / "str" / uuid / name).write_bytes(b"1")
        (folder / "00000000").write_bytes(b"1")
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")
    story_names._write(
        {
            sold: {"title": "A sold story", "source": "official"},
            kept: {"title": "A shared story", "source": "community"},
        }
    )

    assert {story.uuid: story.origin for story in flam_device.stories(card)} == {
        sold: story_origin.LUNII,
        kept: story_origin.UNOFFICIAL,
    }


def test_a_story_folder_no_tool_is_known_for_is_marked_as_nothing(tmp_path: Path) -> None:
    card = _card(tmp_path)
    (card / "str" / "00112233-4455-6677-8899-aabbccddeeff").mkdir()

    assert [story.origin for story in flam_device.stories(card)] == [story_origin.UNKNOWN]


def test_a_story_folder_is_known_by_its_launcher_and_its_key(tmp_path: Path) -> None:
    story = tmp_path / UUID_TEXT
    story.mkdir()
    for name in ("info", "key", "version", "main.lsf"):
        (story / name).write_bytes(b"1")
    assert flam_device.is_story_folder(story)
    (story / "key").unlink()
    assert not flam_device.is_story_folder(story)
    assert not flam_device.is_story_folder(tmp_path)


def test_the_card_sits_two_levels_above_its_story(tmp_path: Path) -> None:
    card = _card(tmp_path)
    story = card / "str" / UUID_TEXT
    story.mkdir()

    assert flam_device.card_of(story) == card
    assert flam_device.card_of(card / "str") is None
    assert flam_device.card_of(tmp_path) is None


def test_a_story_that_holds_no_launcher_is_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    story = _store_folder(card)
    (story / "main.lsf").unlink()

    with pytest.raises(flam_device.FlamDeviceError, match="no main.lsf"):
        flam_device.unpack(card, UUID_TEXT, tmp_path / "back")


def test_a_lunii_story_folder_is_known_by_its_tables_and_no_launcher(tmp_path: Path) -> None:
    card = _card(tmp_path)
    assert flam_device.is_lunii_layout(_lunii_folder(card))
    assert not flam_device.is_lunii_layout(_store_folder(card, OTHER))
    assert not flam_device.is_lunii_layout(card / "str")


def test_a_lunii_story_read_off_the_card_comes_back_as_the_pack_it_came_from(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _lunii_folder(card)

    out = flam_device.unpack(card, UUID_TEXT, tmp_path / "back")
    read = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    tables = lunii_tables_story.tables()

    assert read["ni"] == tables["ni"], "`ni` stays plain on the card"
    # The other three are ciphered whole, so the zero words the card padded them to a whole
    # block with come back as part of the table.
    for name in ("li", "ri", "si"):
        assert read[f"{name}.plain"] == aes.pad(tables[f"{name}.plain"])
    assert read["info.plain"] == lunii_tables_story.INFO
    assert read["rf/000/AAAAAAAA.bmp"] == lunii_tables_story.PICTURE, "only the first block is ciphered"
    assert read["sf/000/11111111.mp3"] == lunii_tables_story.SOUND
    assert read["uuid.bin"] == UUID
    assert not {"key", "bt"} & set(read), "neither key belongs in a pack going to another card"


def test_a_lunii_story_is_named_from_the_info_the_card_leaves_plain(tmp_path: Path, monkeypatch) -> None:
    """The card's own keys turn a Lunii story's `info` into noise: the Lunii tools wrote it plain."""
    card = _card(tmp_path)
    _lunii_folder(card)
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path / "cache")

    assert [story.title for story in flam_device.stories(card)] == [lunii_tables_story.TITLE]


def test_a_lunii_story_on_the_card_reads_as_a_story(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _lunii_folder(card)

    with detector.open_pack(card) as pack:
        assert pack.layout == "lunii"
        book = story_reader.read_story(pack)

    assert book.title == lunii_tables_story.TITLE
    assert [chapter.title for chapter in book.chapters] == ["Part 1", "Part 2", "Part 3"]
    assert [chapter.image.name for chapter in book.chapters] == [
        "CCCCCCCC.bmp",
        "DDDDDDDD.bmp",
        "CCCCCCCC.bmp",
    ]


def test_a_folder_the_tool_wrote_is_read_with_the_card_keys(tmp_path: Path) -> None:
    card = _card(tmp_path)
    flam_device.install(_pack(tmp_path / "story.plain.pk", _story_entries()), _device(), card)

    assert flam_device.story_cipher(card / "str" / UUID_TEXT, _device()) == _device().cipher


def test_a_folder_the_store_sold_is_read_with_the_bt_it_carries(tmp_path: Path) -> None:
    card = _card(tmp_path)
    story = _store_folder(card)
    keys = flam_device.story_cipher(story, _device())

    assert keys == flam_device.Cipher(STORE_BT[:16], STORE_BT[16:])
    assert keys != _device().cipher, "the card's own keys open nothing a store story holds"


def test_a_story_behind_a_sibling_bt_is_read_with_that_key(tmp_path: Path) -> None:
    """Several store stories share one key while only one of their folders carries its `bt`."""
    card = _card(tmp_path)
    _store_folder(card)
    sold = _sold_folder(card, uuid=OTHER, bt=STORE_BT)
    (sold / "bt").unlink()

    keys = flam_device.card_keys(card / "str", _device())

    assert flam_device.story_cipher(sold, _device(), keys) == flam_device.Cipher(STORE_BT[:16], STORE_BT[16:])


def test_the_card_keys_hold_the_card_keys_and_each_bt_once(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _store_folder(card)
    _sold_folder(card, uuid=OTHER, bt=STORE_BT)

    assert flam_device.card_keys(card / "str", _device()) == [
        _device().cipher,
        flam_device.Cipher(STORE_BT[:16], STORE_BT[16:]),
    ]


def test_a_folder_with_a_bt_that_is_not_two_blocks_is_left_out(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _store_folder(card)
    broken = card / "str" / OTHER
    broken.mkdir()
    (broken / "bt").write_bytes(STORE_BT[:16])

    keys = flam_device.card_keys(card / "str", _device())

    assert keys == [_device().cipher, flam_device.Cipher(STORE_BT[:16], STORE_BT[16:])]


def test_a_story_no_key_on_the_card_opens_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    """A story bought on another machine's account: its `bt` did not come with it."""
    card = _card(tmp_path)
    story = _sold_folder(card, uuid=OTHER, bt=bytes(range(96, 128)))
    (story / "bt").unlink()

    with pytest.raises(flam_device.FlamDeviceError, match="a key this card does not keep"):
        flam_device.unpack(card, OTHER, tmp_path / "back")

    assert not (tmp_path / "back").exists()


def test_a_store_story_behind_a_siblings_bt_is_rewritten(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _store_folder(card)
    sold = _sold_folder(card, uuid=OTHER, bt=STORE_BT)
    (sold / "bt").unlink()

    pack = flam_device.backup(card, OTHER, tmp_path / "packs")
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()

    assert "script/nodes.lua" in names and "main.lua" in names


def test_a_story_the_card_sold_is_read_back_as_a_pack(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _store_folder(card)

    out = flam_device.unpack(card, UUID_TEXT, tmp_path / "back")
    read = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert read["main.lua"] == b"return require('script/story.lua')\n"
    assert read["script/story.lua"] == b"-- the store's own script\n"
    assert read["info.plain"] == f"{STORE_TITLE}\n{STORE_TITLE}\n123345\n{STORE_TITLE}".encode()
    assert read["img/a.lif"] == b"liff" + bytes(range(256)) * 2, "the pictures are not ciphered"
    assert read["uuid.bin"] == UUID
    assert "key" not in read and "bt" not in read, "neither key belongs in a pack going to another card"


def test_a_bt_that_is_not_two_blocks_is_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    story = _store_folder(card)
    (story / "bt").write_bytes(STORE_BT[:16])

    with pytest.raises(flam_device.FlamDeviceError, match="not 32"):
        flam_device.unpack(card, UUID_TEXT, tmp_path / "back")


def test_a_story_the_tool_wrote_is_saved_as_the_card_holds_it(tmp_path: Path) -> None:
    card = _card(tmp_path)
    flam_device.install(_pack(tmp_path / "story.plain.pk", _story_entries()), _device(), card)

    pack = flam_device.backup(card, UUID_TEXT, tmp_path / "packs")
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()

    assert pack.name == "Le_loup_et_le_renard.flam.3F2A1B4C.plain.pk"
    assert {"info.plain", "version", "main.lua", "script/nodes.lua", "img/a.lif"} <= set(names)
    assert not {"key", "bt"} & set(names), "neither key belongs in a pack going to another card"


def test_a_lunii_story_is_saved_back_as_the_pack_the_lunii_tools_wrote(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _lunii_folder(card)

    pack = flam_device.backup(card, UUID_TEXT, tmp_path / "packs")
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()
        stored = {archive.getinfo(name).compress_type for name in names}

    assert pack.name == "Le loup et le renard.lunii.D5E6F708.plain.pk"
    assert {"ni", "li.plain", "ri.plain", "si.plain", "rf/000/AAAAAAAA.bmp"} <= set(names)
    assert not {"key", "bt"} & set(names), "neither key belongs in a pack going to another card"
    assert stored == {zipfile.ZIP_STORED}, "the Lunii tools store a pack whole"

    with detector.open_pack(pack) as opened:
        assert opened.layout == "lunii"
        book = story_reader.read_story(opened)

    assert book.title == lunii_tables_story.TITLE
    assert len(book.chapters) == 3


def test_a_dump_hands_back_the_scripts_the_store_wrote(tmp_path: Path) -> None:
    """`backup` rewrites a store story into a pack of ours; `dump` is the one that keeps its own."""
    card = _card(tmp_path)
    _sold_folder(card)

    out = flam_device.dump(card, UUID_TEXT, tmp_path / "dumps")
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()

    assert out.name == "Le_loup_et_le_renard.flam.3F2A1B4C.store.zip"
    assert "main.lua" in names and "info.plain" in names and "uuid.bin" in names
    assert "script/nodes.lua" not in names, "the graph is what this tool writes, not what the store wrote"
    assert not any(name.endswith(".lsf") for name in names), "the scripts travel plain"
    assert not {"key", "bt"} & set(names), "neither key leaves the card"


def test_a_dumped_store_story_reads_back_as_a_story(tmp_path: Path) -> None:
    """The dump is a pack this tool can open again on a machine that never saw the card."""
    card = _card(tmp_path)
    _sold_folder(card)

    with detector.open_pack(flam_device.dump(card, UUID_TEXT, tmp_path / "dumps")) as pack:
        assert pack.layout == "flam-store"
        book = story_reader.read_story(pack)

    assert book.title == flam_store_story.TITLE
    assert [chapter.title for chapter in book.chapters] == list(flam_store_story.CHAPTERS)


def test_a_store_story_saved_off_one_card_goes_onto_another(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _sold_folder(card)
    pack = flam_device.backup(card, UUID_TEXT, tmp_path / "packs")
    with zipfile.ZipFile(pack) as archive:
        main = archive.read("main.lua")

    other = tmp_path / "OTHER"
    (other / "str").mkdir(parents=True)
    (other / ".mdf").write_bytes(_mdf(key=bytes(range(64, 80)), iv=bytes(range(80, 96))))
    device = flam_device.read_mdf(other / ".mdf")
    folder = flam_device.install(pack, device, other)
    keys = flam_device.story_cipher(folder, device)

    assert pack.name == "Le_loup_et_le_renard.flam.3F2A1B4C.plain.pk"
    assert keys == device.cipher, "the story is re-opened with the keys of the card it lands on"
    assert keys.decrypt((folder / "main.lsf").read_bytes()) == main
    assert (folder / "key").read_bytes() == device.key_file
    assert not (folder / "bt").is_file()


def test_a_story_the_store_sold_is_rewritten_as_a_pack_of_our_own(tmp_path: Path) -> None:
    """The store's own scripts are read back into the graph this tool's launcher walks."""
    card = _card(tmp_path)
    _sold_folder(card)

    pack = flam_device.backup(card, UUID_TEXT, tmp_path / "packs")
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()

    assert "script/nodes.lua" in names and "main.lua" in names
    assert not any(name.endswith(".lsf") for name in names), "the store's own scripts do not travel"
    chapters = range(len(flam_store_story.CHAPTERS))
    assert all(f"sounds/s{n}.mp3" in names for n in chapters), "each chapter plays its own sound"
    assert all(f"img/s{n}.lif" in names for n in chapters), (
        "each part carries the picture it plays over, the story's own scene behind those that named none"
    )
    assert [name for name in names if name.startswith("img/m")] == ["img/m0.lif", "img/m2.lif", "img/m3.lif"], (
        "a card is drawn for each chapter the store announced, and none for the screens it ran through"
    )
    assert sorted(name for name in names if name.startswith("sounds/c") and name.endswith(".mp3")) == [
        "sounds/c0.mp3",
        "sounds/c2.mp3",
        "sounds/c3.mp3",
    ], "the card speaks the chapter the store announced"
    assert "sounds/title.mp3" in names and "img/title.lif" in names


def test_the_rewritten_story_reads_back_as_a_story_of_its_own(tmp_path: Path) -> None:
    card = _card(tmp_path)
    _sold_folder(card)

    with detector.open_pack(flam_device.backup(card, UUID_TEXT, tmp_path / "packs")) as story:
        book = story_reader.read_story(story)

    assert book.title == flam_store_story.TITLE
    assert [chapter.title for chapter in book.chapters] == list(flam_store_story.CHAPTERS)
    parts = range(len(book.chapters))
    assert [chapter.segments[0].src.name for chapter in book.chapters] == [f"s{n}.mp3" for n in parts], (
        "each part still plays its own sound"
    )
    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == [
        "c0.mp3",
        None,
        "c2.mp3",
        "c3.mp3",
        None,
        None,
        None,
    ], "the chapters the store announced keep their card, the screens it ran through inside them do not"
    assert [chapter.listed for chapter in book.chapters] == [True, False, True, True, False, False, False]
    assert book.chapters[1].next == (2, 3), "the wheel the store drew is still a choice"
    assert book.chapters[4].items[0].type == 2, "the item the store handed over is still granted"
    assert book.inventory[0].name == flam_store_story.ITEM_TITLE


def test_a_store_story_carries_the_numbers_its_own_book_gives_its_chapters(tmp_path: Path) -> None:
    """The store's chapter view walks the numbers 1..n and takes the chapter carrying each,
    so a rebuilt pack has to list its chapters by those numbers and not by the order its own
    walk reaches them in. The screens a chapter runs through carry none."""
    card = _card(tmp_path)
    _sold_folder(card)

    with detector.open_pack(flam_device.dump(card, UUID_TEXT, tmp_path / "dumps")) as pack:
        book = story_reader.read_story(pack)

    assert [chapter.listed_at for chapter in book.chapters] == [1, None, 2, 3, None, None, None]


def test_a_uuid_that_is_not_a_folder_name_is_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.unpack(card, "not-a-uuid", tmp_path / "back")


# The story list.


def test_the_list_is_read_the_way_the_device_writes_it(tmp_path: Path) -> None:
    path = tmp_path / "etc" / "library" / "list"
    path.parent.mkdir(parents=True)
    other = "00112233-4455-6677-8899-aabbccddeeff"
    path.write_bytes(f"{other}\n{UUID_TEXT}\n".encode())
    assert flam_device.read_index(tmp_path) == [other, UUID_TEXT]


def test_an_absent_list_is_an_empty_story_menu(tmp_path: Path) -> None:
    assert flam_device.read_index(tmp_path) == []


def test_a_list_is_read_through_its_bom_its_crlf_and_its_spaces(tmp_path: Path) -> None:
    path = tmp_path / "etc" / "library" / "list"
    path.parent.mkdir(parents=True)
    other = "00112233-4455-6677-8899-AABBCCDDEEFF"
    path.write_bytes(f"﻿\r\n {UUID_TEXT} \r\n{other}\n{UUID_TEXT}\nnot a uuid\n\n".encode())
    assert flam_device.read_index(tmp_path) == [UUID_TEXT, other.lower()]


@pytest.mark.parametrize("body", [b"\x00", b"hello\x00world", b"just words\n"])
def test_a_list_the_device_cannot_read_is_left_where_it_is(tmp_path: Path, body: bytes) -> None:
    path = tmp_path / "etc" / "library" / "list"
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.read_index(tmp_path)


def test_a_story_is_added_at_the_end_of_the_list(tmp_path: Path) -> None:
    card = _card(tmp_path)
    other = "00112233-4455-6677-8899-aabbccddeeff"
    (card / "etc" / "library" / "list").write_bytes(f"{other}\n".encode())

    assert flam_device.add_story(card, UUID_TEXT.upper()) is True
    assert (card / "etc" / "library" / "list").read_text() == f"{other}\n{UUID_TEXT}\n"
    assert flam_device.add_story(card, UUID_TEXT) is False
    assert (card / "etc" / "library" / "list").read_text() == f"{other}\n{UUID_TEXT}\n"


def test_the_list_is_written_through_a_replacement_and_a_backup(tmp_path: Path) -> None:
    card = _card(tmp_path)
    flam_device.add_story(card, UUID_TEXT)
    assert (card / "etc" / "library" / "list").read_text() == f"{UUID_TEXT}\n"
    assert not (card / "etc" / "library" / "list.new").exists()
    assert not (card / "etc" / "library" / "list.bak").exists()
    assert not (card / "usr" / "0" / "library.cache").exists()


def test_a_write_left_by_an_interrupted_write_stops_the_next_one(tmp_path: Path) -> None:
    card = _card(tmp_path)
    (card / "etc" / "library" / "list.new").write_bytes(b"")
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.add_story(card, UUID_TEXT)
    (card / "etc" / "library" / "list.new").unlink()
    (card / "etc" / "library" / "list.bak").write_bytes(b"")
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.add_story(card, UUID_TEXT)


def test_a_uuid_the_device_cannot_read_is_refused(tmp_path: Path) -> None:
    card = _card(tmp_path)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.add_story(card, "3f2a1b4c5d6e7f8091a2b3c4d5e6f708")


# Where the machine put the device.


def test_a_folder_holding_the_keys_is_a_flam(tmp_path: Path, monkeypatch) -> None:
    card = _card(tmp_path)
    other = tmp_path / "OTHER"
    other.mkdir()
    monkeypatch.setattr(flam_device, "mount_roots", lambda: [card, other, tmp_path / "gone"])
    assert flam_device.find_mounts() == [card]
    assert flam_device.mount_report() == [(card, True), (other, False)]


def test_a_folder_this_user_cannot_read_is_not_a_flam(tmp_path: Path, monkeypatch) -> None:
    """Debian mounts the EFI partition at `/boot/efi`, readable by its owner alone, and
    answers a request for a `.mdf` inside it with a refusal. That refusal ended the walk
    over the mount table before it reached the Flam that was mounted."""
    card = _card(tmp_path)
    efi = tmp_path / "efi"
    efi.mkdir()
    real = Path.is_file

    def refused(self: Path) -> bool:
        if self.parent == efi:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "is_file", refused)
    monkeypatch.setattr(flam_device, "mount_roots", lambda: [efi, card])
    assert flam_device.find_mounts() == [card]
    assert flam_device.mount_report() == [(efi, False), (card, True)]


def test_a_folder_named_by_hand_is_taken_only_when_it_holds_the_keys(tmp_path: Path) -> None:
    card = _card(tmp_path)
    (tmp_path / "OTHER").mkdir()
    assert flam_device.named_mount(str(card)) == card
    assert flam_device.named_mount(card) == card
    assert flam_device.named_mount(str(tmp_path / "OTHER")) is None
    assert flam_device.named_mount(str(tmp_path / "gone")) is None
    assert flam_device.named_mount(None) is None
    assert flam_device.named_mount("") is None


def test_deleting_a_story_takes_its_folder_and_its_line(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)
    (card / "etc" / "library" / "list").write_bytes(f"{OTHER}\n{UUID_TEXT}\n".encode())
    (card / "usr" / "0" / "library.cache").write_bytes(b"rebuilt by the firmware")

    flam_device.delete(card, UUID_TEXT)

    assert not (card / "str" / UUID_TEXT).exists()
    assert (card / "etc" / "library" / "list").read_text() == f"{OTHER}\n"
    assert not (card / "usr" / "0" / "library.cache").exists()
    assert not list((card / "etc" / "library").glob("list.*"))


def test_deleting_one_story_leaves_the_other_folder_and_line(tmp_path: Path) -> None:
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)
    other = card / "str" / OTHER
    (other / "img").mkdir(parents=True)
    (other / "info").write_bytes(b"Une autre histoire")
    (card / "etc" / "library" / "list").write_bytes(f"{OTHER}\n{UUID_TEXT}\n".encode())

    flam_device.delete(card, UUID_TEXT)

    assert (other / "info").read_bytes() == b"Une autre histoire"
    assert (card / "etc" / "library" / "list").read_text() == f"{OTHER}\n"


def test_a_story_written_in_upper_case_is_deleted_by_the_same_name(tmp_path: Path) -> None:
    """The card writes its folders in the case it was given, and its list in lowercase."""
    card = _card(tmp_path)
    pack = _pack(tmp_path / "story.plain.pk", _story_entries())
    flam_device.install(pack, _device(), card)

    flam_device.delete(card, UUID_TEXT.upper())

    assert not (card / "str" / UUID_TEXT).exists()
    assert (card / "etc" / "library" / "list").read_bytes() == b""


def test_a_story_the_card_does_not_hold_leaves_the_list_alone(tmp_path: Path) -> None:
    """The menu is only rewritten once the folder it names is known to be there: a card
    that cannot answer for the folder keeps the menu it had."""
    card = _card(tmp_path)
    (card / "etc" / "library" / "list").write_bytes(f"{OTHER}\n".encode())

    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.delete(card, UUID_TEXT)

    assert (card / "etc" / "library" / "list").read_text() == f"{OTHER}\n"


@pytest.mark.parametrize("uuid", ["not-a-uuid", "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f70", ""])
def test_a_name_the_device_cannot_read_is_refused(tmp_path: Path, uuid: str) -> None:
    card = _card(tmp_path)
    with pytest.raises(flam_device.FlamDeviceError):
        flam_device.delete(card, uuid)
