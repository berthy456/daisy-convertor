"""The drawn scene images: the card labels, the cards, and the cover pass."""

from __future__ import annotations

import io
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from daisy2telmi import audio, images, lif
from daisy2telmi.cli import CAPTION_FORMATS, CARD_FORMATS
from daisy2telmi.i18n import LANGUAGES

NO_FFMPEG = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def png_header(data: bytes) -> tuple[int, int, int]:
    width, height, depth, colour = struct.unpack(">IIBB", data[16:26])
    assert depth == 8
    return width, height, colour


def test_the_typeface_can_write_every_card_word_it_claims() -> None:
    for code, language in LANGUAGES.items():
        drawn = images.card_label(code, 3, 12)
        assert images._letterable(images._script(drawn), drawn) == drawn, (code, drawn)


def test_the_card_word_is_written_in_the_story_language() -> None:
    assert images.card_label("en", 2, 23) == "CHAPTER 2/23"
    assert images.card_label("fr", 2, 23) == "CHAPITRE 2/23"
    assert images.card_label("tr", 2, 23) == "BÖLÜM 2/23"
    assert images.card_label("nl", 9, 9) == "HOOFDSTUK 9/9"


def test_a_card_can_leave_the_total_out() -> None:
    assert images.card_label("en", 2, 23, show_total=False) == "CHAPTER 2"
    assert images.card_label("en", 2, 23, word=False, show_total=False) == "2"
    assert images.card_label("zh", 4, 23, show_total=False) == "章 4"


def test_a_card_letters_its_word_in_the_storys_own_script() -> None:
    assert images.card_label("zh", 4, 23) == "章 4/23"
    assert images.card_label("ar", 4, 23) == "الفصل 4/23"


def test_a_line_is_lettered_with_the_typeface_that_can_write_it() -> None:
    assert images._script("4/23") == "latin", "digits keep the typeface they always had"
    assert images._script("الفصل 4/23") == "arabic"
    assert images._script("章 4/23") == "chinese"
    assert images._script("狐は女の子を見て") == "chinese", "the Chinese typeface carries Japanese kana too"
    assert images._script("狼少女 the invisible dog") == "chinese", "one typeface writes the whole mixed line"
    assert images._letterable("latin", "الفصل") == "     ", "Arimo has no Arabic letters"


def test_the_card_layer_is_white_ink_on_a_transparent_canvas() -> None:
    width, height, colour = png_header(images.card_layer_png("2/6", "the second of six parts"))
    assert colour == 6, "RGBA, so ffmpeg can overlay it"
    assert (width, height) == images.IMAGE_SIZE


WORDS = "the second of six parts, and the words keep going past the line and on past the next one too, and past that"


def test_a_card_shows_the_opening_words_in_three_lines() -> None:
    lines = images.card_words(WORDS)
    assert len(lines) == images.CARD_LINES
    assert lines[0].startswith("the second"), "the words keep the case they were written in"
    room = images.IMAGE_SIZE[0] - 2 * images._layout(images.IMAGE_SIZE[0])[0]
    font = images._card_typeface(images.IMAGE_SIZE[1])
    assert all(font.getlength(line) <= room for line in lines)
    assert images.card_words("one two") == ["one two"]


def test_a_card_stops_at_its_twentieth_word() -> None:
    """A card is a place marker, not the page."""
    lines = images.card_words(" ".join(f"w{number}" for number in range(40)))
    assert " ".join(lines).split()[-1] == f"w{images.CARD_WORDS - 1}"


def test_words_no_typeface_carries_leave_the_card_without_lines() -> None:
    assert images.card_words("이야기, 내가 어렸을 때에") == []
    assert images.card_words("") == []


def test_each_player_draws_at_its_own_screen() -> None:
    assert images.screen("telmi") == ((640, 480), (512, 512))
    assert images.screen("lunii") == ((320, 240), (320, 240))
    assert images.screen("flam") == ((320, 212), (104, 136))
    assert set(images.SCREENS) == set(CARD_FORMATS)


def test_a_smaller_card_shrinks_everything_around_it() -> None:
    """The margin and the height the cover keeps to itself scale with the screen."""
    assert images._layout(640) == (24, 120)
    assert images._layout(320) == (12, 60)


def test_a_smaller_card_stops_earlier_in_the_same_sentence() -> None:
    sentence = "the second of six parts, and the words keep going past the line"
    small = images.card_words(sentence, 320, 240)
    big = images.card_words(sentence)
    assert small[0].split() == big[0].split()[: len(small[0].split())]


def test_the_lettering_of_every_card_stays_inside_its_screen() -> None:
    for player, (scene, _) in images.SCREENS.items():
        margin, cover_top = images._layout(scene[0])
        font = images._card_typeface(scene[1])
        lines = images.card_words("the second of six parts, and the words keep going", scene[0], scene[1])
        pitch = round(font.size * images.CARD_WORD_PITCH)
        bottom = margin + cover_top + margin + (len(lines) - 1) * pitch + sum(font.getmetrics())
        assert bottom <= scene[1], player
        number = images._typeface(round(scene[1] / images.CARD_NUMBER_SIZE))
        assert margin + number.getlength("213/213") <= scene[0], player


CAPTION = "you will need to assess the unique set of potential hazards in your area and prepare for them accordingly"


def test_a_caption_is_lettered_at_the_largest_size_the_screen_holds() -> None:
    size, lines = images._caption_fit(CAPTION, 640, 480)
    margin = images._layout(640)[0]
    font = images._typeface(size)
    assert len(lines) > 1
    assert all(font.getlength(line) <= 640 - 2 * margin for line in lines)
    assert images._block(lines, font) <= 480 - 2 * margin
    # A shorter sentence of the same words is drawn bigger, not in more lines.
    bigger, fewer = images._caption_fit("prepare for one", 640, 480)
    assert bigger > size
    assert len(fewer) < len(lines)


def test_a_caption_keeps_every_word_of_the_sentence() -> None:
    assert " ".join(images.caption_lines(CAPTION, 320, 212)) == CAPTION


def test_a_caption_is_written_in_the_words_the_book_used() -> None:
    """A card's grid font has no lower case and no accents; a sentence is read at a
    size where that is not enough, so it keeps both."""
    lines = images.caption_lines("Elle ouvrit la porte et découvrit une salle immense.", 320, 212)
    assert " ".join(lines) == "Elle ouvrit la porte et découvrit une salle immense."
    assert any(character.islower() for line in lines for character in line)


def test_a_caption_in_capitals_is_measured_on_the_words_as_they_are_lettered() -> None:
    """Capitals are wider than lower case, so the size the screen holds is found on the
    words as they will be drawn - not on the words as the book wrote them."""
    size, lines = images._caption_fit(CAPTION, 640, 480)
    capitals, capital_lines = images._caption_fit(CAPTION, 640, 480, True)
    assert " ".join(capital_lines) == CAPTION.upper()
    assert all(line == line.upper() for line in capital_lines)
    assert capitals < size, "the same sentence in capitals is lettered smaller, not wider"
    assert len(capital_lines) > len(lines)


def test_a_language_with_no_capitals_is_lettered_as_it_always_was() -> None:
    """Arabic and Chinese have no case to switch on: asking for capitals changes nothing
    about their words, and nothing about their size."""
    for sentence in ("الفصل الثاني من الكتاب", "这是第二章，文字会继续下去"):
        assert images.caption_lines(sentence, 640, 480, True) == images.caption_lines(sentence, 640, 480)


def test_a_sentence_broken_across_two_lines_of_its_page_is_one_caption() -> None:
    """The text a pack carries keeps the line breaks of the page it was written on,
    and the font renderer refuses to lay one out at all."""
    broken = "you will need to\nassess the unique set of\r\npotential hazards"
    whole = "you will need to assess the unique set of potential hazards"
    assert " ".join(images.caption_lines(broken, 320, 212)) == whole


def test_the_caption_font_letters_every_language_the_app_offers() -> None:
    for text in ("é è à ç œ « ’ —", "ü ö ß ñ ¿ ¡", "ş ı ğ ç", "0123456789"):
        assert images._letterable("latin", text) == text, text
    for text in ("الفصل الثاني من الكتاب", "这是第二章，文字会继续下去"):
        assert images._letterable(images._script(text), text) == text, text


