"""XXTEA, the cipher a Lunii card's files are written with.

The Lunii does not use XXTEA as published. It ciphers only the first 512 bytes of a
file, and runs `1 + 52 / words` rounds over them instead of the `6 + 52 / words` the
published algorithm asks for. Lunii.RE read both choices out of the firmware, and its
proof is a 512-byte picture head from a card that deciphers to a valid bitmap header
with the generic key: that head is `lunii.c`'s test block in this package's tests.

Key and data are read as little-endian 32-bit words, like the device reads them.
"""

from __future__ import annotations

import struct

DELTA = 0x9E3779B9
MASK = 0xFFFFFFFF
KEY_SIZE = 16
HEAD_SIZE = 0x200


class TeaError(ValueError):
    """The data or the key is not something XXTEA can take."""


def tea_rounds(size: int) -> int:
    """How many rounds the device runs over a block of `size` bytes."""
    if size < 8 or size % 4:
        raise TeaError(_length_message(size))
    return 1 + 52 // (size // 4)


def encrypt(data: bytes, key: bytes, rounds: int | None = None) -> bytes:
    """`data` ciphered. `rounds` XXTEA rounds, or the device's own count for its size."""
    words = _words(data, key)
    keys = _key(key)
    last = len(words) - 1
    total = 0
    z = words[last]
    for _ in range(tea_rounds(len(data)) if rounds is None else rounds):
        total = (total + DELTA) & MASK
        e = (total >> 2) & 3
        for p in range(last):
            y = words[p + 1]
            z = words[p] = (words[p] + _mx(total, y, z, p, e, keys)) & MASK
        y = words[0]
        z = words[last] = (words[last] + _mx(total, y, z, last, e, keys)) & MASK
    return struct.pack(f"<{len(words)}I", *words)


def decrypt(data: bytes, key: bytes, rounds: int | None = None) -> bytes:
    """`data` deciphered, the inverse of `encrypt`."""
    words = _words(data, key)
    keys = _key(key)
    last = len(words) - 1
    times = tea_rounds(len(data)) if rounds is None else rounds
    total = (times * DELTA) & MASK
    y = words[0]
    for _ in range(times):
        e = (total >> 2) & 3
        for p in range(last, 0, -1):
            z = words[p - 1]
            y = words[p] = (words[p] - _mx(total, y, z, p, e, keys)) & MASK
        z = words[last]
        y = words[0] = (words[0] - _mx(total, y, z, 0, e, keys)) & MASK
        total = (total - DELTA) & MASK
    return struct.pack(f"<{len(words)}I", *words)


def cipher_head(data: bytes, key: bytes, size: int = HEAD_SIZE) -> bytes:
    """Cipher only the first `size` bytes of `data`, and leave the rest as it is.

    The device only ever reads a file's head deciphered, so only its head is ciphered.
    """
    head = data[:size]
    if len(head) < len(data):
        return encrypt(head, key) + data[size:]
    return encrypt(head, key)


def decipher_head(data: bytes, key: bytes, size: int = HEAD_SIZE) -> bytes:
    """Undo `cipher_head`."""
    head = data[:size]
    if len(head) < len(data):
        return decrypt(head, key) + data[size:]
    return decrypt(head, key)


def _mx(total: int, y: int, z: int, p: int, e: int, keys: list[int]) -> int:
    left = (((z >> 5) ^ (y << 2 & MASK)) + ((y >> 3) ^ (z << 4 & MASK))) & MASK
    right = ((total ^ y) + (keys[(p & 3) ^ e] ^ z)) & MASK
    return left ^ right


def _words(data: bytes, key: bytes) -> list[int]:
    if len(key) != KEY_SIZE:
        raise TeaError(f"the key is {len(key)} bytes, not {KEY_SIZE}")
    if len(data) < 8 or len(data) % 4:
        raise TeaError(_length_message(len(data)))
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def _key(key: bytes) -> list[int]:
    return list(struct.unpack("<4I", key))


def _length_message(size: int) -> str:
    return f"{size} bytes is not a block XXTEA can take: 8 bytes at least, in fours"
