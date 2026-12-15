"""Scene images: placeholders, and a user's cover cropped into Telmi's sizes.

ffmpeg scales, crops and composites. Every word — a card's number, a card's opening
words, a whole sentence — is drawn with the typeface bundled in assets. Languages
whose script that typeface cannot write (Chinese, Arabic) get the number on its
own, which needs no letters to be legible.
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFont

from .audio import ffmpeg_failure, require_ffmpeg
from .i18n import language
from .lif import LifError, decode as decode_lif, on_black
from .proc import NO_WINDOW, UTF8

TITLE_IMAGE = "title.png"
COVER_IMAGE = "cover.png"
# The unlettered cover inside `images/`, for a chapter stage to show while it plays:
# a stage's picture is read from `images/`, and the root `title.png` is out of reach.
PLAY_IMAGE = "play.png"
IMAGE_SIZE = (640, 480)
COVER_SIZE = (512, 512)

# What each player's screen shows, so the picture is drawn where it will be seen:
# a cover cropped for a 320x240 Lunii keeps the band that Lunii displays. The
# Merlin has no screen: its story is drawn at Telmi's sizes and merlin.py cuts the
# 128x128 card pictures from them, so the story folder it leaves behind is one the
# Telmi player can still read.
SCREENS = {
    "telmi": (IMAGE_SIZE, COVER_SIZE),
    "lunii": ((320, 240), (320, 240)),
    "lunii-pk": ((320, 240), (320, 240)),
    "flam": ((320, 212), (104, 136)),
    "flam-pk": ((320, 212), (104, 136)),
    "merlin": (IMAGE_SIZE, COVER_SIZE),
}


def screen(player: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """The scene and cover sizes of one player."""
    return SCREENS[player]


# The scene size of every player, so a picture can be recognised as one of them.
SCENE_SIZES = frozenset(scene for scene, _ in SCREENS.values())


def screen_fit(source: tuple[int, int], target: tuple[int, int]) -> str:
    """How a picture of `source` size lands on a screen of `target` size.

    A picture that is one player's own screen, going to a player whose screen has a
    different shape, is stretched to fill it: a 640x480 Telmi ground onto a 320x212
    Flam screen loses 11,7 % of its height to a centre-crop, and a game whose picture
    is the clue cannot afford that. A picture that is not a screen's own - a book's
    photograph - keeps the frame's crop, because distorting a photograph is worse than
    framing it.
    """
    if source not in SCENE_SIZES or target not in SCENE_SIZES:
        return "crop"
    return "crop" if source[0] * target[1] == source[1] * target[0] else "stretch"


def picture_fit(source: Path, target: tuple[int, int], own: bool) -> str:
    """How the picture at `source` lands on a screen of `target` size.

    A picture the pack carries is the story itself: it fills the screen it is moved
    onto, whatever shape either one has, because a cut or a band takes part of the
    story away. A picture the user chose keeps the frame's crop - distorting a
    photograph is worse than framing it - and among those, only a picture that is one
    player's own screen going to another's fills it: `screen_fit`.
    """
    return "stretch" if own else screen_fit(_picture_size(source), target)


BACKGROUND = (26, 30, 42)
BAND = (78, 92, 122)

# A Lunii that is not a Flam has no colour panel: sixteen greys, and the light end
# of them, so its cards are drawn the other way round — white ground, black ink.
# The published packs keep the same sixteen levels in each picture's own palette.
LUNII_STYLES = ("colour", "bw")

GREY_LEVELS = 16
_GREY_STEP = 255 // (GREY_LEVELS - 1)
_GREY_LEVELS = tuple(_GREY_STEP * level for level in range(GREY_LEVELS))

_PALETTE = {
    "colour": {"background": BACKGROUND, "band": BAND, "ink": (255, 255, 255), "border": (0, 0, 0)},
    "bw": {"background": (255, 255, 255), "band": _GREY_LEVELS[11], "ink": (0, 0, 0), "border": (255, 255, 255)},
}


def _palette(style: str, negative: bool = False) -> dict:
    """The card's own colours; a negative turns the black-and-white one inside out."""
    palette = _PALETTE[style]
    if not negative:
        return palette
    # A grey of the black-and-white palette is one number, and 255 is the top of
    # its sixteen levels, so flipping it lands on a level too.
    return {key: (255 - value if isinstance(value, int) else tuple(255 - channel for channel in value))
            for key, value in palette.items()}


class ImageError(RuntimeError):
    """Raised when ffmpeg cannot produce a scene image."""


def _png(width: int, height: int, rows: list[bytes], colour_type: int = 2) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        body = tag + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def placeholder_png(
    width: int = IMAGE_SIZE[0], height: int = IMAGE_SIZE[1], style: str = "colour", negative: bool = False
) -> bytes:
    """A flat placeholder, written by hand so the converter needs no image library."""
    palette = _palette(style, negative)
    band_top, band_bottom = height // 2 - 48, height // 2 + 48
    rows = []
    for y in range(height):
        rgb = palette["band"] if band_top <= y < band_bottom else palette["background"]
        rows.append(bytes(_rgb(rgb)) * width)
    return _png(width, height, rows)


MARGIN = 24
CARD_LINES = 3
CARD_WORDS = 20
# The card's two lettering sizes, as fractions of its screen's height, and the air
# between two lines of its words. The web page sizes its cards the same way, so the
# same part is the same card on both.
CARD_NUMBER_SIZE = 11
CARD_WORD_SIZE = 17
CARD_WORD_PITCH = 1.3
# A digit's ink is about three quarters of the font size, in any of them.
DIGIT_INK = 0.72

# Where a card's two lettering lines sit: three bands down the screen, three across
# it. The GUI offers the nine to each line, and the web page draws the same nine.
CARD_PLACES = [
    "top_left",
    "top_centre",
    "top_right",
    "centre_left",
    "centre",
    "centre_right",
    "bottom_left",
    "bottom_centre",
    "bottom_right",
]
CARD_NUMBER_PLACE = "top_right"
CARD_TITLE_PLACE = "top_left"
# A chapter card that has a key of its own is drawn as a wheel of the story's chapter
# names instead of as a cover with a number on it: the chosen chapter across the middle
# of the screen, the chapters on either side of it lettered past it, and its key in the
# corner.
CARD_WHEEL_GREY = (140, 140, 140)
# The chosen name's border is heavier than any other line on the card, which is what
# makes it read as the one the listener is on.
CARD_WHEEL_BOLD = 5

# A place is the point the text is held at, and the anchor that point is held with.
CARD_ANCHORS = {
    "top_left": "la",
    "top_centre": "ma",
    "top_right": "ra",
    "centre_left": "lm",
    "centre": "mm",
    "centre_right": "rm",
    "bottom_left": "lb",
    "bottom_centre": "mb",
    "bottom_right": "rb",
}