def test_a_sentence_too_long_for_the_screen_keeps_the_lines_it_has_room_for() -> None:
    lines = images.caption_lines("you can prepare for one by making a first aid kit. " * 40, 320, 212)
    assert lines
    font = images._typeface(images.CAPTION_MIN_SIZE)
    assert images._block(lines, font) <= 212 - 2 * images._layout(320)[0]


def test_a_sentence_no_typeface_can_write_gets_no_caption() -> None:
    assert images.caption_lines("이야기, 내가 어렸을 때에", 640, 480) == []
    assert images.caption_lines("", 640, 480) == []


def test_the_wrap_cuts_a_word_wider_than_the_line() -> None:
    font = images._typeface(20)
    lines = images._wrap("antidisestablishmentarianism", font, 60)
    assert "".join(lines) == "antidisestablishmentarianism"
    assert len(lines) > 1
    assert all(font.getlength(line) <= 60 for line in lines)


def test_the_caption_picture_is_the_screen_it_shows_the_sentence_on() -> None:
    width, height, colour = png_header(images.caption_png("you can prepare for one", 640, 480))
    assert (width, height) == (640, 480)
    assert colour == 2, "the words sit on their own ground, not over the cover"


def test_a_caption_fits_the_screen_of_every_machine_that_gets_one() -> None:
    for player in CAPTION_FORMATS:
        scene, _ = images.screen(player)
        size, lines = images._caption_fit(CAPTION, *scene)
        assert lines, player
        assert images._block(lines, images._typeface(size)) <= scene[1] - 2 * images._layout(scene[0])[0], player


def test_the_lines_of_a_small_caption_stay_apart() -> None:
    """Big lettering has its own height of air under it; small lettering gets a floor,
    or a tall sentence reads as one solid block of words."""
    big, small = images._typeface(64), images._typeface(10)
    assert images.line_pitch(big) == sum(big.getmetrics()) + 8
    assert images.line_pitch(small) == sum(small.getmetrics()) + images.CAPTION_LINE_GAP


def test_the_caption_picture_is_the_words_on_the_card_ground() -> None:
    """A caption is the sentence on the card's own ground: no cover, no number."""
    ground = images._rgb(images._palette("colour")["background"])
    ink = images._rgb(images._palette("colour")["ink"])
    drawn = Image.open(io.BytesIO(images.caption_png("prepare for one", 640, 480)))
    assert drawn.mode == "RGB"
    assert {colour for _, colour in drawn.getcolors(maxcolors=100000)} == {ground, ink}

    blank = Image.open(io.BytesIO(images.caption_png("이야기", 640, 480)))
    assert blank.getcolors(maxcolors=100000) == [(640 * 480, ground)]

    for sentence in ("الفصل الثاني من الكتاب", "这是第二章，文字会继续下去"):
        lettered = Image.open(io.BytesIO(images.caption_png(sentence, 640, 480)))
        assert {colour for _, colour in lettered.getcolors(maxcolors=100000)} == {ground, ink}, sentence


def test_the_caption_picture_letters_the_capitals_when_they_are_asked_for() -> None:
    """The flag has to reach the drawing, not only the measuring: the same sentence is a
    different picture when its capitals were asked for."""
    plain = images.caption_png(CAPTION, 640, 480)
    capitals = images.caption_png(CAPTION, 640, 480, upper=True)
    assert plain != capitals
    assert images.caption_png(CAPTION, 640, 480, upper=False) == plain


def test_a_caption_picture_is_light_enough_for_a_thousand_of_them() -> None:
    """A book cut at sentences writes one picture per sentence, and the machine
    carries every one of them beside the audio."""
    for player in CAPTION_FORMATS:
        scene, _ = images.screen(player)
        assert len(images.caption_png(CAPTION, *scene)) < 20_000, player


def test_the_card_typefaces_travel_inside_the_package() -> None:
    """The cards and the sentence pictures are drawn with them, and a binary that lost
    one would letter its cards in the wrong script."""
    for script, name in images.FONTS.items():
        head = (images.ASSETS / name).read_bytes()[:4]
        assert head in (b"\x00\x01\x00\x00", b"true", b"ttcf", b"OTTO"), (script, name)
        licence = images.ASSETS / f"{Path(name).stem}-OFL.txt"
        assert "SIL Open Font License" in licence.read_text(encoding="utf-8"), name
    assert set(images.FONTS) == set(images.SCRIPTS)


def test_the_crop_preview_keeps_the_players_ratio() -> None:
    assert images.preview_size("telmi") == (160, 120)
    assert images.preview_size("lunii") == (160, 120)
    assert images.preview_size("flam") == (160, 106)


def test_a_part_below_chapter_level_is_numbered_without_a_word() -> None:
    assert images.card_label("fr", 7, 213, word=False) == "7/213"


def test_a_card_writes_its_chapter_title_as_a_line_of_its_own() -> None:
    assert images.card_label("en", 3, 12) == "CHAPTER 3/12"
    assert images.card_title("The invisible dog") == "THE INVISIBLE DOG"


def test_a_title_the_card_has_no_room_for_is_left_off() -> None:
    assert images.card_title("the invisible dog " * 14) == ""


def test_a_chapter_name_asked_for_big_is_lettered_twice_as_tall() -> None:
    """The size option doubles the name's lettering, and a name that no longer fits
    twice is shrunk to fit rather than left off the card."""

    def lettered(big: bool) -> tuple[list[int], tuple[int, int]]:
        layer = _layer(
            images.card_layer_png(
                "", "", 640, 480, title="THE WOLF", number_at="bottom_right", title_at="top_left", title_big=big
            )
        )
        ink = _ink(layer, (255, 255, 255))
        return _rows(ink), _span(ink)

    small, small_at = lettered(False)
    big, big_at = lettered(True)
    assert len(big) > len(small) * 1.5, "the name stands twice as tall as it did"
    assert big_at[0] == small_at[0], "and it starts at the line it was placed at"
    assert big[-1] > small[-1] and big_at[1] > small_at[1], "growing down the card and across it"

    named = " ".join(["chapter one and the wolf"] * 3)
    assert images.card_title(named, images.IMAGE_SIZE, True) == images.card_title(named, images.IMAGE_SIZE), (
        "a name the card could letter at the small size is lettered when asked for big too"
    )
    assert images.card_title("the invisible dog " * 14, images.IMAGE_SIZE, True) == "", "too long either way"


def test_a_title_needs_letters_the_card_can_draw() -> None:
    assert images.card_title("") == ""
    assert images.card_title("the wolf 3") == "THE WOLF 3"
    assert images.card_title("이야기") == "", "no typeface the card carries writes Hangul"
    assert images.card_title("狼少女") == "狼少女"
    assert images.card_title("الذئب الخفي") == "الذئب الخفي"


def test_a_card_inks_its_arabic_and_chinese_lettering() -> None:
    """A card of a story written in another script is drawn with its own typeface:
    its word and its title add ink of their own, over the number's."""
    ground = images._rgb(images._palette("colour")["background"])

    def ink(label: str, title: str) -> int:
        card = Image.open(io.BytesIO(images.card_png(label, "", *images.IMAGE_SIZE, title=title)))
        return sum(count for count, colour in card.getcolors(maxcolors=100000) if colour != ground)

    for label, title in (("الفصل 1/6", "الذئب الخفي"), ("章 1/6", "狼少女")):
        whole = ink(label, title)
        assert whole > ink("1/6", title), (label, "the word is lettered, not left out")
        assert whole > ink(label, ""), (label, "the title is lettered too")


def test_the_two_card_lines_take_two_different_places() -> None:
    assert images.card_places("bottom_left", "top_right") == ("bottom_left", "top_right")
    # Two lines cannot letter on top of each other: the title moves on to the next place.
    assert images.card_places("top_right", "top_right") == ("top_right", "top_left")
    assert images.card_places("top_left", "top_left") == ("top_left", "top_centre")


