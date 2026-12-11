"""The picture the Flam draws itself: a `.lif`.

A `.lif` is a header, a stream of one-byte opcodes, and an end marker. The
opcodes walk a colour state forward: one states a colour outright, one nudges
the current colour by a delta, one repeats it, and one points at a slot of the
sixty-four colours the reader keeps. The stream is read once, in order, so a
picture is stored as the run of colours it is drawn from — a flat card costs a
handful of bytes, and a photograph costs about one byte per pixel where the
colour barely moves.

`decode` follows the device's own reader, including its guess about a tall
picture: one taller than it is wide may have been written a column at a time,
and the reader tells the two readings apart by which one is smoother.
`stores_upright` answers, before a picture is written, whether the device would
show this one the way it was drawn.

The format and the reader's rules are the ones `scarlaty/flam-player` documents
against its `src/formats/lif_decoder.c`.
"""

from __future__ import annotations

from PIL import Image

MAGIC = b"liff"
CHANNELS = 0xA2
END = bytes(7) + b"\x01"
# The device's own ceiling, `LIF_MAX_DIM`.
MAX_DIM = 2047
CACHE_SIZE = 64

# The colour the reader starts on, and the one sitting in each cache slot before
# the first pixel is read. An encoder that assumes something else hands the
# reader a picture it never stored.
START = (0, 0, 0, 255)
EMPTY = (0, 0, 0, 0)

# A tall picture is only second-guessed above this size, and only when one
# reading of it is this much smoother than the other.
TALL_FROM = 64
SMOOTHER = 0.12


class LifError(RuntimeError):
    """A `.lif` that cannot be read, or a picture that cannot be written."""


