"""The Windows icon checker reads a PE resource tree, so it is tested on one built here.

The exe it checks only exists on Windows, which is where the build runs; the reader
it uses is plain bytes, so a synthetic exe proves it here. A reader that answered
"no icon" for every exe would pass a real build silently.
"""

import importlib.util
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ICON = ROOT / "src" / "daisy2telmi" / "assets" / "icon.ico"

_spec = importlib.util.spec_from_file_location("check_exe_icon", ROOT / "tools" / "check_exe_icon.py")
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)

# The synthetic exe: one .rsrc section at rva 4096, held at file offset 512. Its
# tables are laid out by hand, each child naming the offset of the next one.
_RSRC_RVA = 4096
_RSRC_AT = 512
_OPTIONAL = 224  # PE32: 96 bytes of fields, then 16 8-byte data directories
_RSRC = {
    0: [(3, 0x80000020), (14, 0x80000040)],  # RT_ICON and RT_GROUP_ICON
    32: [(100, 0x80000060), (101, 0x80000080)],  # the two icon ids
    64: [(1254, 0x800000A0)],  # the icon group's id
    96: [(1033, 0xE0)],  # each id's language leaf
    128: [(1033, 0xF0)],
    160: [(1033, 0x100)],
}
_LEAVES = (0xE0, 0xF0, 0x100)  # where each leaf's data entry sits
_PAYLOAD = 272  # where the pictures themselves start
_ICONS = {100: b"first icon picture", 101: b"second icon picture, longer"}
_GROUP = struct.pack(
    "<BxHH", 0, 1, len(_ICONS)
) + b"".join(
    struct.pack("<BBBBHHIH", 16, 16, 0, 0, 1, 32, len(blob), res_id) for res_id, blob in sorted(_ICONS.items())
)


def _directory(entries: list[tuple[int, int]]) -> bytes:
    header = struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(entries))
    return header + b"".join(struct.pack("<II", name, child) for name, child in entries)


def _pe(with_icon: bool = True) -> bytes:
    """A PE32 file whose only section is a resource table holding the icon."""
    # The pictures come first, then the group that names them, each one pointed at
    # by the data entry its leaf holds.
    blobs = [_ICONS[100], _ICONS[101]] + ([_GROUP] if with_icon else [])
    leaves = _LEAVES[: len(blobs)]
    tables = dict(_RSRC)
    if not with_icon:
        tables[0] = [(3, 0x80000020)]
        tables.pop(64)
        tables.pop(160)
    rsrc = bytearray(512)
    for at, entries in tables.items():
        block = _directory(entries)
        rsrc[at : at + len(block)] = block
    at = _PAYLOAD
    for leaf, blob in zip(leaves, blobs):
        entry = struct.pack("<IIII", _RSRC_RVA + at, len(blob), 1252, 0)
        rsrc[leaf : leaf + len(entry)] = entry
        rsrc[at : at + len(blob)] = blob
        at += len(blob)

    head = bytearray(64)
    head[0x3C:0x40] = struct.pack("<I", 64)
    head += b"PE\0\0"
    head += struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, _OPTIONAL, 0x1020)
    optional = bytearray(_OPTIONAL)
    optional[0:2] = struct.pack("<H", 0x10B)
    optional[96 + 8 * 2 : 96 + 8 * 3] = struct.pack("<II", _RSRC_RVA, len(rsrc))
    head += optional
    head += struct.pack("<8sIIIIIIHHI", b".rsrc\0\0\0", len(rsrc), _RSRC_RVA, len(rsrc), _RSRC_AT, 0, 0, 0, 0, 0x420)
    head += b"\0" * (_RSRC_AT - len(head))
    return bytes(head) + bytes(rsrc)


def _write(tmp_path: Path, data: bytes) -> Path:
    exe = tmp_path / "app.exe"
    exe.write_bytes(data)
    return exe


def test_the_checker_reads_the_app_icon_as_a_list_of_pictures() -> None:
    images = checker.ico_images(ICON)
    assert len(images) > 1, "the app's icon carries several sizes"
    assert all(image for image in images)


def test_the_exe_icon_group_is_read_in_the_order_it_lists_its_images(tmp_path: Path) -> None:
    assert checker.exe_images(_write(tmp_path, _pe())) == [b"first icon picture", b"second icon picture, longer"]


def test_an_exe_with_no_icon_group_is_reported(tmp_path: Path) -> None:
    with pytest.raises(checker.IconError, match="no icon group"):
        checker.exe_images(_write(tmp_path, _pe(with_icon=False)))


def test_an_exe_that_is_not_a_pe_is_reported(tmp_path: Path) -> None:
    with pytest.raises(checker.IconError, match="not a PE file"):
        checker.exe_images(_write(tmp_path, b"MZ\0\0" + b"text, not an exe" * 40))


def test_an_exe_holding_a_different_picture_is_reported(tmp_path: Path) -> None:
    wanted = [b"first icon picture", b"a different second picture"]
    problems = checker.check(_write(tmp_path, _pe()), wanted)
    assert len(problems) == 1
    assert "icon image 2" in problems[0]


def test_an_exe_holding_the_wrong_number_of_pictures_is_reported(tmp_path: Path) -> None:
    problems = checker.check(_write(tmp_path, _pe()), [b"first icon picture"])
    assert problems == [f"{tmp_path / 'app.exe'}: its icon group holds 2 image(s), the app's .ico holds 1"]


def _ico(blobs: list[bytes]) -> bytes:
    head = struct.pack("<HHH", 0, 1, len(blobs))
    entries, body, offset = b"", b"", 6 + 16 * len(blobs)
    for blob in blobs:
        entries += struct.pack("<BBBBHHII", 16, 16, 0, 0, 1, 32, len(blob), offset)
        body += blob
        offset += len(blob)
    return head + entries + body


def test_an_exe_holding_the_reference_pictures_passes(tmp_path: Path) -> None:
    ico = tmp_path / "icon.ico"
    ico.write_bytes(_ico([_ICONS[100], _ICONS[101]]))
    assert checker.check(_write(tmp_path, _pe()), checker.ico_images(ico)) == []
