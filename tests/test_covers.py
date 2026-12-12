"""The cover a pack does not carry: which number to ask with, and what answers."""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from daisy2telmi import covers
from daisy2telmi.extractor import AudioSegment, Book, Chapter

# Values from the Rachel pack: dc:identifier is the DAISY edition's own number,
# dc:source is the print book's ISBN.
DAISY_ID = "FR-ADV-1310715633"
PRINT_ISBN = "979-10-363-6487-7"
# What Open Library answers for a book it has no picture of: a 1x1 GIF.
NOTHING = b"GIF89a" + b"\0" * 37
# A cover, as far as these tests care: anything over the placeholder's size.
COVER = b"\xff\xd8\xff" + b"x" * 4000
APPLE_ART = "https://is1-ssl.mzstatic.com/image/thumb/x/9791036383786-001-x.jpeg/100x100bb.jpg"
GOOGLE_THUMB = "https://books.google.com/books/content?id=abc123&printsec=frontcover&img=1&zoom=1&source=gbs_api"


def book(**kwargs) -> Book:
    defaults = {
        "title": "Wesh la fée",
        "chapters": (Chapter("Un", (AudioSegment(Path("a.mp3")),)),),
        "identifier": DAISY_ID,
        "source": PRINT_ISBN,
    }
    return Book(**{**defaults, **kwargs})


class Answers:
    """Stand in for the network: record what was asked, reply with what a test wants.

    A service not mentioned by the test answers the way it does for a book it
    does not have, so a test only spells out the part it is about.
    """

    defaults = {
        "-L.jpg": NOTHING,
        "googleapis.com": json.dumps({"totalItems": 0}).encode(),
        "itunes.apple.com": json.dumps({"resultCount": 0, "results": []}).encode(),
        "search.json": json.dumps({"numFound": 0, "docs": []}).encode(),
    }

    def __init__(self, replies: dict[str, bytes] | None = None, fail: bool = False) -> None:
        self.replies = replies or {}
        self.fail = fail
        self.asked: list[str] = []

    def __call__(self, url: str, within: float = covers.TIMEOUT) -> bytes:
        self.asked.append(url)
        if self.fail:
            raise covers.CoverError(f"could not reach {url}")
        # A test's own reply wins over the standing one, however specific either is.
        for part, body in list(self.replies.items()) + list(self.defaults.items()):
            if part in url:
                return body
        raise AssertionError(f"unexpected request: {url}")

    def query(self, part: str) -> dict:
        """The query of the one request that mentions `part`."""
        urls = [url for url in self.asked if part in url]
        assert len(urls) == 1, f"{part} was asked {len(urls)} times"
        return parse_qs(urlparse(urls[0]).query)


@pytest.fixture()
def offline(monkeypatch) -> Answers:
    answers = Answers()
    monkeypatch.setattr(covers, "_get", answers)
    return answers


def test_the_print_books_isbn_is_the_one_in_dc_source() -> None:
    assert covers.isbn_of(book()) == "9791036364877"


def test_a_daisy_identifier_is_not_taken_for_an_isbn() -> None:
    assert covers.isbn_of(book(source=None)) is None


def test_an_isbn_10_keeps_its_check_letter() -> None:
    assert covers.isbn_of(book(source="0-140-44918-0", identifier=None)) == "0140449180"
    assert covers.isbn_of(book(source="081269018x", identifier=None)) == "081269018X"


def test_an_isbn_points_straight_at_the_cover(offline: Answers, tmp_path: Path) -> None:
    """A cover found by ISBN stops the asking: no search follows it."""
    offline.replies = {"b/isbn/9791036364877-L.jpg": COVER}
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) == dest
    assert offline.asked == ["https://covers.openlibrary.org/b/isbn/9791036364877-L.jpg"]