def card_places(number_at: str, title_at: str) -> tuple[str, str]:
    """The two places as a card can letter them.

    A pair that puts both lines at one place moves the title to the next free place:
    a card cannot letter two lines on top of each other.
    """
    if title_at == number_at:
        title_at = next(place for place in CARD_PLACES if place != number_at)
    return number_at, title_at


def _layout(width: int) -> tuple[int, int]:
    """The margin and the height the cover keeps to itself.

    A smaller screen shrinks both by the same step, so a card keeps the same
    furniture whatever it is drawn for.
    """
    step = width / IMAGE_SIZE[0]
    return max(6, round(MARGIN * step)), width // 4 * 3 // 4


def _card_typeface(height: int, script: str = "latin") -> ImageFont.FreeTypeFont:
    """The typeface a card's opening words are written in."""
    return _typeface(max(1, round(height / CARD_WORD_SIZE)), script)


def _outline(size: int) -> int:
    """The weight of a letter's border: the same at every screen size."""
    return max(1, round(size / 7))


def card_words(text: str, width: int = IMAGE_SIZE[0], height: int = IMAGE_SIZE[1]) -> list[str]:
    """The opening words of a part, as up to three lines the card can show.

    No typeface carries every script, so a part whose words none of them can write
    gets no lines at all: the number and the spoken snippet still place the
    listener.
    """
    script = _script(text)
    font = _card_typeface(height, script)
    words = _lettered(script, text).split()[:CARD_WORDS]
    if not words:
        return []
    return _wrap(" ".join(words), font, width - 2 * _layout(width)[0])[:CARD_LINES]