def test_two_lines_on_one_band_keep_their_own_room() -> None:
    number = _ink(_layer(images.card_layer_png("3/12", "", 640, 480, number_at="top_centre")), (255, 255, 255))
    held = {x for x, _ in number}
    shared = _ink(
        _layer(
            images.card_layer_png(
                "3/12", "", 640, 480, title="THE INVISIBLE DOG", number_at="top_centre", title_at="top_left"
            )
        ),
        (255, 255, 255),
    )
    title = [x for x, _ in shared if x not in held]
    assert title, "the title is lettered"
    assert max(title) < min(held), "and it stops where the number begins"


def test_a_band_with_no_room_left_letters_no_title() -> None:
    full = _layer(
        images.card_layer_png(
            "3/12", "", 320, 240, title="THE INVISIBLE DOG OF THE UNKNOWN LANDS", number_at="top_centre", title_at="top_left"
        )
    )
    only = _layer(images.card_layer_png("3/12", "", 320, 240, number_at="top_centre"))
    assert _ink(full, (255, 255, 255)) == _ink(only, (255, 255, 255)), "the title is left off, not drawn over the number"


def test_a_card_letters_its_number_where_it_is_told() -> None:
    corners = [
        _span(_ink(_layer(images.card_layer_png("3/12", "", 640, 480, number_at=place)), (255, 255, 255)))
        for place in ("top_left", "bottom_right")
    ]
    assert corners[0][1] < 640 // 2 < corners[1][0], "the same lettering in both corners means the place was ignored"


def test_the_placeholder_and_the_card_are_the_sizes_telmi_wants() -> None:
    assert png_header(images.placeholder_png())[:2] == (640, 480)
    assert png_header(images.placeholder_png(*images.COVER_SIZE))[:2] == (512, 512)
    assert png_header(images.card_png("7/9"))[:2] == (640, 480)


@NO_FFMPEG
def test_write_cover_crops_the_picture_and_numbers_every_card(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    # A picture with detail in it, so a card's real size shows up.
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=800x600,format=rgb24", "-frames:v", "1", str(source),
        ],
        check=True,
    )
    out = tmp_path / "story"

    images.write_cover(
        source,
        out,
        [images.card_label("en", k + 1, 3) for k in range(3)],
        ["", "", ""],
    )

    assert png_header((out / images.TITLE_IMAGE).read_bytes())[:2] == (640, 480)
    assert png_header((out / images.COVER_IMAGE).read_bytes())[:2] == (512, 512)
    # The cover a chapter plays over stands in `images/` with the cards.
    cards = [f"m{k}.png" for k in range(3)]
    drawn = sorted(p.name for p in (out / "images").glob("*.png"))
    assert drawn == sorted(cards + [images.PLAY_IMAGE])
    for name in drawn:
        assert png_header((out / "images" / name).read_bytes())[:2] == (640, 480)
    # The label is what separates the cards; identical cards mean the overlay failed.
    first = (out / "images/m0.png").read_bytes()
    second = (out / "images/m1.png").read_bytes()
    assert first != second
    # A card is the cover it carries plus its lettering, so it weighs about what the
    # title picture weighs: many times more means something was drawn at the wrong size.
    assert len(first) < 2 * len((out / images.TITLE_IMAGE).read_bytes())


@NO_FFMPEG
def test_write_cover_draws_no_card_when_the_story_has_none(tmp_path: Path) -> None:
    """A branching story names no card picture in its graph; drawing one per part ships
    hundreds of pictures no stage ever shows."""
    source = tmp_path / "source.png"
    ground = tmp_path / "own.png"
    for picture in (source, ground):
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=800x600,format=rgb24", "-frames:v", "1", str(picture),
            ],
            check=True,
        )
    out = tmp_path / "story"

    images.write_cover(
        source,
        out,
        [images.card_label("en", k + 1, 3) for k in range(3)],
        ["", "", ""],
        grounds=[ground, None, None],
        cards=False,
    )

    drawn = sorted(p.name for p in (out / "images").glob("*.png"))
    assert drawn == sorted(["s0.png", images.PLAY_IMAGE]), "the cover and the part's own picture, and no card"
    assert png_header((out / images.TITLE_IMAGE).read_bytes())[:2] == (640, 480)
    assert png_header((out / images.COVER_IMAGE).read_bytes())[:2] == (512, 512)
    assert png_header((out / "images/s0.png").read_bytes())[:2] == (640, 480)


@NO_FFMPEG
def test_write_cover_reports_an_image_ffmpeg_cannot_read(tmp_path: Path) -> None:
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a png")
    with pytest.raises(images.ImageError) as failure:
        images.write_cover(broken, tmp_path / "story", [images.card_label("en", 1, 1)], [""])
    message = str(failure.value)
    assert "could not crop" in message
    assert re.search(r"ffmpeg exited \d+", message), "which binary failed, and with what code"
    assert "Conversion failed" in message, "ffmpeg's own words about the picture"


def _flat(path: Path, colour: tuple[int, int, int], size: tuple[int, int] = (400, 400)) -> Path:
    Image.new("RGB", size, colour).save(path)
    return path


def _average(path: Path) -> tuple[int, int, int]:
    """The colour a whole picture averages to: one pixel, averaged by the resize."""
    return Image.open(path).convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))


def _near(colour: tuple[int, int, int], target: tuple[int, int, int], gap: int = 16) -> bool:
    """One pixel of a picture against the colour it was drawn from: ffmpeg moves it a little."""
    return all(abs(a - b) <= gap for a, b in zip(colour, target))


@NO_FFMPEG
def test_write_cover_draws_each_card_over_the_picture_it_carries(tmp_path: Path) -> None:
    cover = _flat(tmp_path / "cover.png", (200, 200, 200))
    out = tmp_path / "story"

    images.write_cover(
        cover,
        out,
        [images.card_label("en", k + 1, 3) for k in range(3)],
        ["", "", ""],
        grounds=[
            _flat(tmp_path / "red.png", (255, 0, 0), images.IMAGE_SIZE),
            _flat(tmp_path / "blue.png", (0, 0, 255), images.IMAGE_SIZE),
            None,
        ],
    )

    assert _average(out / "images/m0.png")[0] > 150, "the first card is drawn over its own picture"
    assert _average(out / "images/m1.png")[2] > 150, "the second over another picture"
    channels = _average(out / "images/m2.png")
    assert max(channels) - min(channels) < 30, "a card with no picture of its own keeps the cover"
    assert _average(out / images.TITLE_IMAGE) == (200, 200, 200), "the title still comes from the cover"


@NO_FFMPEG
def test_the_cover_kept_from_the_pack_is_drawn_over_the_whole_screen(tmp_path: Path) -> None:
    """The same tall picture, kept or replaced. Kept, it is reshaped onto the Flam screen
    so that nothing of it is lost; named in the user's place, the frame cuts its top band
    and its bottom band away and keeps the middle one."""
    source = _tall_cover(tmp_path)
    labels, words = [images.card_label("en", 1, 1)], [""]

    images.write_cover(source, tmp_path / "kept", labels, words, scene=(320, 212), own_pictures=True)
    kept = Image.open(tmp_path / "kept" / images.TITLE_IMAGE)
    top, bottom = kept.getpixel((0, 0)), kept.getpixel((0, 211))
    assert top[0] > 200 and top[1] < 60, "the band at the top of the story is still on screen"
    assert bottom[2] > 200 and bottom[1] < 60, "and so is the one at the bottom"

    images.write_cover(source, tmp_path / "named", labels, words, scene=(320, 212))
    middle = Image.open(tmp_path / "named" / images.TITLE_IMAGE).getpixel((0, 0))
    assert middle[1] > 200 and middle[0] < 60 and middle[2] < 60, "the crop keeps the middle band alone"


