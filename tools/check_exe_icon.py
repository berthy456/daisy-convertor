"""Fail when a Windows exe carries no icon, or a different one than the app's.

Inno Setup writes the setup exe's icon from SetupIconFile and PyInstaller the app
exe's from --icon. Neither one fails the build when the icon is missing or wrong:
the exe still runs, and Windows shows its own generic picture instead.

    python tools/check_exe_icon.py dist/daisy-convertor/daisy-convertor.exe dist/*-setup.exe
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

RT_ICON = 3
RT_GROUP_ICON = 14
# The data directories sit after the optional header, whose size is stated; the
# third of them is the resource table. PE32 and PE32+ differ in what comes before
# it, so the offset is read from the magic rather than assumed.
_DATA_DIRS = {0x10B: 96, 0x20B: 112}
_RESOURCES = 2


class IconError(Exception):
    pass


def _pe(data: bytes) -> tuple[int, list[tuple[int, int, int]]]:
    """The optional header's magic, and each section as (size, address, file offset)."""
    pe = struct.unpack_from("<I", data, 0x3C)[0] if len(data) > 0x3C else 0
    if pe + 24 > len(data) or data[pe : pe + 4] != b"PE\0\0":
        raise IconError("not a PE file")
    magic = struct.unpack_from("<H", data, pe + 24)[0]
    if magic not in _DATA_DIRS:
        raise IconError(f"unknown optional header magic {magic:#x}")
    count = struct.unpack_from("<H", data, pe + 6)[0]
    options = struct.unpack_from("<H", data, pe + 20)[0]
    sections = []
    for i in range(count):
        at = pe + 24 + options + 40 * i
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from("<IIII", data, at + 8)
        sections.append((max(virtual_size, raw_size), virtual_address, raw_pointer))
    return magic, sections


def _file_offset(sections: list[tuple[int, int, int]], rva: int) -> int:
    for size, address, raw in sections:
        if address <= rva < address + size:
            return raw + (rva - address)
    raise IconError(f"rva {rva} is in no section")


def _resources(data: bytes) -> list[tuple[tuple[int, ...], bytes]]:
    """Every resource in the exe, as (its type/id/language path, its bytes)."""
    magic, sections = _pe(data)
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    virtual, _ = struct.unpack_from("<II", data, pe + 24 + _DATA_DIRS[magic] + 8 * _RESOURCES)
    if not virtual:
        raise IconError("the exe has no resource table")
    root = _file_offset(sections, virtual)

    def walk(at: int, path: tuple[int, ...]) -> list[tuple[tuple[int, ...], bytes]]:
        named, ids = struct.unpack_from("<HH", data, at + 12)
        found = []
        for i in range(named + ids):
            name, child = struct.unpack_from("<II", data, at + 16 + 8 * i)
            # Every child is an offset from the start of the resource section,
            # whether it names another directory or a data entry; the high bit
            # says which of the two it is.
            child_at = root + (child & 0x7FFFFFFF)
            steps = path + (name & 0x7FFFFFFF,)
            if child & 0x80000000:
                found.extend(walk(child_at, steps))
                continue
            rva, size = struct.unpack_from("<II", data, child_at)
            start = _file_offset(sections, rva)
            found.append((steps, data[start : start + size]))
        return found

    return walk(root, ())


def exe_images(path: Path) -> list[bytes]:
    """The pictures in the exe's own icon group, in the order the group lists them."""
    data = path.read_bytes()
    icons: dict[int, bytes] = {}
    groups: list[bytes] = []
    for steps, blob in _resources(data):
        if steps[0] == RT_ICON:
            icons[steps[1]] = blob
        elif steps[0] == RT_GROUP_ICON:
            groups.append(blob)
    if not groups:
        raise IconError("the exe carries no icon group")
    # GRPICONDIR: a byte, its padding, two words, then 14-byte entries - two
    # shorter than the .ico version, which holds a file offset where this holds a
    # resource id.
    group = groups[0]
    _, _, count = struct.unpack_from("<BxHH", group, 0)
    out = []
    for i in range(count):
        _, _, _, _, _, _, size, res_id = struct.unpack_from("<BBBBHHIH", group, 6 + 14 * i)
        if res_id not in icons:
            raise IconError(f"the icon group names image {res_id}, which the exe does not hold")
        out.append(icons[res_id])
    return out


def ico_images(path: Path) -> list[bytes]:
    """The pictures in a .ico file, in the order its header lists them."""
    data = path.read_bytes()
    _, _, count = struct.unpack_from("<HHH", data, 0)
    out = []
    for i in range(count):
        _, _, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        out.append(data[offset : offset + size])
    return out


def describe(images: list[bytes]) -> str:
    """Each picture as the window shows it. A DIB's header counts its colour mask
    into the height, so the height is halved; a 256x256 entry is a PNG whole."""
    sizes = []
    for image in images:
        if image[:4] == b"\x89PNG":
            # A PNG header is big-endian, unlike everything else here.
            width, height = struct.unpack_from(">II", image, 16)
            sizes.append(f"{width}x{height} png")
            continue
        width, height, _, bpp = struct.unpack_from("<iiHH", image, 4)
        sizes.append(f"{width}x{height // 2} {bpp}bpp")
    return ", ".join(sizes)


def check(exe: Path, wanted: list[bytes]) -> list[str]:
    """Problems with one exe's icon; empty when it carries the reference's pictures."""
    try:
        found = exe_images(exe)
    except (IconError, struct.error) as exc:
        return [f"{exe}: {exc}"]
    if len(found) != len(wanted):
        return [f"{exe}: its icon group holds {len(found)} image(s), the app's .ico holds {len(wanted)}"]
    problems = []
    for index, (got, want) in enumerate(zip(found, wanted), start=1):
        if got != want:
            problems.append(
                f"{exe}: icon image {index} is {describe([got])}, not the {describe([want])} the app's .ico holds"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("exes", nargs="+", type=Path, help="the built exe(s) to read")
    parser.add_argument(
        "--icon",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "src" / "daisy2telmi" / "assets" / "icon.ico",
        help="the icon each exe must carry (default: the app's own)",
    )
    args = parser.parse_args(argv)
    try:
        wanted = ico_images(args.icon)
    except (OSError, struct.error) as exc:
        print(f"{args.icon}: the reference icon cannot be read ({exc})", file=sys.stderr)
        return 1
    problems: list[str] = []
    for exe in args.exes:
        if not exe.is_file():
            problems.append(f"{exe}: no such file")
            continue
        problems.extend(check(exe, wanted))
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        for exe in args.exes:
            print(f"{exe}: icon {describe(exe_images(exe))}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