def test_a_book_no_service_has_leaves_nothing_behind(offline: Answers, tmp_path: Path) -> None:
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) is None
    assert not dest.exists()
    # Every service is asked before the answer says there is nothing.
    asked = " ".join(offline.asked)
    for part in (
        "covers.openlibrary.org/b/isbn",
        "googleapis.com",
        "itunes.apple.com",
        "openlibrary.org/search.json",
    ):
        assert part in asked


def test_a_lookup_that_reaches_nobody_stops_asking(tmp_path: Path, monkeypatch) -> None:
    """A machine that cannot reach any service finds out in seconds, not after four stalled asks."""
    spent: list[float] = []

    def stalled(url: str, within: float = covers.TIMEOUT) -> bytes:
        spent.append(within)
        time.sleep(min(0.4, within))
        raise covers.CoverError(f"could not reach {url}")

    monkeypatch.setattr(covers, "_get", stalled)
    assert covers.find(book(), tmp_path / "cover.jpg", budget=1.0) is None
    assert len(spent) < len(covers.SOURCES), "the lookup stops once its seconds are spent"
    assert spent == sorted(spent, reverse=True), "each ask gets only what the lookup has left"


def test_a_book_openlibrary_has_never_heard_of_is_asked_of_apple(offline: Answers, tmp_path: Path) -> None:
    """The Rachel pack: Open Library holds no record of it at all, Apple has its cover."""
    offline.replies = {
        "itunes.apple.com": json.dumps(
            {"resultCount": 1, "results": [{"trackName": "Wesh, la fée", "artworkUrl100": APPLE_ART}]}
        ).encode(),
        "600x600bb": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) == dest
    assert dest.read_bytes().startswith(b"\xff\xd8\xff")
    query = offline.query("itunes.apple.com")
    assert query["term"] == ["Wesh la fée"]
    assert query["media"] == ["ebook"]


def test_apple_is_asked_at_the_largest_cover_it_gives(offline: Answers, tmp_path: Path) -> None:
    offline.replies = {
        "itunes.apple.com": json.dumps(
            {"resultCount": 1, "results": [{"trackName": "Wesh la fée", "artworkUrl100": APPLE_ART}]}
        ).encode(),
        "600x600bb": COVER,
    }
    covers.find(book(), tmp_path / "cover.jpg")
    assert "600x600bb" in offline.asked[-1]


def test_the_isbn_is_asked_of_google_when_open_library_has_no_cover(offline: Answers, tmp_path: Path) -> None:
    """`L'Aiguille creuse`: Open Library has no picture for the ISBN the pack
    carries, and Google Books is the catalogue that holds that French edition."""
    offline.replies = {
        "googleapis.com": json.dumps(
            {"totalItems": 1, "items": [{"volumeInfo": {"imageLinks": {"thumbnail": GOOGLE_THUMB}}}]}
        ).encode(),
        "zoom=3": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) == dest
    assert offline.query("googleapis.com")["q"] == ["isbn:9791036364877"]
    assert "zoom=3" in offline.asked[-1], "the largest picture Google gives, not its 128 px one"


def test_google_answering_its_daily_quota_is_no_cover(offline: Answers, tmp_path: Path) -> None:
    """A machine that has spent its day of keyless asks gets an error object back.
    That is a service with nothing for this book: the next one is still asked."""
    offline.replies = {
        "googleapis.com": json.dumps({"error": {"code": 429, "message": "Quota exceeded"}}).encode(),
        "search.json": json.dumps({"docs": [{"cover_i": 7}]}).encode(),
        "b/id/7-L.jpg": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) == dest


def test_a_producer_s_filler_is_not_searched_for(offline: Answers, tmp_path: Path) -> None:
    """Dolphin EasyProducer writes `dc:creator=Unknown` when it has no author.
    Asking a catalogue for the word costs a request and answers nothing."""
    offline.replies = {"itunes.apple.com": json.dumps({"results": []}).encode()}
    covers.find(book(source=None, author="Unknown"), tmp_path / "cover.jpg")
    assert offline.query("itunes.apple.com")["term"] == ["Wesh la fée"]
    query = offline.query("search.json")
    assert query["title"] == ["Wesh la fée"]
    assert "author" not in query


