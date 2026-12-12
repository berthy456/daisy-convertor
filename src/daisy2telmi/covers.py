"""The cover a DAISY audio pack does not carry.

A 2.02 pack has no image, but its metadata names the print book it was read
from: `dc:source` holds that book's ISBN. No one service has every book, so the
app asks four of them in order and keeps the first real picture. Each answers
with no key and with `Access-Control-Allow-Origin: *`, which is what lets the
web page ask the same questions - and each is asked from the machine the book is
on, so the quota a lookup spends is that machine's own.

isbndb.com carries covers for French titles the others miss, but its API needs a
paid key and its pages refuse anything but a browser. DuckDuckGo answers 403 to
anything but a browser too, so its image search is a link the user opens rather
than a result the app can show.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Union

from .extractor import PLACEHOLDERS

if TYPE_CHECKING:
    from .extractor import Book

log = logging.getLogger("daisy2telmi")

# The app and the web page ask the same services; saying who asks is what keeps
# the request welcome.
USER_AGENT = "daisy2telmi (+https://github.com/berthy456/daisy2telmi)"
# A service that has stopped answering should cost seconds, not half a minute:
# the same budget the web page gives each of its asks.
TIMEOUT = 8.0
# The whole lookup's ceiling. Four services, two asks each, every one of them
# stalled to its own timeout, is a minute of nothing happening on a machine that
# cannot reach any of them; the pack is opened on that machine either way.
BUDGET = 12.0
# Open Library answers a cover it does not have with a 1x1 GIF of 43 bytes.
PLACEHOLDER_BYTES = 200
# Apple serves its covers at any of a few sizes; 600 is the largest it gives
# without a key, and the Telmi screen is 480 across.
APPLE_ART_SIZE = "600x600bb"
# Google's thumbnails come at three sizes; 3 is the largest and the Telmi screen
# is 480 across.
GOOGLE_ZOOM = "zoom=3"

# Several words run together with no space is a folder name copied into the title
# field - `MaupassantUneVie` - rather than a title anyone catalogues.
_RUNNED_TOGETHER = re.compile(r"([a-zà-ÿ])([A-ZÀ-Ü])")


class CoverError(Exception):
    """The lookup could not be made, as opposed to made and answered with nothing."""


# What a source reads: a pack's own metadata, or the words the user typed in place
# of it. Both carry the same four fields.
Asked = Union["Book", "Words"]


def isbn_of(book: Asked) -> str | None:
    """The ISBN of the print book the pack was read from.

    DAISY puts it in `dc:source`. `dc:identifier` is the DAISY edition's own
    number (`FR-ADV-1310715633`), which no cover service knows, so it is only
    taken when it happens to be an ISBN.
    """
    for value in (book.source, book.identifier):
        # Digits, spaces and hyphens, and an X only as the last character: a DAISY
        # id such as `FR-ADV-1310715633` has letters in the middle and is not one.
        text = (value or "").strip().upper().removeprefix("URN:ISBN:")
        if not re.fullmatch(r"[0-9][0-9 -]*[0-9X]", text):
            continue
        digits = text.replace(" ", "").replace("-", "")
        if len(digits) == 13 and digits.isdigit():
            return digits
        if len(digits) == 10 and digits[:9].isdigit():
            return digits
    return None


def term(value: str | None) -> str:
    """A metadata value worth searching for, or the empty string.

    A pack's `dc:creator` is as likely to be a producer's filler as a name, and a
    title that runs several words together is the folder the pack was made from.
    Asking a catalogue for `Unknown` costs a request and answers nothing.
    """
    text = (value or "").strip()
    if text.casefold() in PLACEHOLDERS:
        return ""
    # The folder name is still made of the book's words: catalogues answer
    # `Maupassant Une Vie` and answer nothing to `MaupassantUneVie`.
    if " " not in text:
        text = _RUNNED_TOGETHER.sub(r"\1 \2", text)
    return text


def _openlibrary_isbn(book: Asked, within: float = TIMEOUT) -> str | None:
    """The exact answer: the print book's own ISBN, when the pack carries one.

    Nothing is asked here, so `within` is nothing to spend: the ISBN is the
    picture's own address, and the ask comes after it.
    """
    isbn = isbn_of(book)
    return f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg" if isbn else None


def _google_books_isbn(book: Asked, within: float = TIMEOUT) -> str | None:
    """The same ISBN, asked of the one catalogue that carries French editions Open
    Library has no record of at all.

    Its keyless quota is one day per machine, and a day spent answers 429 with no
    body to read: that is a service with no cover for this book, not a failure.
    """
    isbn = isbn_of(book)
    if not isbn:
        return None
    params = urllib.parse.urlencode({"q": f"isbn:{isbn}", "maxResults": "1"})
    body = _get(f"https://www.googleapis.com/books/v1/volumes?{params}", within)
    try:
        items = json.loads(body).get("items") or []
    except ValueError:
        # A day spent on its quota answers an error object rather than a result list.
        log.info("Google Books answered no result list for ISBN %s", isbn)
        return None
    if not items:
        return None
    thumbnail = ((items[0].get("volumeInfo") or {}).get("imageLinks") or {}).get("thumbnail")
    if not thumbnail:
        return None
    return thumbnail.replace("zoom=1", GOOGLE_ZOOM).replace("zoom=2", GOOGLE_ZOOM)


def _openlibrary_title(book: Asked, within: float = TIMEOUT) -> str | None:
    """No ISBN, or an ISBN Open Library has never heard of: ask by title and author."""
    title = term(book.title)
    if not title:
        return None
    params = {"title": title, "limit": "5", "fields": "cover_i"}
    author = term(book.author)
    if author:
        params["author"] = author
    body = _get(f"https://openlibrary.org/search.json?{urllib.parse.urlencode(params)}", within)
    try:
        docs = json.loads(body)["docs"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CoverError(f"Open Library answered an unreadable search: {exc}") from exc
    for doc in docs:
        cover = doc.get("cover_i")
        if cover:
            return f"https://covers.openlibrary.org/b/id/{int(cover)}-L.jpg"
    return None


def _apple_books(book: Asked, within: float = TIMEOUT) -> str | None:
    """Apple's book store, which lists titles Open Library has no record of at all.

    It cannot be asked by ISBN, only by words, so the title carries the weight
    and the author narrows it.
    """
    title = term(book.title)
    if not title:
        return None
    params = {
        "term": " ".join(value for value in (title, term(book.author)) if value),
        "media": "ebook",
        "limit": "5",
        "output": "json",
    }
    body = _get(f"https://itunes.apple.com/search?{urllib.parse.urlencode(params)}", within)
    try:
        results = json.loads(body)["results"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CoverError(f"Apple answered an unreadable search: {exc}") from exc
    best = _best_match(title, results)
    artwork = best.get("artworkUrl100") if best else None
    if not artwork:
        return None
    return artwork.replace("100x100bb", APPLE_ART_SIZE)


def _normal(text: str) -> str:
    """A title without the punctuation and case that differ between catalogues:
    the pack says `Wesh  la fée`, Apple says `Wesh, la fée`."""
    return re.sub(r"\W+", " ", text.casefold()).strip()


def _best_match(title: str, results: list) -> dict | None:
    """Apple ranks by what sells, not by what matches, so an exact title wins."""
    wanted = _normal(title)
    for item in results:
        if _normal(str(item.get("trackName") or "")) == wanted and wanted:
            return item
    return results[0] if results else None


# Best guess first: an ISBN is the book, a title is only a strong hint. Google
# comes second because it is the only one of the four asked by ISBN that carries
# the French editions Open Library has no record of. Each is given the seconds the
# lookup has left, so a service that has stopped answering spends only what is left
# of the lookup rather than a timeout of its own on top of the ones already spent.
SOURCES: tuple[tuple[str, Callable[[Asked, float], str | None]], ...] = (
    ("Open Library", _openlibrary_isbn),
    ("Google Books", _google_books_isbn),
    ("Apple Books", _apple_books),
    ("Open Library search", _openlibrary_title),
)


@dataclass(frozen=True)
class Words:
    """The four fields a source reads, filled from what the user typed: no ISBN,
    so only the two title searches and Apple run."""

    title: str
    author: str = ""
    source: str | None = None
    identifier: str | None = None


def fetch(url: str, within: float = TIMEOUT) -> bytes:
    """The picture at `url`, or None when the service has none for it."""
    body = _get(url, within)
    return body if len(body) > PLACEHOLDER_BYTES else None


def link(url: str, dest: Path) -> Path | None:
    """The picture the user pasted a link to, written where a found cover goes."""
    body = fetch(url)
    if body is None:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    return dest


# The pictures a player can show, whichever way the pack spells them.
PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
# A pack's folder carries the images its player reads beside the one that is the
# book's cover. The cover says so in its name.
_PACK_COVER = re.compile(r"cover|jacket|front|thumb", re.IGNORECASE)


def pictures(root: Path) -> list[Path]:
    """The pictures a pack's own folder holds, the biggest first.

    A service answers a cover it does not have with a 1x1 GIF, and a pack can
    carry a spacer of the same order: what is under this is not a picture.
    """
    found = [
        entry
        for entry in root.rglob("*")
        if entry.is_file() and entry.suffix.lower() in PICTURE_SUFFIXES and entry.stat().st_size > PLACEHOLDER_BYTES
    ]
    return sorted(found, key=lambda entry: entry.stat().st_size, reverse=True)


def lif_pictures(root: Path) -> list[Path]:
    """The pictures a Flam story's cards hold, named apart from `pictures`.

    A `.lif` is the launcher's own run-length format: ffmpeg, Tk and the crop tools read
    none of them, so each has to be redrawn as a PNG before it can be shown.
    """
    found = [
        entry
        for entry in root.rglob("*")
        if entry.is_file() and entry.suffix.lower() == ".lif" and entry.stat().st_size > PLACEHOLDER_BYTES
    ]
    return sorted(found, key=lambda entry: entry.stat().st_size, reverse=True)


def in_pack(root: Path) -> Path | None:
    """The cover a pack ships as one of its own files, or None when it ships none.

    Only a picture named after what it is counts: the rest of the folder is the
    images a player reads, and one of those is not the book's cover.
    """
    named = [entry for entry in pictures(root) if _PACK_COVER.search(entry.stem)]
    return named[0] if named else None


def find(book: Asked, dest: Path, budget: float = BUDGET) -> Path | None:
    """Ask each source in turn and keep the first real cover, or leave nothing behind.

    The answer is written rather than kept in memory because the rest of the
    converter takes a cover as a file, like the one a user picks.

    Every ask gets only the seconds the lookup has left, and the lookup stops
    asking once they are spent. A pack is opened on the machine it is on, whether
    or not that machine can reach these services, and a book no service has costs
    the same wait either way.
    """
    start = time.monotonic()
    for name, locate in SOURCES:
        left = budget - (time.monotonic() - start)
        if left <= 0:
            log.info("the cover lookup spent its %d seconds without an answer", int(budget))
            break
        try:
            url = locate(book, left)
            if url is None:
                continue
            body = fetch(url, budget - (time.monotonic() - start))
        except CoverError as exc:
            log.warning("%s: %s", name, exc)
            continue
        if body is None:
            continue
        log.info("cover from %s: %s", name, url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        return dest
    words = " ".join(value for value in (term(book.title), term(book.author)) if value)
    log.info("no cover for %s", words or "this pack")
    return None


def _get(url: str, within: float = TIMEOUT) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=min(TIMEOUT, within)) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CoverError(f"could not reach {url}: {exc}") from exc
