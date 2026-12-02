"""XXTEA as the Lunii runs it: its own round count, and only a file's head."""

from __future__ import annotations

import pytest

from daisy2telmi import tea

GENERIC_KEY = bytes.fromhex("0a7abd91a94054a76c9dd4bbe3c0dce0")

# Lunii.RE's `lunii.c`: the first 512 bytes of a picture read off a card. Deciphered
# with the key every Lunii shares, it is a 320x240 four-level bitmap.
BMP_HEAD = bytes.fromhex(
    "5a54209c30867adcc2428c2612f2974c87094f5ea1731dbcf5e6160c96861b3c"
    "27d023f68caad8dc2b24ec3fea7da036b0b82040a99137190938b7c4ba1b5caa"
    "8ac8e1c210069c2f6599415b301c37366c2ad01b8b47894bc2dac4df56ade0bc"
    "0d70d92a536158faaee846bcd370ed6a78fcc42f4c588291d22d0083b9da5efb"
    "a46208640651f9612c1fb3afb855b0a82bbf953e273a9e966829c1cc922277d9"
    "82bc0a9e51eb90f955136b995ee12241dcdd198eb55c31ea4c1724be5b479460"
    "49a4fb72d0603f01d893b83bf7a93987eae33fa1c2a111fa809ec5ad1564c34b"
    "0d28da310012487152e2e96acd6fffdaf7be7048a963e8cf2aef88faf410f747"
    "aa0ac81eefdf5374b14069ffd4336a1f81479cbbd9114a183a91bfc067c05417"
    "fd614788b005729d605720775790199f1c1baff9568a165ed1327a9ba37f1a6a"
    "4c16e57b38d243ab13a25bf5deb77baf155bcc56c31536eb88e839c015e71b15"
    "d53ed17bda20b92b77cd3114b4a93e2b502885c73de221605d6275e0c7dd96ca"
    "52499fd8d09dc48d8da340a09bf0e073ef6ad1159c2c825e8d538a3a202bee32"
    "c8ba136ef8aa7fdf7e264b1269bdc62f47f71742889588bf3607eb641d4eab74"
    "e93e6ff8180c3e73d55620c535670b58b58de2ba348c5a59615346d10ffca8e0"
    "fc1c0df986be12ed5017ff2126f21817f4a9703a75336f83e024eaddf9d64380"
)


def test_the_card_head_deciphers_to_a_picture() -> None:
    plain = tea.decrypt(BMP_HEAD, GENERIC_KEY)
    assert plain[:2] == b"BM"
    assert plain[18:22] == b"\x40\x01\x00\x00"
    assert plain[22:26] == b"\xf0\x00\x00\x00"
    assert plain[28:30] == b"\x04\x00"


def test_the_published_round_count_leaves_the_head_ciphered() -> None:
    """XXTEA as published runs `6 + 52 / words`; the Lunii runs `1 + 52 / words`."""
    published = 6 + 52 // (len(BMP_HEAD) // 4)
    assert tea.decrypt(BMP_HEAD, GENERIC_KEY, published)[:2] != b"BM"


@pytest.mark.parametrize(
    "size, rounds", [(8, 27), (12, 18), (16, 14), (64, 4), (512, 1), (1024, 1)]
)
def test_the_round_count_is_the_devices_own(size: int, rounds: int) -> None:
    assert tea.tea_rounds(size) == rounds


@pytest.mark.parametrize("size", [8, 12, 16, 64, 72, 256, 512, 1024])
def test_a_block_round_trips_at_every_size(size: int) -> None:
    data = bytes((index * 7 + 3) % 256 for index in range(size))
    ciphered = tea.encrypt(data, GENERIC_KEY)
    assert ciphered != data
    assert tea.decrypt(ciphered, GENERIC_KEY) == data


def test_only_the_head_of_a_long_file_is_ciphered() -> None:
    data = bytes((index * 11 + 5) % 256 for index in range(2000))
    ciphered = tea.cipher_head(data, GENERIC_KEY)
    assert len(ciphered) == len(data)
    assert ciphered[:512] != data[:512]
    assert ciphered[512:] == data[512:]
    assert tea.decipher_head(ciphered, GENERIC_KEY) == data


def test_a_file_shorter_than_the_head_is_ciphered_whole() -> None:
    data = bytes((index * 3 + 1) % 256 for index in range(72))
    ciphered = tea.cipher_head(data, GENERIC_KEY)
    assert ciphered == tea.encrypt(data, GENERIC_KEY)
    assert tea.decipher_head(ciphered, GENERIC_KEY) == data


@pytest.mark.parametrize("size", [0, 4, 6, 7, 513])
def test_a_block_xxtea_cannot_take_is_refused(size: int) -> None:
    with pytest.raises(tea.TeaError):
        tea.encrypt(bytes(size), GENERIC_KEY)


def test_a_key_of_the_wrong_size_is_refused() -> None:
    with pytest.raises(tea.TeaError):
        tea.encrypt(bytes(8), GENERIC_KEY[:-1])
    with pytest.raises(tea.TeaError):
        tea.encrypt(bytes(8), GENERIC_KEY + b"\x00")