def test_a_title_running_words_together_is_asked_with_its_spaces(offline: Answers, tmp_path: Path) -> None:
    """`MaupassantUneVie` is the name the producer gave the folder it made the pack
    from. The words inside it are the book's own, so they are asked with the spaces
    put back - which is what Open Library answers a cover for."""
    offline.replies = {
        "search.json": json.dumps({"docs": [{"cover_i": 3140357}]}).encode(),
        "b/id/3140357-L.jpg": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(source=None, title="MaupassantUneVie"), dest) == dest
    assert offline.query("search.json")["title"] == ["Maupassant Une Vie"]


def test_what_is_worth_asking_a_catalogue_for() -> None:
    assert covers.term("Unknown") == ""
    assert covers.term("inconnu") == ""
    assert covers.term("  Une vie  ") == "Une vie"
    assert covers.term("Maupassant Une Vie") == "Maupassant Une Vie"
    assert covers.term("MaupassantUneVie") == "Maupassant Une Vie"


def test_the_words_the_user_types_are_asked_like_a_pack_s(offline: Answers, tmp_path: Path) -> None:
    """The Author and Title boxes are a pack of their own: they carry no ISBN, so
    only the catalogues that answer by words are asked."""
    offline.replies = {
        "search.json": json.dumps({"docs": [{"cover_i": 6866195}]}).encode(),
        "b/id/6866195-L.jpg": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(covers.Words("Une vie", "Guy de Maupassant"), dest) == dest
    query = offline.query("search.json")
    assert query["title"] == ["Une vie"]
    assert query["author"] == ["Guy de Maupassant"]
    assert not any("b/isbn" in url for url in offline.asked), "typed words carry no ISBN"


def test_a_pasted_link_is_written_where_a_found_cover_goes(offline: Answers, tmp_path: Path) -> None:
    offline.replies = {"example.org": COVER}
    dest = tmp_path / "cover.jpg"
    assert covers.link("https://example.org/cover.jpg", dest) == dest
    assert dest.read_bytes() == COVER


def test_a_pasted_link_to_no_picture_leaves_no_file(offline: Answers, tmp_path: Path) -> None:
    offline.replies = {"example.org": NOTHING}
    dest = tmp_path / "cover.jpg"
    assert covers.link("https://example.org/blank.gif", dest) is None
    assert not dest.exists()


def test_an_exact_title_beats_apples_first_hit(offline: Answers, tmp_path: Path) -> None:
    """Apple ranks by what sells; the pack's own title is the one to keep."""
    offline.replies = {
        "itunes.apple.com": json.dumps(
            {
                "resultCount": 2,
                "results": [
                    {"trackName": "Wesh la fée : le coffret", "artworkUrl100": "https://x/wrong/100x100bb.jpg"},
                    {"trackName": "Wesh,  la fée !", "artworkUrl100": APPLE_ART},
                ],
            }
        ).encode(),
        "600x600bb": COVER,
    }
    covers.find(book(), tmp_path / "cover.jpg")
    assert "9791036383786" in offline.asked[-1], "the exact title's artwork, not the coffret's"


def test_the_author_narrows_the_search(offline: Answers, tmp_path: Path) -> None:
    offline.replies = {"itunes.apple.com": json.dumps({"results": []}).encode()}
    covers.find(book(source=None, author="Rachel Corenblit"), tmp_path / "cover.jpg")
    assert offline.query("itunes.apple.com")["term"] == ["Wesh la fée Rachel Corenblit"]


def test_without_an_isbn_the_title_and_author_are_asked(offline: Answers, tmp_path: Path) -> None:
    offline.replies = {
        "itunes.apple.com": json.dumps({"results": []}).encode(),
        "search.json": json.dumps({"docs": [{"cover_i": 12123878}]}).encode(),
        "b/id/12123878-L.jpg": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(source=None, author="Rachel Corenblit"), dest) == dest
    query = offline.query("search.json")
    assert query["title"] == ["Wesh la fée"]
    assert query["author"] == ["Rachel Corenblit"]
    assert offline.asked[-1] == "https://covers.openlibrary.org/b/id/12123878-L.jpg"


def test_a_book_with_neither_isbn_nor_title_asks_nothing(offline: Answers, tmp_path: Path) -> None:
    assert covers.find(book(source=None, identifier=None, title=""), tmp_path / "cover.jpg") is None
    assert offline.asked == []


def test_the_one_pixel_answer_is_no_cover(offline: Answers) -> None:
    # Open Library's "we have nothing" reply: a 1x1 GIF.
    offline.replies = {"-L.jpg": NOTHING}
    assert covers.fetch("https://covers.openlibrary.org/b/isbn/1-L.jpg") is None


def test_one_service_being_down_does_not_stop_the_others(offline: Answers, tmp_path: Path) -> None:
    """Apple answers for some books and refuses for others; the next source still runs."""
    offline.replies = {
        "itunes.apple.com": b"not json",
        "search.json": json.dumps({"docs": [{"cover_i": 7}]}).encode(),
        "b/id/7-L.jpg": COVER,
    }
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(source=None), dest) == dest


