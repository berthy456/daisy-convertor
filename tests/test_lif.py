"""The Flam's own picture format, written and read back."""

from __future__ import annotations

import random

import pytest
from PIL import Image

from daisy2telmi import lif


def _photo(width: int, height: int, seed: int = 7) -> Image.Image:
    """A picture with a moving colour, which is what a chapter card over a cover
    looks like to the format: few repeats, and colours close to their neighbours."""
    rng = random.Random(seed)
    image = Image.new("RGBA", (width, height))
    red, green, blue = rng.randrange(256), rng.randrange(256), rng.randrange(256)
    pixels = []
    for _ in range(width * height):
        red = min(255, max(0, red + rng.randrange(-14, 15)))
        green = min(255, max(0, green + rng.randrange(-14, 15)))
        blue = min(255, max(0, blue + rng.randrange(-14, 15)))
        pixels.append((red, green, blue, 255))
    image.putdata(pixels)
    return image


def _held(image: Image.Image) -> Image.Image:
    """The picture as the format can hold it: the colours it keeps, widened back
    to eight bits, which is what the device ends up drawing."""
    return Image.frombytes("RGBA", image.size, lif._screen(lif._pixels(image.convert("RGBA"))))


def test_a_picture_is_drawn_and_read_back() -> None:
    source = _photo(64, 48)
    image = lif.decode(lif.encode(source))
    assert image.size == source.size
    assert image.tobytes() == _held(source).tobytes()


def test_a_scene_is_drawn_at_the_flams_own_size() -> None:
    source = _photo(320, 212, seed=11)
    data = lif.encode(source)
    assert data[:4] == b"liff"
    assert data[4:8] == (320).to_bytes(4, "big")
    assert data[8:12] == (212).to_bytes(4, "big")
    assert data[12] == lif.CHANNELS
    assert data[-8:] == lif.END
    assert lif.decode(data).tobytes()[:4] == _held(source).tobytes()[:4]
    # One byte per pixel where the colour barely moves, against four for a
    # picture that states every colour outright.
    assert len(data) < 320 * 212 * 3


def test_a_flat_card_costs_a_thousand_bytes() -> None:
    card = Image.new("RGBA", (320, 212), (26, 30, 42, 255))
    data = lif.encode(card)
    # One opcode carries sixty-two repeats, which is as cheap as the format gets.
    assert len(data) < 1200
    assert lif.decode(data).tobytes() == bytes((24, 32, 40, 255)) * (320 * 212)


def test_a_transparent_picture_stays_transparent() -> None:
    """The first pixel is stated with its alpha, so a reader that starts on an
    opaque colour still draws the rest of the picture hidden."""
    empty = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    assert lif.decode(lif.encode(empty)).tobytes() == bytes((0, 0, 0, 0)) * (32 * 32)


def test_a_picture_taken_out_of_the_flam_is_drawn_over_black() -> None:
    """The store leaves a near-white colour under its transparency; the Flam draws it on black."""
    field = Image.new("RGBA", (8, 8), (248, 252, 248, 0))
    field.paste(Image.new("RGB", (4, 4), (20, 60, 200)), (2, 2))

    drawn = lif.on_black(lif.decode(lif.encode(field)))

    assert drawn.mode == "RGB"
    assert drawn.getpixel((0, 0)) == (0, 0, 0), "the field the store left empty is drawn black"
    assert drawn.getpixel((4, 4)) == _held(field).getpixel((4, 4))[:3], "the subject keeps its colour"


def test_a_colour_that_comes_back_is_pointed_at_again() -> None:
    """The reader keeps sixty-four colours; a picture that returns to one of them
    says which slot rather than the colour."""
    band = [(200, 30, 30, 255), (30, 30, 200, 255)] * 500
    image = Image.new("RGBA", (100, 10))
    image.putdata(band)
    data = lif.encode(image)
    assert len(data) < 13 + 1000 * 3
    assert lif.decode(data).tobytes() == _held(image).tobytes()


def test_a_tall_picture_is_left_alone_when_its_rows_are_smoother() -> None:
    """The reader turns a tall picture when reading it a column at a time is
    smoother, because that is how the published packs store one."""
    cover = _photo(104, 136, seed=5)
    assert lif.stores_upright(cover)
    assert lif.decode(lif.encode(cover)).tobytes() == _held(cover).tobytes()


def test_a_tall_picture_of_columns_is_not_stored_tall() -> None:
    """A picture whose columns are smoother than its rows is turned whichever way
    it is stored, so it has to be widened before it is written."""
    striped = Image.new("RGBA", (104, 136))
    striped.putdata([(120 if column % 2 else 40, 60, 60, 255) for _ in range(136) for column in range(104)])
    assert not lif.stores_upright(striped)

    wide = Image.new("RGBA", (136, 136))
    wide.paste(striped, (0, 0))
    assert lif.stores_upright(wide)
    assert lif.decode(lif.encode(wide)).tobytes() == _held(wide).tobytes()


def test_a_small_tall_picture_is_kept() -> None:
    """Below the size the reader second-guesses, a tall sprite is stored tall."""
    sprite = Image.new("RGBA", (20, 40), (255, 200, 0, 255))
    assert lif.stores_upright(sprite)
    assert lif.decode(lif.encode(sprite)).tobytes() == bytes((248, 200, 0, 255)) * (20 * 40)


@pytest.mark.parametrize("size", [(0, 10), (10, 0), (lif.MAX_DIM + 1, 10), (10, lif.MAX_DIM + 1)])
def test_a_picture_the_device_cannot_draw_is_refused(size: tuple[int, int]) -> None:
    with pytest.raises(lif.LifError):
        lif.encode(Image.new("RGBA", size))


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"png" + bytes(20),
        b"liff" + (4).to_bytes(4, "big") + (4).to_bytes(4, "big") + b"\xa2" + lif.END,
        b"liff" + (0).to_bytes(4, "big") + (4).to_bytes(4, "big") + b"\xa2" + b"\xfe\x00\x00" + lif.END,
        b"liff" + (9999).to_bytes(4, "big") + (4).to_bytes(4, "big") + b"\xa2" + b"\xfe\x00\x00" + lif.END,
    ],
)
def test_a_file_that_is_not_a_picture_says_so(data: bytes) -> None:
    with pytest.raises(lif.LifError):
        lif.decode(data)