@NO_FFMPEG
def test_a_part_that_carries_its_own_picture_gets_it_unlettered(tmp_path: Path) -> None:
    """The card is the picture with its number laid over it, and the story waits on it.
    The part itself plays over the same picture with nothing laid on it, so the
    illustration is on screen for the whole time it is heard."""
    cover = _flat(tmp_path / "cover.png", (200, 200, 200))
    out = tmp_path / "story"

    images.write_cover(
        cover,
        out,
        [images.card_label("en", k + 1, 2) for k in range(2)],
        ["", ""],
        grounds=[_flat(tmp_path / "red.png", (255, 0, 0), images.IMAGE_SIZE), None],
    )

    own = _average(out / "images/s0.png")
    assert own[0] > 150 and own[1] < 60 and own[2] < 60, "the part plays over its own picture"
    assert (out / "images/s0.png").read_bytes() != (out / "images/m0.png").read_bytes(), "nothing lettered on it"
    assert not (out / "images/s1.png").exists(), "a part with no picture of its own plays over the cover"
    assert _average(out / "images" / images.PLAY_IMAGE) == (200, 200, 200), "the cover is still there for those parts"


@NO_FFMPEG
def test_write_cover_draws_the_title_from_the_first_card_picture(tmp_path: Path) -> None:
    out = tmp_path / "story"

    images.write_cover(
        None, out, [images.card_label("en", 1, 1)], [""], grounds=[_flat(tmp_path / "red.png", (255, 0, 0))]
    )

    assert _average(out / images.TITLE_IMAGE) == (255, 0, 0)


@NO_FFMPEG
def test_write_cover_draws_a_card_over_a_lif_picture(tmp_path: Path) -> None:
    ground = tmp_path / "scene.lif"
    ground.write_bytes(lif.encode(Image.new("RGB", (320, 212), (0, 90, 255))))
    out = tmp_path / "story"

    images.write_cover(None, out, [images.card_label("en", 1, 1)], [""], grounds=[ground])

    assert _average(out / "images/m0.png")[2] > 150


@NO_FFMPEG
def test_a_chapter_card_is_lettered_over_its_own_picture_while_its_part_plays_over_the_scene(tmp_path: Path) -> None:
    """The store drew each chapter's card with a mark of its own; the chapter plays over its scene."""
    mark = tmp_path / "chapter.lif"
    mark.write_bytes(lif.encode(Image.new("RGB", (320, 212), (255, 0, 0))))
    scene = tmp_path / "scene.lif"
    scene.write_bytes(lif.encode(Image.new("RGB", (320, 212), (0, 90, 255))))
    out = tmp_path / "story"

    images.write_cover(None, out, [images.card_label("en", 1, 1)], [""], grounds=[scene], card_grounds=[mark])

    assert _average(out / "images/s0.png")[2] > 150, "the part plays over the story's scene"
    assert _average(out / "images/m0.png")[0] > 150, "the card is lettered over its chapter's own mark"

    kept = tmp_path / "kept"
    images.write_cover(None, kept, [images.card_label("en", 1, 1)], [""], grounds=[scene], card_grounds=[None])
    assert _average(kept / "images/m0.png")[2] > 150, "a card with no mark of its own keeps its part's picture"


@NO_FFMPEG
def test_a_part_s_own_picture_smaller_than_the_screen_keeps_its_own_size(tmp_path: Path) -> None:
    """The store drew each option's picture small; the card it becomes keeps it small."""
    ground = tmp_path / "option.lif"
    ground.write_bytes(lif.encode(Image.new("RGB", (104, 136), (0, 90, 255))))
    out = tmp_path / "story"

    images.write_cover(
        None, out, [images.card_label("en", 1, 1)], [""], grounds=[ground], scene=(320, 212), own_pictures=True
    )

    picture = Image.open(out / "images/s0.png").convert("RGB")
    blue = (0, 90, 255)
    assert picture.size == (320, 212)
    assert _near(picture.getpixel((160, 106)), blue), "the picture is on screen, in the middle of it"
    assert not _near(picture.getpixel((160, 30)), blue), "it was not grown to fill the screen"
    assert not _near(picture.getpixel((160, 182)), blue), "nor past the middle either"
    assert _near(picture.getpixel((6, 6)), (0, 0, 0)), "the room around it is the black the story drew it on"


@NO_FFMPEG
def test_a_story_s_own_small_picture_is_as_big_here_as_its_own_screen_made_it(tmp_path: Path) -> None:
    """The store drew its scene and its chapter keys for its own 320x212 screen; the Telmi's is twice that."""
    scene = tmp_path / "scene.lif"
    scene.write_bytes(lif.encode(Image.new("RGB", (110, 142), (0, 90, 255))))
    mark = tmp_path / "chapter.lif"
    mark.write_bytes(lif.encode(Image.new("RGB", (60, 65), (255, 0, 0))))
    out, flat = tmp_path / "story", tmp_path / "flat"
    labels, words = [images.card_label("en", 1, 1)], [""]

    images.write_cover(
        None, out, labels, words, grounds=[scene], card_grounds=[mark], own_screen=(320, 212)
    )
    images.write_cover(None, flat, labels, words, grounds=[scene], card_grounds=[mark])

    blue = (0, 90, 255)
    picture = Image.open(out / "images/s0.png").convert("RGB")
    assert picture.size == (640, 480)
    assert _near(picture.getpixel((320, 240)), blue), "the part plays over the story's scene"
    assert _near(picture.getpixel((230, 120)), blue), "the scene is drawn twice as big, as big as its own screen made it"
    assert not _near(picture.getpixel((150, 60)), blue), "yet it is still not grown to fill the screen"
    assert _near(picture.getpixel((6, 6)), (0, 0, 0)), "the room around it is the black the story drew it on"
    assert not _near(
        Image.open(flat / "images/s0.png").convert("RGB").getpixel((230, 120)), blue
    ), "a story whose own screen is unknown leaves its picture the size its file is"
    assert _average(out / "images/m0.png")[0] > _average(flat / "images/m0.png")[0], (
        "the chapter card's own mark is drawn bigger too"
    )


@NO_FFMPEG
def test_a_story_picture_is_never_grown_past_the_screen_it_is_drawn_on(tmp_path: Path) -> None:
    """A story drawn for a far smaller screen still lands inside ours, rather than being cut by it."""
    ground = tmp_path / "wide.lif"
    ground.write_bytes(lif.encode(Image.new("RGB", (300, 200), (0, 90, 255))))
    out = tmp_path / "story"

    images.write_cover(None, out, [images.card_label("en", 1, 1)], [""], grounds=[ground], own_screen=(100, 100))

    blue = (0, 90, 255)
    picture = Image.open(out / "images/s0.png").convert("RGB")
    assert _near(picture.getpixel((10, 240)), blue), "the picture reaches both sides of the screen"
    assert not _near(picture.getpixel((10, 10)), blue), "and stops short of its top"


def _bands(layer: Image.Image) -> list[tuple[int, int]]:
    """The rows of lettering a card's middle carries, in the order they are drawn."""
    left, right = layer.width // 4, layer.width * 3 // 4
    rows = [y for y in range(layer.height) if any(layer.getpixel((x, y))[3] for x in range(left, right, 2))]
    bands: list[list[int]] = []
    for row in rows:
        if bands and row == bands[-1][1] + 1:
            bands[-1][1] = row
        else:
            bands.append([row, row])
    return [(band[0], band[1]) for band in bands]


def test_a_wheel_card_letters_the_chosen_chapter_between_the_two_beside_it() -> None:
    layer = images._wheel_lettering("2/3", ("PREMIER", "DEUXIEME", "TROISIEME"), 640, 480, "colour")
    before, chosen, after = _bands(layer)

    assert chosen[1] - chosen[0] > before[1] - before[0], "the chosen chapter is taller than the one before it"
    assert chosen[1] - chosen[0] > after[1] - after[0], "and taller than the one after it"
    assert before[1] < chosen[0] and chosen[1] < after[0], "and it is lettered between them"
    assert _ink(layer, (255, 255, 255), chosen[0], chosen[1] + 1), "the chosen chapter is lettered in true white"
    greyed = len(_ink(layer, images.CARD_WHEEL_GREY, before[0], before[1] + 1))
    assert greyed > 200, "the chapter before it is lettered greyed"
    assert len(_ink(layer, images.CARD_WHEEL_GREY, after[0], after[1] + 1)) > 200, "and so is the chapter after it"
    # The chosen chapter's own border is anti-aliased through the same grey, but only
    # along its edges: a lettered name fills its band with it.
    assert len(_ink(layer, images.CARD_WHEEL_GREY, chosen[0], chosen[1] + 1)) < greyed // 10, (
        "the chosen chapter is not greyed"
    )
    _, right = _span(_ink(layer, images.CARD_WHEEL_GREY, after[0], after[1] + 1))
    assert right < layer.width - images._layout(layer.width)[0], "a neighbour stays inside the card's room"