def test_an_unreachable_service_leaves_nothing_behind(offline: Answers, tmp_path: Path) -> None:
    offline.fail = True
    dest = tmp_path / "cover.jpg"
    assert covers.find(book(), dest) is None
    assert not dest.exists()


def test_the_pictures_a_pack_ships_are_the_ones_a_player_can_show(tmp_path: Path) -> None:
    """A pack's own folder, the biggest picture first, with no spacers and no text."""
    root = tmp_path / "pack"
    (root / "img").mkdir(parents=True)
    (root / "img" / "plate.png").write_bytes(b"\x89PNG" + b"p" * 900)
    (root / "cover.jpg").write_bytes(b"\xff\xd8\xff" + b"c" * 3000)
    (root / "spacer.gif").write_bytes(NOTHING)
    (root / "ncc.html").write_text("<html></html>", encoding="utf-8")
    assert covers.pictures(root) == [root / "cover.jpg", root / "img" / "plate.png"]


def test_the_lif_pictures_a_pack_ships_are_named_apart(tmp_path: Path) -> None:
    """A `.lif` is a picture only the launcher can open, so it is not one of `pictures`:
    it has to be redrawn before ffmpeg, Tk or the crop frame is asked to show it."""
    root = tmp_path / "pack"
    (root / "img").mkdir(parents=True)
    (root / "img" / "title.lif").write_bytes(b"liff" + b"\x00" * 900)
    (root / "img" / "empty.lif").write_bytes(NOTHING)
    (root / "cover.jpg").write_bytes(b"\xff\xd8\xff" + b"c" * 3000)
    assert covers.pictures(root) == [root / "cover.jpg"]
    assert covers.lif_pictures(root) == [root / "img" / "title.lif"]


def test_the_cover_a_pack_ships_is_the_picture_named_for_it(tmp_path: Path) -> None:
    """The rest of the folder is the images a player reads: one of those is not the cover."""
    root = tmp_path / "pack"
    root.mkdir()
    (root / "plate1.png").write_bytes(b"\x89PNG" + b"p" * 3000)
    (root / "jacket.jpeg").write_bytes(b"\xff\xd8\xff" + b"c" * 900)
    assert covers.in_pack(root) == root / "jacket.jpeg"


def test_a_pack_shipping_no_cover_answers_none(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    root.mkdir()
    (root / "plate1.png").write_bytes(b"\x89PNG" + b"p" * 900)
    (root / "notes.txt").write_text("read me", encoding="utf-8")
    assert covers.in_pack(root) is None