def _to5(value: int) -> int:
    """Eight bits down to five, so that `_wide5` gives back the nearest eight."""
    return min(31, (value + 4) // 8)


def _to6(value: int) -> int:
    return min(63, (value + 2) // 4)


def _wide5(value: int) -> int:
    return value * 256 // 32


def _wide6(value: int) -> int:
    return value * 256 // 64


_LUT5 = tuple(_to5(value) for value in range(256))
_LUT6 = tuple(_to6(value) for value in range(256))


def _hash(red: int, green: int, blue: int) -> int:
    """The cache slot a colour belongs to. Two colours that land on one slot
    overwrite each other, which is why the slot has to be checked, not trusted."""
    return (red * 7 + green * 5 + blue * 3) & 0x3F


def _pack(red: int, green: int, blue: int) -> tuple[int, int]:
    """The two bytes of a colour: blue, then the green split around the red."""
    return (blue & 0x1F) | ((green & 0x07) << 5), ((green >> 3) & 0x07) | ((red & 0x1F) << 3)


def _unpack(low: int, high: int) -> tuple[int, int, int]:
    """The colour behind the two bytes `_pack` wrote."""
    return low & 0x1F, ((low >> 5) & 0x07) | ((high << 3) & 0x38), (high >> 3) & 0x1F


def _pixels(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """The picture's pixels as the format holds them: five, six and five bits,
    and eight for the alpha. Pillow does the reduction for the whole picture at
    once, which matters on a page of a book drawn at 320x212."""
    red, green, blue, alpha = image.split()
    return list(zip(
        red.point(_LUT5).tobytes(),
        green.point(_LUT6).tobytes(),
        blue.point(_LUT5).tobytes(),
        alpha.tobytes(),
    ))


def _screen(pixels: list[tuple[int, int, int, int]]) -> bytes:
    """The pixels the reader ends up drawing with: the five- and six-bit colours
    widened back to eight."""
    return bytes(
        value
        for red, green, blue, alpha in pixels
        for value in (_wide5(red), _wide6(green), _wide5(blue), alpha)
    )


def _coherence(rgba: bytes, width: int, height: int) -> int:
    """How far the colour moves along the stream, which is how the reader decides
    whether a tall picture was written a row at a time or a column. The alpha is
    left out, as the reader leaves it out."""
    line = width * 4
    score = 0
    for row in range(height):
        base = row * line
        for channel in range(3):
            score += sum(
                abs(a - b)
                for a, b in zip(rgba[base + channel : base + line - 4 : 4], rgba[base + 4 + channel : base + line : 4])
            )
    return score


def _columns(rgba: bytes, width: int, height: int) -> bytes:
    """The same stream read a column at a time, laid back out as rows: what the
    reader gets when it decides a tall picture was written that way."""
    return b"".join(
        rgba[(column * height + row) * 4 : (column * height + row) * 4 + 4]
        for row in range(height)
        for column in range(width)
    )


def _turns(rgba: bytes, width: int, height: int) -> bool:
    """Whether the reader would rather see this stream as columns than as rows."""
    rows = _coherence(rgba, width, height)
    if not rows:
        return False
    columns = _coherence(_columns(rgba, width, height), width, height)
    return columns < rows and 1.0 - columns / rows >= SMOOTHER


def stores_upright(image: Image.Image) -> bool:
    """Whether the device draws this picture the way it was drawn.

    A picture taller than it is wide is read a column at a time whenever that
    reading is smoother than the row reading, because that is how the published
    packs store one. A picture the reader would turn cannot be stored either way
    without it being turned: it has to be widened until it is no longer tall,
    which is what the Flam's own build does for its sprites.
    """
    width, height = image.size
    if height <= width or max(width, height) <= TALL_FROM:
        return True
    return not _turns(_screen(_pixels(image.convert("RGBA"))), width, height)


def encode(image: Image.Image) -> bytes:
    """Draw a Pillow picture as a `.lif`."""
    image = image.convert("RGBA")
    width, height = image.size
    if not 0 < width <= MAX_DIM or not 0 < height <= MAX_DIM:
        raise LifError(f"a .lif is at most {MAX_DIM} px on a side, not {width}x{height}")
    pixels = _pixels(image)

    out = bytearray()
    cache = [EMPTY] * CACHE_SIZE
    red, green, blue, alpha = START

    # The first pixel is always stated outright: a reader that starts on another
    # colour, or on a hidden alpha, would draw the whole picture wrong from there.
    colour = pixels[0]
    out.append(0xFF)
    out += bytes(_pack(*colour[:3]))
    out.append(colour[3])
    red, green, blue, alpha = colour
    cache[_hash(red, green, blue)] = colour

    total = len(pixels)
    index = 1
    while index < total:
        colour = pixels[index]

        if colour == (red, green, blue, alpha):
            # Sixty-two repeats is the most one opcode can carry: the byte that
            # would say sixty-three is the byte that states a colour.
            run = 1
            while index + run < total and pixels[index + run] == colour and run < 62:
                run += 1
            out.append(0xC0 | (run - 1))
            cache[_hash(red, green, blue)] = (red, green, blue, alpha)
            index += run
            continue

        slot = _hash(*colour[:3])
        if cache[slot] == colour:
            out.append(slot)
        elif colour[3] == alpha:
            # Two bytes of colour, or one byte saying how far the colour moved
            # since the last pixel, or two saying how far the green moved and
            # letting the other two channels ride on it. Cheapest first.
            steps = tuple(
                step - wide if step >= half else step
                for step, wide, half in zip(
                    ((colour[0] - red) % 32, (colour[1] - green) % 64, (colour[2] - blue) % 32),
                    (32, 64, 32),
                    (16, 32, 16),
                )
            )
            # The one-byte nudge carries two bits per channel, which the reader
            # reads as the two bits minus two: the moves it can say are -2, -1, 0, +1.
            if all(-2 <= step <= 1 for step in steps):
                out.append(0x40 | ((steps[2] + 2) << 4) | ((steps[1] + 2) << 2) | (steps[0] + 2))
            else:
                green_delta = steps[1]
                # The two five-bit channels are read off the green's move, as two
                # four-bit offsets from it.
                red_offset = (steps[0] - green_delta + 8) % 32
                blue_offset = (steps[2] - green_delta + 8) % 32
                if red_offset <= 15 and blue_offset <= 15:
                    out.append(0x80 | (green_delta + 32))
                    out.append((blue_offset << 4) | red_offset)
                else:
                    out.append(0xFE)
                    out += bytes(_pack(*colour[:3]))
        else:
            out.append(0xFF)
            out += bytes(_pack(*colour[:3]))
            out.append(colour[3])

        red, green, blue, alpha = colour
        cache[slot] = colour
        index += 1

    return MAGIC + width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes((CHANNELS,)) + bytes(out) + END


def decode(data: bytes) -> Image.Image:
    """Read a `.lif` back into a Pillow picture, the way the device reads it."""
    if len(data) < len(MAGIC) + 9 + len(END):
        raise LifError("this .lif is shorter than its own header and end marker")
    if data[:4] not in (MAGIC, MAGIC.upper()):
        raise LifError("this .lif does not start with 'liff'")
    width = int.from_bytes(data[4:8], "big")
    height = int.from_bytes(data[8:12], "big")
    if not 0 < width <= MAX_DIM or not 0 < height <= MAX_DIM:
        raise LifError(f"a .lif is at most {MAX_DIM} px on a side, not {width}x{height}")
    payload = data[13 : len(data) - len(END)]
    if not payload:
        raise LifError("this .lif holds no picture")

    total = width * height
    rgba = bytearray(total * 4)
    cache = [EMPTY] * CACHE_SIZE
    red, green, blue, alpha = START
    run = 0
    position = 0
    pixel = 0
    size = len(payload)

    while pixel < total:
        if run:
            run -= 1
        elif position < size:
            opcode = payload[position]
            position += 1
            if opcode == 0xFE:
                blue, green, red = _unpack(payload[position], payload[position + 1])
                position += 2
            elif opcode == 0xFF:
                blue, green, red = _unpack(payload[position], payload[position + 1])
                alpha = payload[position + 2]
                position += 3
            else:
                tag = opcode & 0xC0
                if tag == 0x00:
                    red, green, blue, alpha = cache[opcode & 0x3F]
                elif tag == 0x40:
                    red = (red + (opcode & 0x03) - 2) % 32
                    green = (green + ((opcode >> 2) & 0x03) - 2) % 64
                    blue = (blue + ((opcode >> 4) & 0x03) - 2) % 32
                elif tag == 0x80:
                    follow = payload[position]
                    position += 1
                    green_delta = (opcode & 0x3F) - 32
                    blue = (blue + green_delta - 8 + (follow >> 4)) % 32
                    green = (green + green_delta) % 64
                    red = (red + green_delta - 8 + (follow & 0x0F)) % 32
                else:
                    run = opcode & 0x3F
        else:
            break

        cache[_hash(red, green, blue)] = (red, green, blue, alpha)
        offset = pixel * 4
        rgba[offset] = _wide5(red)
        rgba[offset + 1] = _wide6(green)
        rgba[offset + 2] = _wide5(blue)
        rgba[offset + 3] = alpha
        pixel += 1

    if height > width and max(width, height) > TALL_FROM and _turns(bytes(rgba), width, height):
        rgba = _columns(bytes(rgba), width, height)
    return Image.frombytes("RGBA", (width, height), bytes(rgba))


def on_black(image: Image.Image) -> Image.Image:
    """The picture as the Flam draws it: its transparent pixels over black.

    A `.lif` leaves its empty pixels transparent and the launcher draws them on a black
    screen. The store's own pictures hold a near-white colour under that transparency, so
    a picture taken out of that world and flattened onto anything else shows a white field
    where the store drew none.
    """
    if image.mode != "RGBA":
        return image
    ground = Image.new("RGB", image.size, (0, 0, 0))
    ground.paste(image, (0, 0), image)
    return ground