def test_a_wheel_card_leaves_a_name_too_wide_for_it_off() -> None:
    """A neighbour the card cannot letter is left off, as any title too wide for a card is;
    the chosen chapter keeps its line however far it has to be shrunk."""
    roomy = images._wheel_lettering("1/2", ("", "UN CHAPITRE AU NOM LONG", ""), 640, 480, "colour")
    assert len(_bands(roomy)) == 1, "the chosen chapter alone"

    long = "LES EXPLICATIONS D'EDGAR SUR LE CASIER SECRET DU DEUXIEME ETAGE DE L'HOTEL FANTASTIQUE"
    narrow = images._wheel_lettering("1/2", (long, "UN CHAPITRE", long), 320, 212, "colour")
    assert len(_bands(narrow)) == 1, "the neighbours too wide for the narrow card are left off"


@NO_FFMPEG
def test_a_chapter_that_has_a_key_of_its_own_is_lettered_as_a_wheel(tmp_path: Path) -> None:
    """A story that draws a key for each of its chapters is one the listener picks a chapter
    out of, so its card becomes that list of chapter names rather than the cover with a
    number laid over it."""
    scene = tmp_path / "scene.lif"
    scene.write_bytes(lif.encode(Image.new("RGB", (110, 142), (0, 90, 255))))
    key = tmp_path / "key.lif"
    key.write_bytes(lif.encode(Image.new("RGB", (60, 65), (255, 0, 0))))
    out = tmp_path / "story"

    images.write_cover(
        None,
        out,
        ["1/2", "2/2"],
        ["", ""],
        grounds=[scene, scene],
        card_grounds=[key, key],
        titles=["PREMIER CHAPITRE", "DEUXIEME CHAPITRE"],
        neighbours=[("", "DEUXIEME CHAPITRE"), ("PREMIER CHAPITRE", "")],
        own_screen=(320, 212),
    )

    card = Image.open(out / "images/m1.png").convert("RGB")
    red = [
        (x, y)
        for y in range(card.height)
        for x in range(card.width)
        if _near(card.getpixel((x, y)), (255, 0, 0))
    ]
    assert red, "the chapter's own key is on its card"
    left, top = min(x for x, _ in red), min(y for _, y in red)
    right, bottom = max(x for x, _ in red), max(y for _, y in red)
    assert left > card.width // 2 and top > card.height // 2, "in the bottom right corner of it"
    assert right >= card.width - 30 and bottom >= card.height - 30, "the corner it keeps is the screen's own"
    assert right - left >= 110, "and the key is as big as its story's screen made it"
    grey = [
        (x, y)
        for y in range(card.height)
        for x in range(card.width)
        if _near(card.getpixel((x, y)), images.CARD_WHEEL_GREY)
    ]
    above = [p for p in grey if p[1] < card.height // 2]
    assert len(above) > 200, "the chapter before it is lettered greyed, above the middle"
    assert card.getpixel((0, 0)) == (0, 0, 0), "the rest of the card is the black the story drew its names on"
    assert _near(Image.open(out / "images/s1.png").convert("RGB").getpixel((320, 240)), (0, 90, 255)), (
        "the part still plays over its own picture"
    )


@NO_FFMPEG
def test_a_card_of_a_story_that_lists_no_chapters_is_not_a_wheel(tmp_path: Path) -> None:
    """Only a story that numbered its chapters draws the list: a card it gave no name to,
    and a story that gave its chapters no keys at all, are lettered the usual way."""
    key = tmp_path / "key.lif"
    key.write_bytes(lif.encode(Image.new("RGB", (320, 212), (255, 0, 0))))
    out = tmp_path / "story"
    named = tmp_path / "named"

    images.write_cover(None, out, ["1/1"], [""], grounds=[key], card_grounds=[key], neighbours=[("", "")])
    images.write_cover(None, named, ["1/1"], [""], grounds=[key], card_grounds=[key], titles=["UN CHAPITRE"])

    for where in (out, named):
        card = Image.open(where / "images/m0.png").convert("RGB")
        assert _near(card.getpixel((10, 10)), (255, 0, 0)), "the key is grown into the whole screen, as a card's ground is"
        # A wheel card is lettered across the middle of the screen; a card lettered the usual
        # way keeps its two lines in the corners it was given and leaves the middle to its ground.
        middle = [
            card.getpixel((x, y))
            for y in range(card.height // 2 - 20, card.height // 2 + 20)
            for x in range(card.width // 4, card.width * 3 // 4)
        ]
        assert all(_near(colour, (255, 0, 0)) for colour in middle), f"{where.name}: no chapter name is lettered across its middle"


@NO_FFMPEG
def test_a_store_picture_s_empty_field_is_drawn_black(tmp_path: Path) -> None:
    """The store left the field transparent over a near-white colour; the Flam drew it on black."""
    field = Image.new("RGBA", (104, 136), (248, 252, 248, 0))
    field.paste(Image.new("RGB", (60, 80), (0, 90, 255)), (22, 28))
    ground = tmp_path / "option.lif"
    ground.write_bytes(lif.encode(field))
    out = tmp_path / "story"

    images.write_cover(
        None, out, [images.card_label("en", 1, 1)], [""], grounds=[ground], scene=(320, 212), own_pictures=True
    )

    picture = Image.open(out / "images/s0.png").convert("RGB")
    assert _near(picture.getpixel((160, 106)), (0, 90, 255)), "the subject keeps its colour"
    assert not _near(picture.getpixel((130, 60)), (248, 252, 248)), "the field it was cut from is not white"
    assert _near(picture.getpixel((130, 60)), (0, 0, 0)), "it is the black the Flam draws the picture on"


def test_a_failed_run_names_the_binary_its_exit_code_and_its_own_words() -> None:
    message = audio.ffmpeg_failure(
        [r"C:\app\ffmpeg.exe", "-y", "-i", "cover.jpg", "out.png"],
        1,
        "bogus filter expression\nError opening output file out.png.\n",
    )
    assert r"C:\app\ffmpeg.exe" in message, "the copy inside the app and the one on PATH are different problems"
    assert "exited 1" in message
    assert "Error opening output file out.png." in message


def test_a_run_that_wrote_nothing_says_that_instead_of_guessing() -> None:
    silent = audio.ffmpeg_failure(["ffmpeg"], 1, "")
    assert "without writing a word" in silent

    # Windows stops a binary whose libraries are missing, before it can write anything.
    loader = audio.ffmpeg_failure(["ffmpeg"], -1073741515, "")
    assert "0xc0000135" in loader
    assert "library" in loader


def test_a_picture_ffmpeg_refuses_is_reported_as_that(tmp_path: Path) -> None:
    silent = shutil.which("false")
    if silent is None:
        pytest.skip("no `false` on this machine")
    with pytest.raises(images.ImageError, match="without writing a word"):
        images._run([silent], "could not read cover-1.jpg")


BANDS = {"top": "red", "center": "green", "bottom": "blue"}


def _tall_cover(tmp_path: Path) -> Path:
    """Red over green over blue, 300x900: a crop's band is then its colour."""
    source = tmp_path / "bands.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=red:s=300x300",
            "-f", "lavfi", "-i", "color=lime:s=300x300",
            "-f", "lavfi", "-i", "color=blue:s=300x300",
            "-filter_complex", "vstack=inputs=3", "-frames:v", "1", str(source),
        ],
        check=True,
    )
    return source


def _sided_cover(tmp_path: Path) -> Path:
    """Red beside green, 600x300: which side a crop keeps is then its colour."""
    source = tmp_path / "sides.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=red:s=300x300",
            "-f", "lavfi", "-i", "color=lime:s=300x300",
            "-filter_complex", "hstack=inputs=2", "-frames:v", "1", str(source),
        ],
        check=True,
    )
    return source