def _number_card(drawn: ImageDraw.ImageDraw, label: str, width: int, height: int, palette: dict) -> None:
    """Letter a four-grey card: its number alone, as large as the screen allows.

    The Lunii screen sits behind a plastic window, so nothing drawn small is
    readable there: no word, no total and no opening words, only the number. It is
    sized as a three-digit one, so every card of a story carries a number of the
    same height and a story of a hundred parts fills the width of the screen.
    """
    margin = _layout(width)[0]
    script = _script(label)
    base = max(1, round(height / CARD_NUMBER_SIZE))
    widest = max(_typeface(base, script).getlength(label), _typeface(base).getlength("888"))
    size = int(min(base * (width - 2 * margin) / widest, (height - 2 * margin) / DIGIT_INK))
    ink = round(size * DIGIT_INK)
    middle = height // 2
    drawn.rectangle(
        (0, middle - ink // 2 - margin, width - 1, middle + ink // 2 + margin),
        fill=_rgb(palette["background"]),
    )
    font = _typeface(size, script)
    # A typeface leaves room above and below the letters it draws, and the room is
    # not the same for every digit: the number is centred on what it actually inks.
    box = drawn.textbbox((width // 2, middle), label, font=font, anchor="mm")
    drawn.text(
        (width // 2, middle + middle - (box[1] + box[3]) // 2),
        label,
        font=font,
        fill=_rgb(palette["ink"]),
        stroke_width=max(4, round(size / 12)),
        stroke_fill=_rgb(palette["border"]),
        anchor="mm",
    )


def _place(place: str, width: int, height: int, margin: int) -> tuple[int, int, str]:
    """The point one of the nine places puts text at, and the anchor held there."""
    row, _, side = place.partition("_")
    side = side or "centre"
    x = {"left": margin, "centre": width // 2, "right": width - margin}[side]
    y = {"top": margin, "centre": height // 2, "bottom": height - margin}[row]
    return x, y, CARD_ANCHORS[place]


def _number_size(label: str, width: int, height: int) -> int:
    """The size a card's number line is drawn at.

    Its own size, shrunk only when the line is too wide for the card, and never
    below the size of the card's own opening words: below that the number stops
    being the thing a listener reads on a card.
    """
    base = max(1, round(height / CARD_NUMBER_SIZE))
    room = width - 2 * _layout(width)[0]
    wide = _typeface(base, _script(label)).getlength(label)
    if wide <= room:
        return base
    return max(max(1, round(height / CARD_WORD_SIZE)), int(base * room / wide))


def _side(place: str) -> str:
    """Which third of the card's width a place stands in."""
    return place.partition("_")[2] or "centre"


def _band_room(place: str, held_by: str, held_width: int, width: int, margin: int) -> tuple[int, int]:
    """The stretch of a band a second line has left to it, once the first is drawn.

    Two lines lettered on one band share it: the one that came first keeps the room
    its own width needs, and the other is laid out in what is left.
    """
    edge = margin + held_width + margin
    side = _side(held_by)
    if side == "left":
        return edge, width - margin
    if side == "right":
        return margin, width - edge
    # The first line stands in the middle of the band, so the second takes one side of it.
    half = (width - held_width) // 2
    left = _side(place) == "left"
    return (margin, half - margin) if left else (width - half + margin, width - margin)


def _title_size(title: str, room: int, height: int, big: bool = False) -> int:
    """The size a chapter title is drawn at, or 0 when the card has no room for it.

    A title is lettered at the size of the card's opening words - twice that when it
    was asked for big - and shrunk to fit the room its band leaves it. What is never
    crossed is half the size of the opening words, big asked for or not: under that
    the title stops being readable and is left off. A title big enough to be asked
    for at all therefore always survives the doubling, because twice the room it
    needs is what it already had.
    """
    words = max(1, round(height / CARD_WORD_SIZE))
    base = words * 2 if big else words
    wide = _typeface(base, _script(title)).getlength(title)
    if wide <= room:
        return base
    size = int(base * room / wide)
    return size if size * 2 >= words else 0


def _lettering(
    label: str,
    text: str,
    width: int,
    height: int,
    style: str,
    negative: bool,
    title: str = "",
    number_at: str = CARD_NUMBER_PLACE,
    title_at: str = CARD_TITLE_PLACE,
    title_big: bool = False,
) -> Image.Image:
    """One card's lettering on a transparent canvas: its number, its title, and the words it opens with.

    A colour card draws its two lines where they were placed, and its opening words
    under the height the cover keeps to itself. A four-grey card is the Lunii's, and
    draws the number alone.
    """
    palette = _palette(style, negative)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    drawn = ImageDraw.Draw(canvas)
    margin = _layout(width)[0]
    if style == "bw":
        # The ground is painted as wide as the number it carries: a card lettered
        # with nothing carries no ground either, and its cover keeps the screen.
        if label:
            _number_card(drawn, label, width, height, palette)
        return canvas

    def line(content: str, place: str, size: int, span: tuple[int, int] | None = None) -> None:
        x, y, anchor = _place(place, width, height, margin)
        if span:
            lo, hi = span
            x = {"left": lo, "centre": (lo + hi) // 2, "right": hi}[_side(place)]
        drawn.text(
            (x, y),
            content,
            font=_typeface(size, _script(content)),
            fill=_rgb(palette["ink"]),
            stroke_width=_outline(size),
            stroke_fill=_rgb(palette["border"]),
            anchor=anchor,
        )

    number_size = _number_size(label, width, height)
    line(label, number_at, number_size)
    if title:
        span = None
        room = width - 2 * margin
        if number_at.partition("_")[0] == title_at.partition("_")[0]:
            held = _typeface(number_size, _script(label)).getlength(label)
            span = _band_room(title_at, number_at, held, width, margin)
            room = span[1] - span[0]
        size = _title_size(title, room, height, title_big)
        if size:
            line(title, title_at, size, span)
    font = _card_typeface(height, _script(text))
    pitch = round(font.size * CARD_WORD_PITCH)
    top = margin + _layout(width)[1] + margin
    for offset, words in enumerate(card_words(text, width, height)):
        drawn.text(
            (margin, top + offset * pitch),
            words,
            font=font,
            fill=_rgb(palette["ink"]),
            stroke_width=_outline(font.size),
            stroke_fill=_rgb(palette["border"]),
            anchor="la",
        )
    return canvas


def _wheel_lettering(
    label: str,
    names: Sequence[str],
    width: int,
    height: int,
    style: str,
    number_at: str = CARD_NUMBER_PLACE,
) -> Image.Image:
    """One chapter card as a wheel of the story's chapter names, on a transparent canvas.

    The chosen chapter is lettered across the middle of the screen, at twice the size of a
    card's opening words and with a heavier border than any other line on it: it is the one
    the listener is on. The chapter before it and the chapter after it are lettered above
    and below it, at the size of the opening words and in grey, so the card reads as a list
    the listener is in the middle of rather than as one name. A name too wide for the card
    is left off, as any title too wide for a card is. The counter keeps the place the card's
    number was given.
    """
    palette = _palette(style)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    drawn = ImageDraw.Draw(canvas)
    margin = _layout(width)[0]
    room = width - 2 * margin
    previous, chosen, following = names

    size = _title_size(chosen, room, height, True)
    if size:
        font = _typeface(size, _script(chosen))
        bold = max(_outline(size), round(size / CARD_WHEEL_BOLD))
        box = drawn.textbbox((width // 2, height // 2), chosen, font=font, anchor="mm", stroke_width=bold)
        drawn.text(
            (width // 2, height // 2),
            chosen,
            font=font,
            fill=_rgb(palette["ink"]),
            stroke_width=bold,
            stroke_fill=_rgb(palette["border"]),
            anchor="mm",
        )
        # A grey card has sixteen levels, and a grey letter is not among them: on the
        # Lunii's card its neighbours are told apart by their size alone.
        grey = CARD_WHEEL_GREY if style == "colour" else _rgb(palette["ink"])
        gap = max(2, round(size / 8))
        for name, held, anchor in ((previous, box[1] - gap, "mb"), (following, box[3] + gap, "ma")):
            small = _title_size(name, room, height)
            if not small:
                continue
            drawn.text(
                (width // 2, held),
                name,
                font=_typeface(small, _script(name)),
                fill=grey,
                stroke_width=_outline(small),
                stroke_fill=_rgb(palette["border"]),
                anchor=anchor,
            )
    if label:
        x, y, anchor = _place(number_at, width, height, margin)
        number = _number_size(label, width, height)
        drawn.text(
            (x, y),
            label,
            font=_typeface(number, _script(label)),
            fill=_rgb(palette["ink"]),
            stroke_width=_outline(number),
            stroke_fill=_rgb(palette["border"]),
            anchor=anchor,
        )
    return canvas


# A letter edge is cut from a mask rather than kept as drawn: a grey card has sixteen
# levels, and the half-greys a soft edge is made of are not among them.
_HARD_EDGE = [0 if level < 128 else 255 for level in range(256)]


def _hard_lettering(lettering: Image.Image) -> Image.Image:
    """The lettering cut back to the card's own colours, in its ink and its ground and
    its edges alike: a grey card has sixteen levels, and the half-greys a soft letter
    edge is made of are not among them.

    Drawing a letter blends its colour into whatever it lands on, so the blend has to
    be cut on the colour as much as on the coverage — a hard edge over soft ink is
    still soft ink.
    """
    return Image.merge("RGBA", [lettering.getchannel(band).point(_HARD_EDGE) for band in "RGBA"])


def card_png(
    label: str,
    text: str = "",
    width: int = IMAGE_SIZE[0],
    height: int = IMAGE_SIZE[1],
    style: str = "colour",
    negative: bool = False,
    title: str = "",
    number_at: str = CARD_NUMBER_PLACE,
    title_at: str = CARD_TITLE_PLACE,
    title_big: bool = False,
) -> bytes:
    """A card on its own: the part number, and the words it opens with when we can draw them."""
    lettering = _lettering(
        label, text, width, height, style, negative, title, number_at, title_at, title_big
    )
    if style == "bw":
        lettering = _hard_lettering(lettering)
    canvas = Image.new("RGB", (width, height), _rgb(_palette(style, negative)["background"]))
    canvas.paste(lettering, (0, 0), lettering)
    return _photo_png(canvas)


def card_layer(
    label: str,
    text: str = "",
    width: int = IMAGE_SIZE[0],
    height: int = IMAGE_SIZE[1],
    style: str = "colour",
    negative: bool = False,
    title: str = "",
    number_at: str = CARD_NUMBER_PLACE,
    title_at: str = CARD_TITLE_PLACE,
    title_big: bool = False,
) -> Image.Image:
    """The same lettering on a transparent canvas, to lay over a cropped cover."""
    lettering = _lettering(
        label, text, width, height, style, negative, title, number_at, title_at, title_big
    )
    return _hard_lettering(lettering) if style == "bw" else lettering


def card_layer_png(
    label: str,
    text: str = "",
    width: int = IMAGE_SIZE[0],
    height: int = IMAGE_SIZE[1],
    style: str = "colour",
    negative: bool = False,
    title: str = "",
    number_at: str = CARD_NUMBER_PLACE,
    title_at: str = CARD_TITLE_PLACE,
    title_big: bool = False,
) -> bytes:
    """`card_layer`, written as the PNG a preview or another process can read."""
    return _photo_png(
        card_layer(
            label, text, width, height, style, negative, title, number_at, title_at, title_big
        )
    )


# A sentence's own picture: the whole of it, at the largest lettering the screen
# still holds. The screen is small, so the size is found by trying the largest and
# stepping down until every line of the sentence fits on it. The ceiling is the web
# page's, so the same sentence is the same size on both.
CAPTION_MAX_SIZE = 96
CAPTION_MIN_SIZE = 10
# The air between two lines of a caption grows with the lettering, but never below
# a few pixels: at the small lettering a tall sentence needs, one pixel of air reads
# as one solid block of words.
CAPTION_LINE_GAP = 4

# A sentence needs letterforms of its own width, and lower case as well as upper,
# to be read at the size a small screen forces on it. Arimo is metric compatible
# with Arial and carries the Latin, Greek and Cyrillic letters of the languages the
# app speaks; Noto Sans Arabic and Noto Sans SC carry the two Arimo cannot write.
# All three carry the SIL Open Font Licence, whose text sits beside each in assets;
# that licence lets them travel inside the binaries.
ASSETS = Path(__file__).resolve().parent / "assets"
FONTS = {
    "latin": "Arimo.ttf",
    "arabic": "NotoSansArabic.ttf",
    "chinese": "NotoSansSC-Regular.otf",
}
# Asked in this order: the first typeface that has a glyph for every character of a
# line is the one it is lettered with. Digits and punctuation are in all three, so a
# bare number keeps the typeface it always had, and a line mixing Han with Latin is
# lettered whole by the one that carries both.
SCRIPTS = ["latin", "arabic", "chinese"]
# A font answers a character it has no glyph for with its own .notdef box, which is
# the same picture for every character it cannot write.
_NOTDEF = "￿"
# The size the glyph test is made at: big enough that a real glyph is never the
# empty mask a hairline font draws, small enough to run over a whole sentence.
_PROBE_SIZE = 20

_SIZES: dict[tuple[int, str], ImageFont.FreeTypeFont] = {}
_GLYPHS: dict[tuple[str, str], bool] = {}
_NOTDEF_MASK: dict[str, bytes] = {}


def _typeface(size: int, script: str = "latin") -> ImageFont.FreeTypeFont:
    """One typeface at one pixel size, loaded once."""
    found = _SIZES.get((size, script))
    if found is None:
        found = ImageFont.truetype(str(ASSETS / FONTS[script]), size)
        _SIZES[(size, script)] = found
    return found


def _glyph(script: str, character: str) -> bool:
    """Whether one typeface has a letter for one character."""
    known = _GLYPHS.get((script, character))
    if known is None:
        font = _typeface(_PROBE_SIZE, script)
        blank = _NOTDEF_MASK.setdefault(script, bytes(font.getmask(_NOTDEF)))
        known = bytes(font.getmask(character)) != blank
        _GLYPHS[(script, character)] = known
    return known


def _script(text: str) -> str:
    """The typeface a line of text is lettered with.

    A line is asked of the three in order, and the first that can write all of it
    answers. A line none of them can write is left to the first, which drops the
    characters it has no glyph for.
    """
    words = " ".join(text.split())
    for script in SCRIPTS:
        if all(_glyph(script, character) for character in words):
            return script
    return SCRIPTS[0]


def _letterable(script: str, text: str) -> str:
    """`text` in single-spaced words, with every character the typeface has no glyph for turned into a space.

    A sentence keeps the line breaks the page it was written on had, and the font
    renderer refuses to lay one out at all: here they are word separators.
    """
    return "".join(character if _glyph(script, character) else " " for character in " ".join(text.split()))


def _lettered(script: str, text: str) -> str:
    """The words of `text` one typeface can letter, or nothing when it has no letters for any of them.

    A part written in a script none of the three carries is left with its punctuation
    behind, and a card or a caption of one comma says nothing about the part it sits on.
    """
    kept = _letterable(script, text)
    return kept if any(character.isalpha() for character in kept) else ""


def line_pitch(font: ImageFont.FreeTypeFont) -> int:
    """How many pixel rows one line of a caption takes: its lettering and the air under it."""
    ascent, descent = font.getmetrics()
    return ascent + descent + max(CAPTION_LINE_GAP, round(font.size / 8))


def _block(lines: list[str], font: ImageFont.FreeTypeFont) -> int:
    """The height a caption's lines take on the screen."""
    return (len(lines) - 1) * line_pitch(font) + sum(font.getmetrics())


def _wrap(text: str, font: ImageFont.FreeTypeFont, room: int) -> list[str]:
    """`text` in lines no wider than `room`; a word wider than that is cut."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        if line and font.getlength(f"{line} {word}") <= room:
            line = f"{line} {word}"
            continue
        if line:
            lines.append(line)
            line = ""
        while font.getlength(word) > room:
            taken = 1
            while taken < len(word) and font.getlength(word[: taken + 1]) <= room:
                taken += 1
            lines.append(word[:taken])
            word = word[taken:]
        line = word
    if line:
        lines.append(line)
    return lines


def _uppered(text: str, upper: bool) -> str:
    """The sentence as it will be lettered: capitals where they were asked for.

    The case is changed before the sentence is measured, because capitals are wider
    than lower case and the size the screen holds is found by measuring. A script
    with no case - Arabic, Chinese - answers itself.
    """
    return text.upper() if upper else text


def _caption_fit(text: str, width: int, height: int, upper: bool = False) -> tuple[int, list[str]]:
    """The largest lettering size the whole sentence fits at, and its lines.

    A bigger size needs more lines and taller ones, so the sizes are searched by
    halving: the largest one that holds is found in a handful of tries, which
    matters when a book has a thousand sentences to letter.
    """
    text = _uppered(text, upper)
    margin = _layout(width)[0]
    room_w, room_h = width - 2 * margin, height - 2 * margin
    script = _script(text)
    kept = _lettered(script, text)
    if not kept:
        return CAPTION_MIN_SIZE, []
    best: tuple[int, list[str]] | None = None
    low, high = CAPTION_MIN_SIZE, CAPTION_MAX_SIZE
    while low <= high:
        size = (low + high) // 2
        font = _typeface(size, script)
        lines = _wrap(kept, font, room_w)
        if lines and _block(lines, font) <= room_h:
            best = size, lines
            low = size + 1
        else:
            high = size - 1
    if best is not None:
        return best
    # Nothing above the smallest size held: the smallest size, and only the lines
    # the screen has room for.
    font = _typeface(CAPTION_MIN_SIZE, script)
    lines = _wrap(kept, font, room_w)
    room = max(1, 1 + (room_h - sum(font.getmetrics())) // line_pitch(font))
    return CAPTION_MIN_SIZE, lines[:room]


def caption_lines(text: str, width: int, height: int, upper: bool = False) -> list[str]:
    """The sentence as one screen will show it, at the largest size that holds it.

    A sentence the caption font has no letters for gets no lines at all: the audio
    is still there, only the words are not something we can draw.
    """
    return _caption_fit(text, width, height, upper)[1]


def _photo_png(canvas: Image.Image) -> bytes:
    """A canvas Pillow drew, written as the PNG the machine will read."""
    buffer = io.BytesIO()
    canvas.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def caption_png(
    text: str,
    width: int = IMAGE_SIZE[0],
    height: int = IMAGE_SIZE[1],
    style: str = "colour",
    negative: bool = False,
    upper: bool = False,
) -> bytes:
    """One sentence on its own ground: no cover behind it, nothing but the words."""
    palette = _palette(style, negative)
    canvas = Image.new("RGB", (width, height), _rgb(palette["background"]))
    text = _uppered(text, upper)
    size, lines = _caption_fit(text, width, height)
    if not lines:
        return _photo_png(canvas)
    font = _typeface(size, _script(text))
    pitch = line_pitch(font)
    top = max(_layout(width)[0], (height - _block(lines, font)) // 2)
    ground = Image.new("L", (width, height), 0)
    drawn = ImageDraw.Draw(ground)
    for offset, line in enumerate(lines):
        drawn.text(
            ((width - round(font.getlength(line))) // 2, top + offset * pitch),
            line,
            font=font,
            fill=255,
        )
    canvas.paste(_rgb(palette["ink"]), (0, 0), ground.point(_HARD_EDGE))
    return _photo_png(canvas)


def card_label(
    language_code: str,
    number: int,
    total: int,
    word: bool = True,
    show_total: bool = True,
    screen: tuple[int, int] = IMAGE_SIZE,
) -> str:
    """The first line drawn on a card, in the story's language.

    The line is lettered with the typeface that can write it, so an Arabic or a
    Chinese story carries its own word for the chapter. A script none of them
    carries leaves the number alone: it is the part that has to be read, and the
    spoken card already says the word. A part cut below chapter level gets the
    number alone as well, because none of the words we have would be the right one
    for it.
    """
    width, height = screen
    shown = f"{number}/{total}" if show_total else str(number)
    label = f"{language(language_code).card.upper()} {shown}" if word else shown
    return label if _letterable(_script(label), label) == label else shown


def card_title(title: str, screen: tuple[int, int] = IMAGE_SIZE, big: bool = False) -> str:
    """The chapter's own name as a card letters it, or nothing when it cannot.

    A title is a line of its own, placed where it was asked to be: it is left off
    when the card's typeface has no letters for it, or when it would have to be
    shrunk past the size a card's words are readable at. Asking for it big only
    makes the lettering larger, never the title impossible.
    """
    named = " ".join(title.split()).upper()
    if not named or _letterable(_script(named), named) != named:
        return ""
    margin = _layout(screen[0])[0]
    return named if _title_size(named, screen[0] - 2 * margin, screen[1], big) else ""


def _run(args: list[str], description: str) -> None:
    result = subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, **UTF8)
    if result.returncode != 0:
        raise ImageError(
            f"{description}: {ffmpeg_failure(args, result.returncode, result.stderr or result.stdout)}"
        )


# A tall cover loses its title to a centre-crop, so which band survives is the
# user's call.
CROP_MODES = ("top", "center", "bottom")

# Where the frame sits over the cover, as fractions of the room it has to move
# in: 0 is the cover's left/top edge, 1 its right/bottom edge. The web page lets
# the frame be dragged and enlarged anywhere inside these bounds, so the desktop
# reads the same two numbers rather than only the three bands.
CROP_FOCUS = {"top": (0.5, 0.0), "center": (0.5, 0.5), "bottom": (0.5, 1.0)}
# The slider's ends are the two things a listener can see: the whole cover with the
# frame's extra room filled by bands, and the cover filling the frame.
MIN_ZOOM = 0.0
MAX_ZOOM = 4.0

# `crop` enlarges the picture until it covers the frame and cuts it back to the frame,
# which is what a photograph wants. `stretch` scales width and height apart so the
# picture lands exactly on the frame: nothing is cut off the edges and no band is
# added, and the shape gives a little instead. A picture drawn for another player's
# screen is the one that needs it - see `FIT_MODES` and `screen_fit`.
FIT_MODES = ("crop", "stretch")

# The aspect multiplies the horizontal scale of both modes: 1 leaves the fit the mode
# chose, above 1 the picture is wider than the frame and the frame cuts the sides,
# below 1 it is narrower and the frame's band fills the room at the sides.
MIN_ASPECT = 0.5
MAX_ASPECT = 2.0
ASPECT_STEP = 0.05


def clamp_zoom(value: float) -> float:
    return min(max(MIN_ZOOM, float(value)), MAX_ZOOM)


def clamp_aspect(value: float) -> float:
    return min(max(MIN_ASPECT, float(value)), MAX_ASPECT)


def clamp_focus(value: float) -> float:
    return min(max(0.0, float(value)), 1.0)


def _rgb(value: tuple[int, int, int] | int) -> tuple[int, int, int]:
    """The black-and-white palette holds its greys as one number; ffmpeg and Tk want three."""
    return value if isinstance(value, tuple) else (value, value, value)


def _hex(rgb: tuple[int, int, int] | int) -> str:
    return "0x%02x%02x%02x" % _rgb(rgb)


def _grey_level(value: int, negative: bool = False) -> int:
    """The grey one brightness lands on once `_grey_chain` has done with it.

    The same three steps in Python as in the ffmpeg chain: the contrast first, then
    the swap, then the levels. A preview fills its empty room with one solid colour
    and cannot run it through ffmpeg, so this says where that colour ends up.
    """
    light = max(0, min(255, round((value - 128) * 1.6 + 128)))
    return round((255 - light if negative else light) * (GREY_LEVELS - 1) / 255) * _GREY_STEP


def band_colour(style: str, negative: bool = False) -> str:
    """The colour a card fills the frame's empty room with, spelled as Tk wants it.

    A grey card flattens the room with the rest of the picture, so the preview asks
    `_grey_level` where that colour ends up rather than using the palette's own.
    """
    band = _palette(style)["band"]
    return "#%02x%02x%02x" % _rgb(_grey_level(band, negative) if style == "bw" else band)


def _grey_chain(negative: bool = False) -> str:
    """Flatten a picture to the sixteen greys the Lunii keeps.

    The contrast is pushed before the levels, which is how the published packs
    read: mostly light greys, black where the drawing is, and the blur keeps large
    areas flat instead of dithered. A negative swaps light and dark first, so the
    levels still land on the same sixteen.
    """
    steps = f"trunc((val*{GREY_LEVELS - 1}+255/2)/255)*{_GREY_STEP}"
    return (
        f"format=gray,eq=contrast=1.6,gblur=sigma=1{',negate' if negative else ''}"
        f",lutyuv=y='{steps}',format=rgb24"
    )


def crop_view(
    mode: str = "center",
    zoom: float = 1.0,
    focus: Sequence[float] | None = None,
    aspect: float = 1.0,
    fit: str = "crop",
) -> dict:
    """The one picture of the crop: a band, a place, an enlargement, a shape.

    `focus` overrides the band as soon as the frame is moved, which is what the
    web page's drag does; `zoom` enlarges the cover under a frame that stays put,
    and goes below 1 to show the whole cover with bands; `fit` says whether the
    frame's fill is reached by one scale or by two; `aspect` tilts the horizontal
    one against the vertical.
    """
    return {
        "crop": mode,
        "zoom": clamp_zoom(zoom),
        "focus": [clamp_focus(v) for v in focus] if focus else None,
        "aspect": clamp_aspect(aspect),
        "fit": fit,
    }


def _scale_chain(
    width: int, height: int, zoom: float = 1.0, aspect: float = 1.0, fit: str = "crop", growth: float = 1.0
) -> str:
    """Scale the cover for `size`.

    Zoom 0 fits the whole cover inside the frame, zoom 1 fills the frame, and past
    1 the cover grows further and the frame crops it. Between 0 and 1 the scale
    moves geometrically from the fit to the fill, so the slider's ends land on the
    two things a listener can see.

    `fit` is what zoom 1 reaches. `crop` reaches it with one scale for both axes,
    the larger of the two the frame needs, and the frame cuts back what hangs over.
    `stretch` reaches it with the scale each axis needs, so the picture lands exactly
    on the frame and nothing is cut.

    `aspect` multiplies the horizontal scale only: above 1 the picture is wider than
    the frame and the frame cuts its sides away, below 1 it is narrower and the frame's
    band fills the room left at the sides.

    `growth` is the one scale `keep` does take: the ratio between the screen a story
    drew its picture for and the screen it is being drawn on, so a small illustration
    keeps the share of the screen the story gave it. 1 leaves it at the size it was
    made at, which is what a picture of unknown origin gets.

    `ceil` to an even number so the scaled cover always reaches the frame, which
    `crop` cannot place outside itself. The quotes matter: the filter graph would
    read max()'s comma as the end of the scale filter.
    """
    whole = f"min({width}/iw,{height}/ih)"
    zoom = clamp_zoom(zoom)
    # The geometric step from the fit to the fill is only taken up to zoom 1; past it
    # the cover simply grows by the zoom again.
    grow = f"max(1,{zoom})"
    step = f"min({zoom},1)"
    if fit == "keep":
        # Neither the fit nor the fill is taken: the picture is drawn at its own size
        # grown by `growth`, and the pad below fills the room the screen leaves around
        # it. `FIT_MODES` does not list this one — it is what a picture smaller than the
        # screen it is drawn onto gets, not a frame anyone can set.
        kept = f"{growth:.6g}" if growth != 1.0 else "1"
        factors = [kept, kept]
    elif fit == "stretch":
        fills = (f"{width}/iw", f"{height}/ih")
        factors = [f"({whole})*(pow(({fill})/({whole}),{step}))*{grow}" for fill in fills]
    else:
        fill = f"max({width}/iw,{height}/ih)"
        factors = [f"({whole})*(pow(({fill})/({whole}),{step}))*{grow}" for fill in (fill, fill)]
    tilt = f"*{clamp_aspect(aspect)}" if clamp_aspect(aspect) != 1.0 else ""
    factors[0] += tilt
    return f"scale=w='ceil(iw*{factors[0]}/2)*2':h='ceil(ih*{factors[1]}/2)*2'"


def _contrast(value: float) -> str:
    """A filter that pulls the picture's lights and shadows further apart."""
    return f",eq=contrast={min(max(float(value), 0.5), 2.0):.3f}" if value != 1.0 else ""


def _luminosity(value: float) -> str:
    """A filter that lifts the whole picture up or brings it down."""
    return f",eq=brightness={min(max(float(value), 0.5), 1.5) - 1.0:.3f}" if value != 1.0 else ""


def _crop(
    ffmpeg: str,
    source: Path,
    size: tuple[int, int],
    dest: Path,
    mode: str = "center",
    view: dict | None = None,
    band: tuple[int, int, int] = BAND,
    contrast: float = 1.0,
    luminosity: float = 1.0,
) -> None:
    width, height = size
    seen = view or {}
    zoom = clamp_zoom(seen.get("zoom", 1.0))
    # A picture kept at its own size leaves nothing for the frame to cut, so the frame
    # stays in the middle of the room around it whatever band was asked for.
    focus = (0.5, 0.5) if seen.get("fit") == "keep" else seen.get("focus") or CROP_FOCUS[mode]
    # A cover smaller than the frame leaves room around it, which takes the card's
    # own band colour rather than black: it belongs to the card, not to the photo.
    # The frame sits at `focus` of the room the enlarged cover leaves around it.
    chain = (
        f"{_scale_chain(width, height, zoom, seen.get('aspect', 1.0), seen.get('fit', 'crop'), seen.get('scale', 1.0))},"
        f"pad='max(iw,{width})':'max(ih,{height})':(ow-iw)/2:(oh-ih)/2:color={_hex(band)},"
        f"crop={width}:{height}:(iw-{width})*{focus[0]}:(ih-{height})*{focus[1]}"
        f"{_contrast(contrast)}{_luminosity(luminosity)}"
    )
    _run(
        [ffmpeg, "-y", "-i", str(source), "-vf", chain, "-frames:v", "1", str(dest)],
        f"could not crop {source.name} to {width}x{height}",
    )


def crop_picture(
    source: Path,
    dest: Path,
    size: tuple[int, int],
    crop: str = "center",
    zoom: float = 1.0,
    focus: Sequence[float] | None = None,
    contrast: float = 1.0,
    luminosity: float = 1.0,
    aspect: float = 1.0,
    fit: str = "crop",
) -> Path:
    """Write the part of `source` the crop frame keeps, at `size`.

    This is the picture the window's preview shows, and the one the cover models are
    handed: the crop and the zoom are the user's choice, and nothing downstream is
    allowed to second-guess them.
    """
    _crop(
        require_ffmpeg(),
        source,
        size,
        dest,
        crop,
        crop_view(crop, zoom, focus, aspect, fit),
        contrast=contrast,
        luminosity=luminosity,
    )
    return dest


def _flatten(ffmpeg: str, png: Path, negative: bool = False) -> None:
    """Reduce one finished picture in place, so it holds no grey the screen lacks."""
    flat = png.with_suffix(".flat.png")
    _run(
        [ffmpeg, "-y", "-i", str(png), "-vf", _grey_chain(negative), "-frames:v", "1", str(flat)],
        f"could not flatten {png.name} to {GREY_LEVELS} greys",
    )
    flat.replace(png)


PREVIEW_SIZE = (160, 120)


def preview_size(player: str, width: int = PREVIEW_SIZE[0]) -> tuple[int, int]:
    """The crop preview, at the ratio of the player chosen."""
    scene, _ = screen(player)
    return width, round(width * scene[1] / scene[0])


def cover_fit(
    source: Path,
    size: tuple[int, int],
    zoom: float = 1.0,
    style: str = "colour",
    negative: bool = False,
    contrast: float = 1.0,
    luminosity: float = 1.0,
    aspect: float = 1.0,
    fit: str = "crop",
) -> tuple[bytes, tuple[int, int]]:
    """The cover scaled to fill `size` and enlarged by `zoom`, and the picture's size.

    The crop frame sits on this picture and shows only what falls inside it, which
    is what the web page's canvas does; a desktop Canvas does the same with one
    image item. The picture is drawn once per zoom, so dragging stays instant.

    `style` is the screen the preview is being read against: a grey one gets the
    cover already flattened, so what the frame shows is what that card will carry.
    """
    ffmpeg = require_ffmpeg()
    chain = (
        _scale_chain(*size, clamp_zoom(zoom), clamp_aspect(aspect), fit)
        + _contrast(contrast)
        + _luminosity(luminosity)
    )
    if style == "bw":
        chain += f",{_grey_chain(negative)}"
    with tempfile.TemporaryDirectory(prefix="daisy2telmi-") as tmp:
        out = Path(tmp) / "fit.png"
        _run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(source),
                "-vf",
                chain,
                "-frames:v",
                "1",
                str(out),
            ],
            f"could not read {source.name}",
        )
        png = out.read_bytes()
    return png, _png_size(png)


def _png_size(png: bytes) -> tuple[int, int]:
    """The width and height a PNG holds: its header sits at a fixed offset."""
    return struct.unpack(">II", png[16:24])


def _picture_size(path: Path) -> tuple[int, int]:
    """The width and height a picture file was drawn at, without reading the picture.

    A picture that will not decode is said as an image failure: the run falls back to
    drawing without it rather than dying on a header it never got to read.
    """
    try:
        with Image.open(path) as picture:
            return picture.size
    except OSError as exc:
        raise ImageError(f"could not read {path.name}: {exc}") from exc


def lif_png(source: Path, scratch: Path, name: str) -> Path:
    """A `.lif` as a PNG, which is the only one of these ffmpeg can open.

    A `.lif`'s empty pixels are transparent, and the Flam draws them over the black it
    draws every picture on. The store's own pictures hold a near-white colour under that
    transparency, so a player that flattens it shows a white field where the store drew
    none: the picture is laid over black first, the way the Flam shows it.
    """
    if source.suffix.lower() != ".lif":
        return source
    try:
        picture = decode_lif(source.read_bytes())
    except LifError as exc:
        raise ImageError(f"could not read {source.name}: {exc}") from exc
    out = scratch / f"{name}.png"
    on_black(picture).save(out, "PNG")
    return out


def _story_growth(size: tuple[int, int], own: tuple[int, int] | None, target: tuple[int, int]) -> float:
    """How much a story's own small picture is grown on `target`.

    The story drew the picture at `size` on a screen of `own`. The ratio between that
    screen and this one is how big the same picture is here, so it takes the same share
    of the screen the story gave it. It is never shrunk below the size it was made at,
    nor grown past the screen it is drawn onto; a picture whose story's screen is
    unknown stays the size it was made at.
    """
    if own is None:
        return 1.0
    growth = min(target[0] / own[0], target[1] / own[1])
    return max(1.0, min(growth, target[0] / size[0], target[1] / size[1]))


def write_cover(
    source: Path | None,
    out_dir: Path,
    labels: Sequence[str],
    texts: Sequence[str],
    crop: str = "center",
    style: str = "colour",
    scene: tuple[int, int] = IMAGE_SIZE,
    cover_size: tuple[int, int] = COVER_SIZE,
    view: dict | None = None,
    negative: bool = False,
    contrast: float = 1.0,
    luminosity: float = 1.0,
    titles: Sequence[str] = (),
    number_at: str = CARD_NUMBER_PLACE,
    title_at: str = CARD_TITLE_PLACE,
    title_big: bool = False,
    grounds: Sequence[Path | None] = (),
    card_grounds: Sequence[Path | None] = (),
    own_pictures: bool = False,
    own_screen: tuple[int, int] | None = None,
    neighbours: Sequence[Sequence[str]] = (),
    cards: bool | Sequence[bool] = True,
) -> None:
    """`title.png`, `cover.png`, `images/play.png` and one card per part, all from `source`.

    `style` is the screen the pack is drawn for: `bw` flattens the picture to the
    sixteen Lunii greys and turns the card inside out, white ground and black ink.
    `negative` swaps light and dark once the card is whole, which reads as the
    negative of an old film. `scene` and `cover_size` are that player's own sizes.

    Every card shows the cover across the whole screen, with the number and the
    opening words laid over it. `titles` is one title per card, laid at its own
    place: `number_at` and `title_at` are two of the nine places a card's lettering
    can sit at. A colour card of a photograph weighs far more than a grey one of
    the same cover: the greys flatten into a few palette entries and a photograph
    does not, and a book cut to the sentence level is where that shows.

    `grounds` is one picture per card, for a story that carries a picture of its own
    for each part: that card is drawn over its own picture, cropped to the same size
    the same way. `source` still gives the title image and the cover, and a card with
    no picture of its own falls back to it. Such a part gets its picture a second time,
    unlettered, as `images/s<k>.png` — the one its own stage shows while it plays.

    `card_grounds` is one picture per card for a story that draws its chapter cards over
    a picture of their own, which is not the one their parts play over: the card is
    lettered over `card_grounds`, the part over `grounds`. A card with no picture there
    falls back to its part's. Such a card is drawn as a wheel of the story's chapter
    names instead - the chosen chapter across the middle, the chapters before and after it
    lettered past it in grey, its key in the bottom corner - because a story that draws a
    key for each of its chapters is a story the listener picks a chapter out of.

    `own_pictures` says `source` is one of the pack's own, which fills the screen it is
    drawn onto as every picture the pack carries does.

    `own_screen` is the screen the story drew its own pictures for. A picture smaller
    than that, and smaller than this screen, is grown by the ratio between the two, so it
    takes the same share of our screen as the story gave it on its own.

    `neighbours` is one pair per card - the name of the chapter the story numbers before
    this one and the name of the one it numbers after - for a wheel card to letter them
    beside its own. They come from the story, because the chapters a story numbers beside
    one another are not the parts that sit either side of its card. A card is drawn as a
    wheel only where they were supplied and the card has a name of its own: a story that
    gave its chapters no keys keeps its cover cards.

    `cards` is false for a story whose parts lead onto each other: no stage of it shows
    a card, so none is drawn, and a part that brought no picture of its own is left with
    none. It is one answer per part for a story that shows a card before some of its parts
    and runs straight through the rest. The cover, the title image and the grounds the
    `s<k>.png` pictures are cut from are drawn whatever the answer.
    """
    ffmpeg = require_ffmpeg()
    images = out_dir / "images"
    images.mkdir(parents=True, exist_ok=True)
    # The band is painted before the flattening, so a negative card inverts it with
    # the rest of the picture: asking for the inverted colour here would flip it twice.
    band = _palette(style)["band"]

    own = [grounds[index] if index < len(grounds) else None for index in range(len(labels))]
    card_own = [
        card_grounds[index] if index < len(card_grounds) and card_grounds[index] is not None else own[index]
        for index in range(len(labels))
    ]
    front = source or next((path for path in own if path is not None), None)
    if front is None:
        raise ImageError("no picture to draw the cards from")

    with tempfile.TemporaryDirectory(prefix="daisy2telmi-") as tmp:
        scratch = Path(tmp)
        base = scratch / "base.png"
        square = scratch / "square.png"
        card_base = scratch / "card.png"
        front = lif_png(front, scratch, "front")

        def framed(path: Path, size: tuple[int, int], own: bool) -> dict | None:
            """`view`, with the fill the picture's own origin asks for.

            A picture the pack carries fills the screen it is drawn onto; a picture the
            user chose keeps the frame they set, unless it is another player's own scene,
            which fills it too. With no frame to carry the answer, a fill is asked for on
            its own, and nothing is said when the crop was the answer anyway.
            """
            try:
                fit = picture_fit(path, size, own)
            except ImageError:
                # A picture with no readable header has no shape to be fitted, and the
                # crop below reports it the way it reports any picture ffmpeg cannot read.
                return view
            if view is None:
                return None if fit == "crop" else {"fit": fit}
            return view if fit == view.get("fit", "crop") else {**view, "fit": fit}

        def ground_frame(path: Path) -> tuple[dict | None, tuple[int, int, int]]:
            """`view` and the field colour for one part's own picture.

            A picture that is none of the players' screen sizes, and smaller than the
            screen it is drawn onto, keeps its own size on black: growing a small
            illustration to fill a screen blurs it, and the story drew it small on a black
            screen, so the room it left is black too. It is grown only by `own_screen`,
            which is how big the story drew it on its own screen. A picture that is
            another player's screen is still grown to fill this one, the way `picture_fit`
            says.
            """
            view = framed(path, scene, True)
            try:
                size = _picture_size(path)
            except ImageError:
                return view, band
            if size not in SCENE_SIZES and size[0] < scene[0] and size[1] < scene[1]:
                growth = _story_growth(size, own_screen, scene)
                return {**(view or {}), "fit": "keep", "scale": growth}, (0, 0, 0)
            return view, band

        # The cover the pack carries is one of its own pictures, and so is the first
        # part's when the pack gave no cover of its own.
        own_front = own_pictures or source is None
        _crop(ffmpeg, front, scene, base, crop, framed(front, scene, own_front), band, contrast, luminosity)
        _crop(ffmpeg, front, cover_size, square, crop, framed(front, cover_size, own_front), band, contrast, luminosity)
        # The whole cover behind the lettering. A grey card is flattened with the
        # lettering, once: flattening twice would push every grey up a level.
        shutil.copyfile(base, card_base)
        cut: dict[Path, Path] = {}
        held: dict[Path, Image.Image] = {}

        def ground_of(path: Path) -> Image.Image:
            # A chapter-level book lays the same cover under hundreds of cards. Decoding
            # it again for each one is most of what a run spends on its pictures.
            picture = held.get(path)
            if picture is None:
                picture = Image.open(path).convert("RGBA")
                picture.load()
                held[path] = picture
            return picture

        named = list(titles) + [""] * len(labels)
        carded = [cards] * len(labels) if isinstance(cards, bool) else list(cards)
        margin = _layout(scene[0])[0]
        keys: dict[Path, Image.Image] = {}

        def key_of(path: Path) -> Image.Image:
            """One chapter's own key, at the size our screen draws it at, on its own.

            It is not cropped into the screen the way a part's picture is: a wheel card
            keeps its corner to the key and the rest of the screen to the names.
            """
            found = keys.get(path)
            if found is None:
                picture = Image.open(lif_png(path, scratch, f"key{len(keys)}")).convert("RGBA")
                growth = _story_growth(picture.size, own_screen, scene)
                found = picture.resize(
                    (max(1, round(picture.width * growth)), max(1, round(picture.height * growth))),
                    Image.LANCZOS,
                )
                keys[path] = found
            return found

        def cut_to(path: Path) -> Path:
            """One picture at the screen's size, cut once however often it is used."""
            ground = cut.get(path)
            if ground is None:
                picture = lif_png(path, scratch, f"lif{len(cut)}")
                ground = scratch / f"ground{len(cut)}.png"
                fit, ink = ground_frame(picture)
                _crop(ffmpeg, picture, scene, ground, crop, fit, ink, contrast, luminosity)
                cut[path] = ground
            return ground

        for index, (label, text) in enumerate(zip(labels, texts)):
            ground = card_base if own[index] is None else cut_to(own[index])
            if carded[index]:
                listed = index < len(neighbours)
                previous, following = neighbours[index] if listed else ("", "")
                names = (previous, named[index], following)
                if listed and names[1]:
                    # A chapter the story numbered is a chapter of a story the listener
                    # picks a chapter out of: the card becomes that list. Only a story that
                    # asked for the list gets it - a card with no name of its own, or a
                    # story that gave its chapters no keys, is lettered the usual way.
                    card = Image.new("RGBA", scene, (0, 0, 0, 255))
                    key = key_of(card_own[index])
                    card.paste(key, (scene[0] - margin - key.width, scene[1] - margin - key.height), key)
                    lettering = _wheel_lettering(label, names, *scene, style, number_at)
                else:
                    card = ground_of(card_base if card_own[index] is None else cut_to(card_own[index]))
                    lettering = card_layer(
                        label,
                        text,
                        *scene,
                        style=style,
                        title=named[index],
                        number_at=number_at,
                        title_at=title_at,
                        title_big=title_big,
                    )
                Image.alpha_composite(card, lettering).convert("RGB").save(
                    images / f"m{index}.png", "PNG", optimize=True
                )
            if own[index] is not None:
                shutil.copyfile(ground, images / f"s{index}.png")
            if style == "bw":
                # Flattened last, once the compositing is done, so a card cannot
                # pick up a grey the screen lacks where two layers meet.
                if carded[index]:
                    _flatten(ffmpeg, images / f"m{index}.png", negative)
                if own[index] is not None:
                    _flatten(ffmpeg, images / f"s{index}.png", negative)
        if style == "bw":
            _flatten(ffmpeg, base, negative)
            _flatten(ffmpeg, square, negative)

        shutil.copyfile(base, out_dir / TITLE_IMAGE)
        shutil.copyfile(square, out_dir / COVER_IMAGE)
        # The same cover, unlettered, where a chapter stage can reach it: while a
        # chapter plays, the screen shows this rather than the card it was read from.
        shutil.copyfile(base, images / PLAY_IMAGE)
