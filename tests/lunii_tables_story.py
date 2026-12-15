"""A story written from the four Lunii tables, small enough to read in a test.

The same five stages held plain the way a `.plain.pk` holds them, and ciphered the way a Flam
card holds them: `ni` and `info` plain, `li`, `ri` and `si` ciphered whole, and each picture and
each sound ciphered only over its first 512 bytes.

A cover, a menu of two chapters, one screen inside each, and a last screen that names no picture
of its own. `ni`'s records start where its header says they do - 512 bytes in, not where the
header ends.
"""

from __future__ import annotations

import struct
from pathlib import Path

from daisy2telmi import aes

TITLE = "Le loup et le renard"
HEADER = "<HHIIIII"
HEADER_LENGTH = struct.calcsize(HEADER)
HEAD_LENGTH = 0x200
NO = -1

PICTURES = ("AAAAAAAA", "BBBBBBBB", "CCCCCCCC", "DDDDDDDD")
SOUNDS = ("11111111", "22222222", "33333333", "44444444", "55555555")

# image, sound, ok (start, count, option), home (start, count, option)
STAGES = (
    (0, 0, 0, 1, 0, NO, NO, NO),
    (1, 1, 1, 2, 0, NO, NO, NO),
    (2, 2, 3, 1, 0, 1, 2, 0),
    (3, 3, 4, 1, 0, 1, 2, 0),
    (NO, 4, NO, NO, NO, 1, 2, 0),
)
# The stage each option of each action lands on, tiled by the runs those records name.
INDEX = (1, 2, 3, 4, 4)

PICTURE = b"BM" + bytes(range(256)) * 2 + b"tail" * 20
SOUND = b"\xff\xfb\x50\xc0" + bytes(508) + b"audio" * 16
INFO = f"{TITLE}\r\n{TITLE}\r\n0\r\n{TITLE}".encode()


def _records(stems: tuple[str, ...]) -> bytes:
    return "".join(f"000\\{stem}" for stem in stems).encode("ascii")


def tables() -> dict[str, bytes]:
    """The four tables, under the names a `.plain.pk` holds them under."""
    rows = b"".join(
        struct.pack("<8i6H", image, sound, ok, count, option, home, back, choice, 0, 0, 0, 0, 1, 0)
        for image, sound, ok, count, option, home, back, choice in STAGES
    )
    header = struct.pack(
        HEADER, 1, 1, HEAD_LENGTH, 44, len(STAGES), len(PICTURES), len(SOUNDS)
    )
    # The records start where the header says they do, not where the header ends.
    ni = header + bytes(HEAD_LENGTH - HEADER_LENGTH) + rows
    return {
        "ni": ni,
        "li.plain": b"".join(struct.pack("<i", stage) for stage in INDEX),
        "ri.plain": _records(PICTURES),
        "si.plain": _records(SOUNDS),
    }


def plain_folder(root: Path) -> Path:
    """The story as a pack holds it: the tables plain, the media under their own names."""
    for name, data in tables().items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (root / "info.plain").write_bytes(f"{TITLE}\n{TITLE}\n0\n{TITLE}".encode())
    for stem in PICTURES:
        _write(root / "rf" / "000" / f"{stem}.bmp", PICTURE)
    for stem in SOUNDS:
        _write(root / "sf" / "000" / f"{stem}.mp3", SOUND)
    return root


def card_folder(folder: Path, cipher) -> Path:
    """The story as a Flam card holds it, ciphered with `cipher`'s Lunii keys."""
    plain = tables()
    for name, data in (("ni", plain["ni"]), ("info", INFO)):
        _write(folder / name, data)
    for name in ("li", "ri", "si"):
        _write(folder / name, aes.cbc_encrypt(aes.pad(plain[f"{name}.plain"]), cipher.key, cipher.iv))
    for stem in PICTURES:
        _write(folder / "rf" / "000" / stem, _head(PICTURE, cipher))
    for stem in SOUNDS:
        _write(folder / "sf" / "000" / stem, _head(SOUND, cipher))
    return folder


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _head(data: bytes, cipher) -> bytes:
    return aes.cbc_encrypt(data[:HEAD_LENGTH], cipher.key, cipher.iv) + data[HEAD_LENGTH:]