def _ramp_cover(tmp_path: Path) -> Path:
    """A grey ramp from 64 to 191, 300x300: no end of it is already black or white."""
    source = tmp_path / "ramp.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=300x300,geq=lum='64+127*X/W':cb=128:cr=128",
            "-frames:v", "1", str(source),
        ],
        check=True,
    )
    return source


def _colour(png: Path) -> tuple[int, int, int]:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png),
         "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()
    return struct.unpack("BBB", result.stdout[:3])


def _pixel(png: Path, x: int, y: int) -> tuple[int, int, int]:
    """One pixel of a picture, where a band and a cover meet."""
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png),
         "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()
    return struct.unpack("BBB", result.stdout[:3])


def _band(png: Path) -> str:
    """The channel that dominates a picture: ffmpeg moves a flat colour by a
    couple of units, so the loudest channel is what a crop can be checked on."""
    return max(zip(_colour(png), ("red", "green", "blue")))[1]


@NO_FFMPEG
def test_each_crop_keeps_the_band_it_names(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    for mode, band in BANDS.items():
        out = tmp_path / f"{mode}.png"
        images._crop("ffmpeg", source, images.IMAGE_SIZE, out, mode)
        assert _band(out) == band, mode


@NO_FFMPEG
def test_the_crop_choice_reaches_every_image_write_cover_draws(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    high = tmp_path / "high"
    low = tmp_path / "low"
    images.write_cover(source, high, ["1/1"], [""], "top")
    images.write_cover(source, low, ["1/1"], [""], "bottom")
    for name in (images.TITLE_IMAGE, images.COVER_IMAGE):
        assert _band(high / name) == BANDS["top"], name
        assert _band(low / name) == BANDS["bottom"], name
    # The cover a chapter plays over follows the same band.
    assert _band(high / "images" / images.PLAY_IMAGE) == BANDS["top"]
    assert _band(low / "images" / images.PLAY_IMAGE) == BANDS["bottom"]
    # The card's cover follows the same band, so it is the choice that changes it.
    assert (high / "images/m0.png").read_bytes() != (low / "images/m0.png").read_bytes()


@NO_FFMPEG
def test_cover_fit_draws_a_picture_the_frame_can_move_over(tmp_path: Path) -> None:
    """The frame shows a part of this picture, so it has to reach past the frame
    in the direction the cover has more of."""
    png, size = images.cover_fit(_tall_cover(tmp_path), images.PREVIEW_SIZE)
    assert png_header(png)[:2] == size, "the size said is the size drawn"
    assert size[0] == images.PREVIEW_SIZE[0], "a wide frame is filled across"
    assert size[1] > images.PREVIEW_SIZE[1], "a tall cover runs past it the other way"


@NO_FFMPEG
def test_the_zoom_enlarges_the_picture_the_frame_moves_over(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    _, one = images.cover_fit(source, images.PREVIEW_SIZE)
    _, whole = images.cover_fit(source, images.PREVIEW_SIZE, 0.0)
    assert whole[1] == images.PREVIEW_SIZE[1] and whole[0] < images.PREVIEW_SIZE[0], (
        "zoom 0 keeps the whole cover inside the frame, which leaves room sideways"
    )
    _, twice = images.cover_fit(source, images.PREVIEW_SIZE, 2.0)
    assert twice == (one[0] * 2, one[1] * 2)
    _, clamped = images.cover_fit(source, images.PREVIEW_SIZE, 99)
    assert clamped == (one[0] * images.MAX_ZOOM, one[1] * images.MAX_ZOOM), "no zoom past the ceiling"


def test_crop_view_carries_the_shape_and_clamps_it() -> None:
    assert images.crop_view()["aspect"] == 1.0, "1 is the shape the fit chose"
    assert images.crop_view()["fit"] == "crop"
    assert images.crop_view("center", 1.0, None, 9)["aspect"] == images.MAX_ASPECT
    assert images.crop_view("center", 1.0, None, 0)["aspect"] == images.MIN_ASPECT
    assert images.crop_view("center", 1.0, None, 1.0, "stretch")["fit"] == "stretch"


def test_a_picture_that_is_a_player_s_own_screen_is_known_as_one() -> None:
    """Only a picture that is a screen of its own may be distorted to fit another: a
    book's photograph is framed rather than stretched, whatever its size."""
    assert images.screen_fit((640, 480), (320, 212)) == "stretch", "a Telmi ground onto a Flam screen"
    assert images.screen_fit((320, 212), (640, 480)) == "stretch", "and the other way round"
    assert images.screen_fit((320, 240), (320, 212)) == "stretch", "a Lunii card onto a Flam screen"
    assert images.screen_fit((640, 480), (640, 480)) == "crop", "the same screen needs no reshaping"
    assert images.screen_fit((320, 240), (320, 240)) == "crop"
    assert images.screen_fit((600, 300), (320, 212)) == "crop", "a photograph is not a screen"
    assert images.screen_fit((640, 480), (104, 136)) == "crop", "a cover size is not a screen either"


def test_the_picture_a_pack_carries_fills_the_screen_it_is_moved_onto(tmp_path: Path) -> None:
    """Keeping a pack's own picture means keeping the whole of it: a cut or a band takes
    part of the story away, whatever shape either screen has. A picture named in the user's
    place is framed instead, and among those only one that is a player's own screen."""
    own = _flat(tmp_path / "own.png", (200, 200, 200), (600, 300))
    assert images.picture_fit(own, (320, 212), True) == "stretch", "the pack's own, whatever its shape"
    assert images.picture_fit(own, (320, 212), False) == "crop", "named in the user's place, it is framed"
    telmi = _flat(tmp_path / "telmi.png", (200, 200, 200), (640, 480))
    assert images.picture_fit(telmi, (320, 212), False) == "stretch", "one player's own screen onto another's"


@NO_FFMPEG
def test_stretching_lands_the_picture_exactly_on_the_frame(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    frame = images.preview_size("flam", 160)
    _, cut = images.cover_fit(source, frame)
    assert cut[1] > frame[1], "a crop fills the frame and runs past it the other way"
    _, filled = images.cover_fit(source, frame, 1.0, "colour", False, 1.0, 1.0, 1.0, "stretch")
    assert filled == frame, "a stretch lands on the frame with nothing cut and nothing banded"


@NO_FFMPEG
def test_the_shape_row_widens_the_picture_against_the_frame(tmp_path: Path) -> None:
    """The row moves one axis only: the height the frame needs stays where the zoom put
    it, and the sides are what the frame cuts or leaves open."""
    source = _sided_cover(tmp_path)
    frame = images.preview_size("telmi", 160)
    _, one = images.cover_fit(source, frame)
    _, wide = images.cover_fit(source, frame, 1.0, "colour", False, 1.0, 1.0, 1.5)
    assert wide[1] == one[1], "the shape row does not touch the height"
    assert wide[0] > one[0], "above 1 the picture is wider than the frame"
    _, narrow = images.cover_fit(source, frame, 1.0, "colour", False, 1.0, 1.0, 0.5)
    assert narrow[1] == one[1] and narrow[0] < one[0], "below 1 the frame's band fills the room at the sides"


def _striped(tmp_path: Path, name: str, width: int, height: int) -> Path:
    """A picture with its own colour in its last twenty rows: whether those rows
    survived a frame is then one pixel's question."""
    source = tmp_path / name
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=blue:s={width}x{height - 20}",
            "-f", "lavfi", "-i", f"color=red:s={width}x20",
            "-filter_complex", "vstack=inputs=2", "-frames:v", "1", str(source),
        ],
        capture_output=True,
        check=True,
    )
    return source


@NO_FFMPEG
def test_a_card_drawn_from_another_player_s_screen_keeps_its_whole_picture(tmp_path: Path) -> None:
    """A Flam ground read out of a Telmi pack is 640x480 going onto a 320x212 screen.
    Cutting it back to that screen takes 14 rows off the top and 14 off the bottom, and
    a game whose picture is the clue cannot afford that; a photograph keeps the crop."""
    def card(source: Path, name: str) -> Path:
        out = tmp_path / name
        images.write_cover(
            source, out, [""], [""], "center", "colour", (320, 212), (104, 136), images.crop_view()
        )
        return out / "images" / "m0.png"

    scene = card(_striped(tmp_path, "scene.png", 640, 480), "from-scene")
    assert png_header(scene.read_bytes())[:2] == (320, 212)
    assert _pixel(scene, 160, 211)[0] > 200, "the last rows of the picture are still on the card"

    photo = card(_striped(tmp_path, "photo.png", 600, 460), "from-photo")
    assert _pixel(photo, 160, 211)[0] < 60, "a photograph is framed, not distorted"


@NO_FFMPEG
def test_the_contrast_slider_moves_the_cover_s_shades_away_from_the_middle(tmp_path: Path) -> None:
    """`eq=contrast` turns about the middle grey, so the slider's ends carry the
    cover's darkest and brightest shades further from it, and stop at their limits."""
    source = _ramp_cover(tmp_path)

    def drawn(contrast: float) -> tuple[Path, tuple[int, int]]:
        png, size = images.cover_fit(source, images.PREVIEW_SIZE, 1.0, "colour", False, contrast)
        out = tmp_path / f"contrast-{contrast}.png"
        out.write_bytes(png)
        return out, size

    def ends(contrast: float) -> tuple[int, int]:
        out, size = drawn(contrast)
        return _pixel(out, 2, size[1] // 2)[0], _pixel(out, size[0] - 3, size[1] // 2)[0]

    flat = ends(1.0)
    assert 55 <= flat[0] <= 75 and 180 <= flat[1] <= 200, "the slider's middle leaves the ramp as it is"

    deep = ends(1.5)
    assert deep[0] < flat[0] - 15 and deep[1] > flat[1] + 15, "the slider's top pushes both ends further out"

    thin = ends(0.5)
    assert thin[0] > flat[0] + 15 and thin[1] < flat[1] - 15, "and its bottom pulls both ends back"

    assert drawn(4.0)[0].read_bytes() == drawn(2.0)[0].read_bytes(), "the drawing stops at the slider's ceiling"
    assert drawn(0.1)[0].read_bytes() == drawn(0.5)[0].read_bytes(), "and at its floor"


@NO_FFMPEG
def test_the_preview_is_drawn_in_the_card_s_own_greys(tmp_path: Path) -> None:
    """The frame is the card's own screen, so a Lunii preview cannot keep a colour
    that screen has no grey for, and its negative is the same picture turned over."""
    source = _sided_cover(tmp_path)
    for name, style, negative in (("colour", "colour", False), ("grey", "bw", False), ("flat", "bw", True)):
        png, _ = images.cover_fit(source, images.PREVIEW_SIZE, 1.0, style, negative)
        (tmp_path / f"{name}.png").write_bytes(png)

    colour, grey, flat = (tmp_path / f"{name}.png" for name in ("colour", "grey", "flat"))
    assert _pixel(colour, 10, 60)[0] > 200 and _pixel(colour, 150, 60)[1] > 200, (
        "a colour preview keeps the cover's own colours"
    )
    for png in (grey, flat):
        for x in (10, 150):
            red, green, blue = _pixel(png, x, 60)
            assert red == green == blue, "a Lunii preview has no colour left"
            assert red in images._GREY_LEVELS, "and every grey is one the screen keeps"
    assert _pixel(grey, 10, 60)[0] < _pixel(grey, 150, 60)[0], "the cover's red side reads darker"
    for x in (10, 150):
        assert _pixel(flat, x, 60)[0] == 255 - _pixel(grey, x, 60)[0], "the negative is turned over"


def test_the_frame_fills_its_room_where_the_flattening_puts_the_band() -> None:
    """The frame's empty room is one solid colour that never goes through ffmpeg, so
    it has to be asked where the flattening ends up putting the card's band."""
    plain = int(images.band_colour("bw")[1:3], 16)
    flipped = int(images.band_colour("bw", True)[1:3], 16)
    assert plain in images._GREY_LEVELS and flipped in images._GREY_LEVELS
    assert plain + flipped == 255, "the negative frame's room is the plain one turned over"
    assert images.band_colour("colour") == "#%02x%02x%02x" % images.BAND, "a colour card is left alone"


@NO_FFMPEG
def test_the_card_paints_the_band_the_preview_shows(tmp_path: Path) -> None:
    """A cover shown whole leaves the card's band on both sides of it, and the frame
    paints the same room: the two colours have to be the one colour."""
    source = _tall_cover(tmp_path)
    view = images.crop_view("center", 0.0)
    for negative in (False, True):
        out = tmp_path / f"card{int(negative)}"
        images.write_cover(source, out, ["1"], [""], "center", "bw", (320, 240), (256, 256), view, negative)
        band = _pixel(out / "images/m0.png", 20, 10)
        shown = tuple(int(images.band_colour("bw", negative)[at : at + 2], 16) for at in (1, 3, 5))
        assert band == shown, "the preview shows the band the card ends up with"


def test_crop_view_keeps_the_band_and_clamps_the_zoom() -> None:
    assert images.crop_view()["zoom"] == 1.0
    assert images.crop_view()["focus"] is None
    assert images.crop_view("top", 0)["zoom"] == 0.0, "zoom 0 shows the whole cover"
    assert images.crop_view("top", -1)["zoom"] == images.MIN_ZOOM, "no zoom below the whole cover"
    assert images.crop_view("top", 99)["zoom"] == images.MAX_ZOOM
    assert images.crop_view("top", 2, [0, 1])["focus"] == [0, 1]
    assert images.crop_view("top", 2, [1.6, -0.4])["focus"] == [1.0, 0.0], "the frame cannot leave the cover"


@NO_FFMPEG
def test_a_whole_cover_leaves_the_bands_of_the_card(tmp_path: Path) -> None:
    """600x300 in a 640x480 frame fits by 1.07: 640 across and 320 down, so the card
    fills the 80 px above and below the cover with its own band colour."""
    source = _sided_cover(tmp_path)
    out = tmp_path / "whole.png"
    images._crop("ffmpeg", source, images.IMAGE_SIZE, out, "center", {"zoom": 0}, images.BAND)
    for y in (0, images.IMAGE_SIZE[1] - 1):
        assert _pixel(out, 0, y) == pytest.approx(images.BAND, abs=6), f"y={y}"
    assert _pixel(out, 0, 240)[0] > 200, "the middle of the frame is still the cover's red half"


@NO_FFMPEG
def test_a_whole_cover_still_lands_on_the_band_it_was_shown_from(tmp_path: Path) -> None:
    """A tall cover shown whole fills the frame top to bottom and leaves its room on
    the sides instead, where the card's own band colour goes."""
    source = _tall_cover(tmp_path)
    out = tmp_path / "whole-tall.png"
    images._crop("ffmpeg", source, images.IMAGE_SIZE, out, "center", {"zoom": 0}, images.BAND)
    assert _pixel(out, 0, 240) == pytest.approx(images.BAND, abs=6), "the room is on the cover's side"
    assert _pixel(out, 320, 240) == pytest.approx((0, 255, 0), abs=6), "and the cover's middle band is still there"


@NO_FFMPEG
def test_a_moved_frame_keeps_the_band_it_was_dragged_onto(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    for focus, band in (((0.5, 0.0), "red"), ((0.5, 1.0), "blue")):
        out = tmp_path / f"moved-{focus[1]}.png"
        images._crop("ffmpeg", source, images.IMAGE_SIZE, out, "center", {"focus": list(focus)})
        assert _band(out) == band, focus


@NO_FFMPEG
def test_a_frame_with_no_room_to_move_stays_put(tmp_path: Path) -> None:
    """A tall cover already fills a 4:3 frame sideways, so a sideways move does nothing."""
    source = _tall_cover(tmp_path)
    left = tmp_path / "left.png"
    right = tmp_path / "right.png"
    images._crop("ffmpeg", source, images.IMAGE_SIZE, left, "center", {"focus": [0.0, 0.5]})
    images._crop("ffmpeg", source, images.IMAGE_SIZE, right, "center", {"focus": [1.0, 0.5]})
    assert left.read_bytes() == right.read_bytes()


@NO_FFMPEG
def test_zooming_opens_room_to_move_sideways(tmp_path: Path) -> None:
    source = _sided_cover(tmp_path)
    for focus, band in (((0.0, 0.5), "red"), ((1.0, 0.5), "green")):
        out = tmp_path / f"zoom-{focus[0]}.png"
        images._crop("ffmpeg", source, images.IMAGE_SIZE, out, "center", {"focus": list(focus), "zoom": 2})
        assert _band(out) == band, focus


@NO_FFMPEG
def test_zooming_keeps_the_band_the_frame_was_on(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    out = tmp_path / "zoomed.png"
    images._crop("ffmpeg", source, images.IMAGE_SIZE, out, "bottom", {"zoom": 2})
    assert _band(out) == BANDS["bottom"]


@NO_FFMPEG
def test_a_moved_frame_reaches_every_image_write_cover_draws(tmp_path: Path) -> None:
    source = _tall_cover(tmp_path)
    up = tmp_path / "up"
    down = tmp_path / "down"
    images.write_cover(source, up, ["1/1"], [""], "center", view={"focus": [0.5, 0.0]})
    images.write_cover(source, down, ["1/1"], [""], "center", view={"focus": [0.5, 1.0]})
    for name in (images.TITLE_IMAGE, images.COVER_IMAGE):
        assert _band(up / name) == BANDS["top"], name
        assert _band(down / name) == BANDS["bottom"], name
    assert (up / "images/m0.png").read_bytes() != (down / "images/m0.png").read_bytes()


def _pixel(png: Path, x: int, y: int) -> tuple[int, int, int]:
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png),
            "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()
    return struct.unpack("BBB", result.stdout[:3])


@NO_FFMPEG
def test_a_four_grey_card_fills_its_screen_with_the_cover(tmp_path: Path) -> None:
    """A small thumbnail on a white field reads as an empty card, not a cover."""
    out = tmp_path / "story"
    images.write_cover(
        _tall_cover(tmp_path), out, ["1/1"], [""], "center", "bw", (320, 240), (320, 240)
    )
    card = out / "images" / "m0.png"
    assert _pixel(card, 160, 10) == _pixel(out / images.TITLE_IMAGE, 160, 10)


@NO_FFMPEG
def test_a_colour_card_fills_its_screen_with_the_cover_too(tmp_path: Path) -> None:
    out = tmp_path / "story"
    images.write_cover(
        _tall_cover(tmp_path), out, ["1/1"], [""], "center", "colour", (320, 240), (320, 240)
    )
    card = out / "images" / "m0.png"
    # The lettering layer goes over the cover on ffmpeg's way out, and it moves a
    # colour by a unit or two on the way.
    assert _pixel(card, 160, 120) == pytest.approx(_pixel(out / images.TITLE_IMAGE, 160, 120), abs=2)
    corner = _pixel(out / images.TITLE_IMAGE, 20, 220)
    assert _pixel(card, 20, 220) == pytest.approx(corner, abs=2), "the cover reaches the corners"


def _layer(data: bytes) -> Image.Image:
    """A card's lettering, read back as the pixels it was written as."""
    return Image.open(io.BytesIO(data)).convert("RGBA")


def _ink(layer: Image.Image, colour: tuple[int, int, int], top: int = 0, bottom: int | None = None) -> list[tuple[int, int]]:
    """Every opaque pixel of a lettering layer that is exactly `colour`, between two rows."""
    wanted = bytes(colour) + b"\xff"
    room = layer.crop((0, top, layer.width, layer.height if bottom is None else bottom))
    pixels = room.tobytes()
    return [
        (offset // 4 % layer.width, top + offset // 4 // layer.width)
        for offset in range(0, len(pixels), 4)
        if pixels[offset : offset + 4] == wanted
    ]


def _span(pixels: list[tuple[int, int]]) -> tuple[int, int]:
    """The leftmost and the rightmost column a set of pixels reaches."""
    return min(x for x, _ in pixels), max(x for x, _ in pixels)


def _rows(pixels: list[tuple[int, int]]) -> list[int]:
    """The rows a set of pixels covers."""
    return sorted({y for _, y in pixels})


def test_a_four_grey_card_carries_its_number_alone() -> None:
    layer = _layer(images.card_layer_png("23", "the second of six parts", 320, 240, style="bw"))
    number = _ink(layer, (0, 0, 0))
    rows = _rows(number)
    left, right = _span(number)
    assert abs(left + right - 319) <= 2, "the number sits in the middle of its screen"
    assert abs(rows[0] + rows[-1] - 239) <= 2, "and in the middle of it the other way"
    strip = [y for y in range(240) if layer.getpixel((0, y))[3] == 255]
    assert layer.getpixel((319, strip[0]))[3] == 255, "the strip behind it reaches the edges"
    assert layer.getpixel((0, 0))[3] == 0 and layer.getpixel((0, 239))[3] == 0, "the cover keeps the top and the bottom"
    assert len(strip) < 240, "and the strip leaves the cover room"
    bare = _layer(images.card_layer_png("23", "", 320, 240, style="bw"))
    assert _ink(bare, (0, 0, 0)) == number, "the card draws no opening words"


def test_a_four_grey_card_with_no_number_carries_no_strip() -> None:
    """The strip behind a Lunii number is only as wide as the number: a card lettered
    with nothing has no strip, and its cover keeps the whole screen."""
    layer = _layer(images.card_layer_png("", "", 320, 240, style="bw"))
    assert layer.getextrema()[3] == (0, 0), "a card with no number still paints its strip"


def test_a_three_digit_number_fills_a_lunii_screen() -> None:
    """The Lunii screen sits behind a plastic window, so its number is as big as it gets."""
    one = _ink(_layer(images.card_layer_png("7", "", 320, 240, style="bw")), (0, 0, 0))
    three = _ink(_layer(images.card_layer_png("888", "", 320, 240, style="bw")), (0, 0, 0))
    left, right = _span(three)
    assert left <= 24 and right >= 296, "three digits reach the edges of the screen"
    assert abs(_rows(one)[0] - _rows(three)[0]) <= 3 and abs(_rows(one)[-1] - _rows(three)[-1]) <= 3, (
        "every card of a story is the same height"
    )


def test_a_colour_card_still_numbers_itself_in_the_corner() -> None:
    layer = _layer(images.card_layer_png("3/12", "the second of six parts", 640, 480))
    margin, cover_top = images._layout(640)
    left, right = _span(_ink(layer, (255, 255, 255), margin, margin + cover_top))
    assert 640 - margin - 8 <= right <= 640 - margin, "the number ends at the right margin"
    assert left > 640 // 2, "the number stays in the corner"
    assert layer.getpixel((0, 0))[3] == 0, "a colour card draws no strip behind its lettering"


def test_the_negative_palette_lands_on_the_greys_the_lunii_keeps() -> None:
    """The grey palette holds one number per colour, not three: flipping it has to
    stay a grey of the same sixteen levels the plain card used."""
    for style in images.LUNII_STYLES:
        base, flipped = dict(images._palette(style)), images._palette(style, negative=True)
        for key, value in base.items():
            assert images._rgb(flipped[key]) == tuple(255 - channel for channel in images._rgb(value)), (style, key)
    assert images._palette("bw", negative=True)["band"] in images._GREY_LEVELS


@NO_FFMPEG
def test_a_negative_placeholder_is_a_picture_a_player_can_read(tmp_path: Path) -> None:
    """These pictures are written byte by byte: a wrong row length only shows up
    when something outside the converter decodes them."""
    for style in images.LUNII_STYLES:
        for negative in (False, True):
            card = tmp_path / f"{style}-{int(negative)}.png"
            card.write_bytes(images.placeholder_png(320, 240, style=style, negative=negative))
            ground, band = _pixel(card, 0, 0), _pixel(card, 0, 240 // 2)
            assert ground != band, card.name
            if style == "bw":
                assert set(ground + band) <= set(images._GREY_LEVELS), card.name
