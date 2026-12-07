"""AES-128 in CBC mode.

A Flam story keeps its scripts and its `info` file encrypted on the card, with
the key and the IV the device itself carries. Writing a story needs the
encryptor; reading a story back off the card needs the decryptor, and the
converter ships no crypto library for either.
"""

from __future__ import annotations

BLOCK = 16
KEY_LEN = 16
ROUNDS = 10


def _sbox() -> tuple[int, ...]:
    """The AES box, built from the field's inverse and the spec's affine map."""
    exponent: list[int] = [0] * 256
    logarithm: list[int] = [0] * 256
    value = 1
    for step in range(255):
        exponent[step] = value
        logarithm[value] = step
        value = (value ^ ((value << 1) & 0xFF) ^ (0x1B if value & 0x80 else 0)) & 0xFF
    box = []
    for byte in range(256):
        inverse = 0 if byte == 0 else exponent[(255 - logarithm[byte]) % 255]
        out = inverse
        for shift in range(1, 5):
            out ^= ((inverse << shift) & 0xFF) | (inverse >> (8 - shift))
        box.append(out ^ 0x63)
    return tuple(box)


SBOX = _sbox()
INV_SBOX = tuple(sorted(range(256), key=SBOX.__getitem__))
ROUND_CONSTANT = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _times_two(byte: int) -> int:
    return ((byte << 1) ^ 0x1B) & 0xFF if byte & 0x80 else (byte << 1) & 0xFF


def expand_key(key: bytes) -> tuple[bytes, ...]:
    """The 11 round keys of a 128-bit key, as the rounds read them."""
    if len(key) != KEY_LEN:
        raise ValueError(f"the key is {len(key)} bytes, not {KEY_LEN}")
    words = [list(key[start : start + 4]) for start in range(0, KEY_LEN, 4)]
    for index in range(4, 4 * (ROUNDS + 1)):
        previous = list(words[index - 1])
        if index % 4 == 0:
            previous = previous[1:] + previous[:1]
            previous = [SBOX[byte] for byte in previous]
            previous[0] ^= ROUND_CONSTANT[index // 4 - 1]
        words.append([words[index - 4][column] ^ previous[column] for column in range(4)])
    return tuple(
        bytes(byte for word in words[round_ * 4 : round_ * 4 + 4] for byte in word)
        for round_ in range(ROUNDS + 1)
    )


def _shift_rows(state: list[int]) -> list[int]:
    """Row `r` moves left by `r`. The state is read column by column, as the spec lays it out."""
    return [state[4 * ((column + row) % 4) + row] for column in range(4) for row in range(4)]


def _shift_rows_back(state: list[int]) -> list[int]:
    return [state[4 * ((column - row) % 4) + row] for column in range(4) for row in range(4)]


def _mix_columns(state: list[int]) -> list[int]:
    mixed: list[int] = []
    for column in range(4):
        a0, a1, a2, a3 = state[4 * column : 4 * column + 4]
        doubled = [_times_two(a) for a in (a0, a1, a2, a3)]
        mixed += [
            doubled[0] ^ a1 ^ doubled[1] ^ a2 ^ a3,
            a0 ^ doubled[1] ^ a2 ^ doubled[2] ^ a3,
            a0 ^ a1 ^ doubled[2] ^ a3 ^ doubled[3],
            a0 ^ doubled[0] ^ a1 ^ a2 ^ doubled[3],
        ]
    return mixed


# Each column of the inverse is the same four factors, slid one step each row.
INVERSE_MIX = ((14, 11, 13, 9), (9, 14, 11, 13), (13, 9, 14, 11), (11, 13, 9, 14))


def _times(byte: int, factor: int) -> int:
    """`byte` times `factor` in the field: the multiply the inverse column needs."""
    out = 0
    power = byte
    for bit in range(8):
        if factor >> bit & 1:
            out ^= power
        power = _times_two(power)
    return out


def _mix_columns_back(state: list[int]) -> list[int]:
    out: list[int] = []
    for column in range(4):
        a = state[4 * column : 4 * column + 4]
        for row in INVERSE_MIX:
            out.append(
                _times(a[0], row[0])
                ^ _times(a[1], row[1])
                ^ _times(a[2], row[2])
                ^ _times(a[3], row[3])
            )
    return out


def encrypt_block(block: bytes, round_keys: tuple[bytes, ...]) -> bytes:
    """One 16-byte block."""
    if len(block) != BLOCK:
        raise ValueError(f"the block is {len(block)} bytes, not {BLOCK}")
    state = list(block)
    state = [a ^ b for a, b in zip(state, round_keys[0])]
    for round_ in range(1, ROUNDS + 1):
        state = [SBOX[byte] for byte in state]
        state = _shift_rows(state)
        if round_ != ROUNDS:
            state = _mix_columns(state)
        state = [a ^ b for a, b in zip(state, round_keys[round_])]
    return bytes(state)


def decrypt_block(block: bytes, round_keys: tuple[bytes, ...]) -> bytes:
    """One 16-byte block, the rounds run backwards."""
    if len(block) != BLOCK:
        raise ValueError(f"the block is {len(block)} bytes, not {BLOCK}")
    state = list(block)
    state = [a ^ b for a, b in zip(state, round_keys[ROUNDS])]
    for round_ in range(ROUNDS - 1, 0, -1):
        state = _shift_rows_back(state)
        state = [INV_SBOX[byte] for byte in state]
        state = [a ^ b for a, b in zip(state, round_keys[round_])]
        state = _mix_columns_back(state)
    state = _shift_rows_back(state)
    state = [INV_SBOX[byte] for byte in state]
    state = [a ^ b for a, b in zip(state, round_keys[0])]
    return bytes(state)


def pad(data: bytes) -> bytes:
    """Zeros up to the next block. An aligned length adds nothing, an empty file stays empty."""
    remainder = len(data) % BLOCK
    return data if not remainder else data + bytes(BLOCK - remainder)


def cbc_encrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    """`data`, already a whole number of blocks, chained on `iv`."""
    if len(iv) != BLOCK:
        raise ValueError(f"the IV is {len(iv)} bytes, not {BLOCK}")
    if len(data) % BLOCK:
        raise ValueError(f"{len(data)} bytes is not a whole number of blocks")
    round_keys = expand_key(key)
    out = bytearray()
    previous = iv
    for start in range(0, len(data), BLOCK):
        block = bytes(a ^ b for a, b in zip(data[start : start + BLOCK], previous))
        previous = encrypt_block(block, round_keys)
        out += previous
    return bytes(out)


def cbc_decrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    """`data`, a whole number of blocks, unchained from `iv`."""
    if len(iv) != BLOCK:
        raise ValueError(f"the IV is {len(iv)} bytes, not {BLOCK}")
    if len(data) % BLOCK:
        raise ValueError(f"{len(data)} bytes is not a whole number of blocks")
    round_keys = expand_key(key)
    out = bytearray()
    previous = iv
    for start in range(0, len(data), BLOCK):
        block = data[start : start + BLOCK]
        out += bytes(a ^ b for a, b in zip(decrypt_block(block, round_keys), previous))
        previous = block
    return bytes(out)


def unpad(data: bytes) -> bytes:
    """The zeros `pad` added come back off.

    The card reports the padded length, not the length it wrote: only the scripts and
    `info` are ever decrypted, and neither ends in a zero byte.
    """
    return data.rstrip(b"\x00")
