"""Write a book back out as a DAISY 2.02 or DAISY 3 pack.

A 2.02 pack keeps its text and its table of contents in one `ncc.html`; every part gets
one `.smil` pairing the audio with the words it was read over, and one `.mp3`. A 3.x
pack splits the same book into a package document (`.opf`), an outline (`.ncx`), a
DTBook document holding the words, and the same one `.smil` and one `.mp3` per part,
written with the camelCase trim points a 3.x producer uses. Both are read back by
`extractor.py`.

The audio is the pack's own MP3 wherever its clips join whole, and this tool's own
spec — 128 kbps mono at 44.1 kHz — wherever a clip has to be trimmed or a chapter has
to be spoken.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from . import __version__, audio
from .extractor import AudioSegment, Book, Chapter, Span
from .telmi_builder import Announce, narrate
from .textfiles import digits

log = logging.getLogger(__name__)

XHTML = "http://www.w3.org/1999/xhtml"
XML_LANG = "http://www.w3.org/XML/1998/namespace"
FORMAT = "Daisy 2.02"
# The three documents a DAISY 3 pack is made of, and the Dublin Core they describe the
# book with. The 3.x package document keeps its own prefix for the DAISY-only fields
# (`dtb:duration`), which is the same namespace as its default one.
OPF = "http://www.daisy.org/z3986/2005/opf/"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
DTBOOK = "http://www.daisy.org/z3986/2005/dtbook/"
SMIL = "http://www.w3.org/2001/SMIL20/"
DUBLIN_CORE = "http://purl.org/dc/elements/1.1/"
FORMAT3 = "ANSI/NISO Z39.86-2005"
DTBOOK_VERSION = "2005-3"
# The manifest id the package document names as the book's own identifier.
UID = "dtb:uid"

# A chapter's length is measured twice: once off the file this tool wrote, once by
# adding up the trim points the pack gave its synced text. Joining whole MP3s keeps
# each file's own padding, so the chapter comes out a little longer than the clips it
# was made of — about 0.12 s per clip on this repo's reference pack. Further apart
# than that, the marks no longer say where the words are, and the chapter is written
# as one piece of audio.
_CLIP_SLACK = 0.25

# How far off a clip's own trim points a mark may sit and still be read as part of it:
# the reader merges back-to-back clips at this tolerance, so the same slack covers here.
_TRIM_EPSILON = 0.005


@dataclass(frozen=True)
class _Part:
    """One part's files, and the ids its NCC heading and its SMIL clips share."""

    stem: str
    title: str
    heading: str
    audio: Path
    smil: Path
    duration: float
    elapsed: float
    paragraphs: tuple[str, ...]
    marks: tuple[tuple[str, float, float], ...]


def _prefix(title: str) -> str:
    """The short name a DAISY pack prefixes its part files with: `gonrub0001.mp3`."""
    letters = "".join(character for character in title if character.isascii() and character.isalnum())
    return (letters[:6] or "book").lower()


def _clock(seconds: float, millis: bool = False) -> str:
    """`00:22:56`, or `00:00:07.197` with `millis`: the shape the timing metadata takes."""
    total_ms = round(seconds * 1000)
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, thousandths = divmod(rest, 1000)
    tail = f".{thousandths:03d}" if millis else ""
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{tail}"


def _npt(seconds: float) -> str:
    """A SMIL clip's place on its own audio: `npt=83.500s`."""
    return f"npt={max(0.0, seconds):.3f}s"


def _dur(seconds: float) -> str:
    """A SMIL `<seq>`'s length: `83.500s`."""
    return f"{max(0.0, seconds):.3f}s"


def _length(clip: Span | AudioSegment) -> float | None:
    """Seconds one synced clip plays: the pack's trim points, or the whole file."""
    if clip.begin is not None and clip.end is not None:
        return clip.end - clip.begin
    total = audio.duration(clip.src)
    if total is None:
        return None
    if clip.begin is not None:
        return total - clip.begin
    if clip.end is not None:
        return clip.end
    return total


def _timeline(chapter: Chapter) -> list[tuple[AudioSegment, float]]:
    """Each clip of the chapter's audio, and the second it starts at.

    Empty when a clip has no trim points and no readable length: a hole in the middle
    moves every clip after it, so none of them can be timed.
    """
    timeline: list[tuple[AudioSegment, float]] = []
    elapsed = 0.0
    for segment in chapter.segments:
        length = _length(segment)
        if length is None or length <= 0:
            return []
        timeline.append((segment, elapsed))
        elapsed += length
    return timeline


def _placed(span: Span, timeline: list[tuple[AudioSegment, float]]) -> tuple[float, float] | None:
    """Where one mark sits on the chapter's audio, when one of its clips carries it."""
    if span.begin is None or span.end is None:
        return None
    for segment, offset in timeline:
        if segment.src != span.src or segment.begin is None or segment.end is None:
            continue
        if segment.begin - _TRIM_EPSILON <= span.begin and span.end <= segment.end + _TRIM_EPSILON:
            return offset + span.begin - segment.begin, offset + span.end - segment.begin
    return None


def _synced(chapter: Chapter) -> list[tuple[str, float, float]]:
    """The pack's marks as (words, seconds from the chapter's start, seconds long).

    Empty when a mark has no words or no length to place it at: these trim points are
    the only clock this writer has, and a chapter it cannot time gets no sync.

    A mark is put where the pack put it on the chapter's audio, so the clips the pack
    left unmarked — its pauses — do not drag the marks after them early. A mark no
    clip of the chapter carries is laid after the last mark instead.
    """
    timeline = _timeline(chapter)
    marks: list[tuple[str, float, float]] = []
    for span in chapter.spans:
        words = span.text.strip()
        length = _length(span)
        if not words or length is None or length <= 0:
            return []
        previous = marks[-1] if marks else None
        placed = _placed(span, timeline)
        if placed is not None and previous is not None and placed[0] < previous[2]:
            placed = None
        if placed is None:
            begin = previous[2] if previous else 0.0
            placed = (begin, begin + length)
        if previous and previous[0] == words:
            # A pack that wrote one mark for a whole level repeats its heading on
            # every clip of that level: the words cover all of them.
            marks[-1] = (words, previous[1], max(previous[2], placed[1]))
            continue
        marks.append((words, placed[0], placed[1]))
    return marks


def _paragraphs(chapter: Chapter) -> list[str]:
    """The chapter's words when they cannot be timed: one line per paragraph."""
    return [line for line in (part.strip() for part in chapter.body.splitlines()) if line]


def _meta(parent: ElementTree.Element, name: str, content: str) -> None:
    ElementTree.SubElement(parent, "meta", {"name": name, "content": content})


def _book_meta(head: ElementTree.Element, book: Book) -> None:
    _meta(head, "dc:format", FORMAT)
    _meta(head, "dc:title", book.title)
    for name, value in (
        ("dc:creator", book.author),
        ("dc:publisher", book.publisher),
        ("dc:language", book.language),
        ("dc:identifier", book.identifier),
        ("dc:source", book.source),
        ("ncc:narrator", book.narrator),
    ):
        if value:
            _meta(head, name, value)
    _meta(head, "ncc:generator", f"daisy-convertor {__version__}")


def ncc(book: Book, front: _Part | None, parts: list[_Part], files: int) -> str:
    """The NCC: the book's metadata, its outline, and the text every SMIL points at."""
    ElementTree.register_namespace("", XHTML)
    root = ElementTree.Element(f"{{{XHTML}}}html")
    if book.language:
        root.set(f"{{{XML_LANG}}}lang", book.language)
    head = ElementTree.SubElement(root, f"{{{XHTML}}}head")
    ElementTree.SubElement(head, f"{{{XHTML}}}title").text = book.title
    _book_meta(head, book)
    _meta(head, "ncc:charset", "utf-8")
    _meta(head, "ncc:totalTime", _clock(sum(part.duration for part in [front, *parts] if part)))
    _meta(head, "ncc:tocItems", str(len(parts)))
    _meta(head, "ncc:depth", "2" if front is not None else "1")
    _meta(head, "ncc:files", str(files))
    _meta(head, "ncc:setInfo", "1 of 1")
    for name in ("ncc:footnotes", "ncc:sidebars", "ncc:pageNormal"):
        _meta(head, name, "0")

    body = ElementTree.SubElement(root, f"{{{XHTML}}}body")
    title = ElementTree.SubElement(body, f"{{{XHTML}}}h1", {"class": "title"})
    if front is not None:
        title.set("id", front.heading)
        link = ElementTree.SubElement(title, f"{{{XHTML}}}a", {"href": f"{front.smil.name}#{front.stem}"})
        link.text = book.title
    else:
        title.text = book.title
    for part in parts:
        heading = ElementTree.SubElement(body, f"{{{XHTML}}}h2", {"id": part.heading})
        link = ElementTree.SubElement(heading, f"{{{XHTML}}}a", {"href": f"{part.smil.name}#{part.stem}"})
        link.text = part.title
        for index, words in enumerate(part.paragraphs, start=1):
            ElementTree.SubElement(body, f"{{{XHTML}}}p", {"id": f"{part.stem}p{index}"}).text = words
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def smil(part: _Part) -> str:
    """One part's SMIL: its audio cut into the pieces the NCC's paragraphs were read over."""
    root = ElementTree.Element("smil")
    head = ElementTree.SubElement(root, "head")
    _meta(head, "dc:format", FORMAT)
    _meta(head, "ncc:generator", f"daisy-convertor {__version__}")
    _meta(head, "ncc:timeInThisSmil", _clock(part.duration, millis=True))
    _meta(head, "ncc:totalElapsedTime", _clock(part.elapsed, millis=True))
    body = ElementTree.SubElement(root, "body")
    seq = ElementTree.SubElement(body, "seq", {"id": part.stem, "dur": _dur(part.duration)})
    last = len(part.marks)
    for index, (words, begin, end) in enumerate(part.marks, start=1):
        par = ElementTree.SubElement(seq, "par", {"id": f"{part.stem}p{index}"})
        ElementTree.SubElement(
            par,
            "audio",
            {
                "src": part.audio.name,
                "clip-begin": _npt(begin),
                # The last paragraph holds to the end of the audio: the file is a
                # little longer than the clips it was joined from, and a reader
                # should not sit through that tail with nothing highlighted.
                "clip-end": _npt(part.duration if index == last else min(end, part.duration)),
            },
        )
        ElementTree.SubElement(par, "text", {"src": f"ncc.html#{part.stem}p{index}"})
    if not part.marks:
        par = ElementTree.SubElement(seq, "par", {"id": f"{part.stem}p1"})
        ElementTree.SubElement(
            par, "audio", {"src": part.audio.name, "clip-begin": _npt(0.0), "clip-end": _npt(part.duration)}
        )
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def _document(text: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{text}\n'


def _identifier(book: Book, prefix: str) -> str:
    """The uid a DAISY 3 package must name: the pack's own, or this tool's mark on it."""
    return book.identifier or f"daisy-convertor-{prefix}"


def smil3(part: _Part, text_name: str) -> str:
    """One part's SMIL, in the shape a DAISY 3 producer writes it.

    The trim points are clock times rather than `npt=` seconds, and the words are
    anchored in the pack's DTBook instead of the NCC.
    """
    ElementTree.register_namespace("", SMIL)
    root = ElementTree.Element(f"{{{SMIL}}}smil")
    head = ElementTree.SubElement(root, f"{{{SMIL}}}head")
    _meta(head, "dtb:generator", f"daisy-convertor {__version__}")
    _meta(head, "dtb:timeInThisSmil", _clock(part.duration, millis=True))
    _meta(head, "dtb:totalElapsedTime", _clock(part.elapsed, millis=True))
    body = ElementTree.SubElement(root, f"{{{SMIL}}}body")
    seq = ElementTree.SubElement(body, f"{{{SMIL}}}seq", {"id": part.stem, "dur": _clock(part.duration, millis=True)})
    last = len(part.marks)
    for index, (words, begin, end) in enumerate(part.marks, start=1):
        anchor = f"{part.stem}p{index}"
        par = ElementTree.SubElement(seq, f"{{{SMIL}}}par", {"id": anchor})
        ElementTree.SubElement(par, f"{{{SMIL}}}text", {"src": f"{text_name}#{anchor}"})
        ElementTree.SubElement(
            par,
            f"{{{SMIL}}}audio",
            {
                "src": part.audio.name,
                # The last paragraph holds to the end of the audio, as in the 2.02 SMIL.
                "clipBegin": _clock(begin, millis=True),
                "clipEnd": _clock(part.duration if index == last else min(end, part.duration), millis=True),
            },
        )
    if not part.marks:
        par = ElementTree.SubElement(seq, f"{{{SMIL}}}par", {"id": f"{part.stem}p1"})
        ElementTree.SubElement(
            par,
            f"{{{SMIL}}}audio",
            {"src": part.audio.name, "clipBegin": _clock(0.0, millis=True), "clipEnd": _clock(part.duration, millis=True)},
        )
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def dtbook(book: Book, parts: list[_Part]) -> str:
    """The DTBook: the book's words, each paragraph anchored for the SMIL that reads it."""
    ElementTree.register_namespace("", DTBOOK)
    root = ElementTree.Element(f"{{{DTBOOK}}}dtbook", {"version": DTBOOK_VERSION})
    if book.language:
        root.set(f"{{{XML_LANG}}}lang", book.language)
    head = ElementTree.SubElement(root, f"{{{DTBOOK}}}head")
    _meta(head, "dtb:generator", f"daisy-convertor {__version__}")
    for name, value in (
        ("dc:Title", book.title),
        ("dc:Creator", book.author),
        ("dc:Publisher", book.publisher),
        ("dc:Language", book.language),
    ):
        if value:
            _meta(head, name, value)

    book_element = ElementTree.SubElement(root, f"{{{DTBOOK}}}book")
    frontmatter = ElementTree.SubElement(book_element, f"{{{DTBOOK}}}frontmatter")
    ElementTree.SubElement(frontmatter, f"{{{DTBOOK}}}doctitle").text = book.title
    if book.author:
        ElementTree.SubElement(frontmatter, f"{{{DTBOOK}}}docauthor").text = book.author
    body = ElementTree.SubElement(book_element, f"{{{DTBOOK}}}bodymatter")
    for part in parts:
        level = ElementTree.SubElement(body, f"{{{DTBOOK}}}level1")
        ElementTree.SubElement(level, f"{{{DTBOOK}}}h1").text = part.title
        for index, words in enumerate(part.paragraphs, start=1):
            anchor = f"{part.stem}p{index}"
            ElementTree.SubElement(
                level,
                f"{{{DTBOOK}}}p",
                # `smilref` is how a DAISY 3 reader jumps from a paragraph to the audio
                # that was read over it.
                {"id": anchor, "smilref": f"{part.smil.name}#{anchor}"},
            ).text = words
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def ncx(book: Book, front: _Part | None, parts: list[_Part]) -> str:
    """The outline: the book's title and author, then one navPoint per chapter.

    The front matter is not a navPoint — a 3.x pack says it once, here in the header,
    as the clips that open the book.
    """
    ElementTree.register_namespace("", NCX)
    root = ElementTree.Element(f"{{{NCX}}}ncx", {"version": "2005-1"})
    if book.language:
        root.set(f"{{{XML_LANG}}}lang", book.language)
    head = ElementTree.SubElement(root, f"{{{NCX}}}head")
    _meta(head, "dtb:generator", f"daisy-convertor {__version__}")
    _meta(head, "dtb:depth", "1")
    _meta(head, "dtb:totalTime", _clock(sum(part.duration for part in [front, *parts] if part), millis=True))
    _meta(head, "dtb:totalPageCount", "0")
    _meta(head, "dtb:maxPageNumber", "0")

    title = ElementTree.SubElement(root, f"{{{NCX}}}docTitle")
    ElementTree.SubElement(title, f"{{{NCX}}}text").text = book.title
    if front is not None:
        ElementTree.SubElement(
            title,
            f"{{{NCX}}}audio",
            {
                "src": front.audio.name,
                "clipBegin": _clock(0.0, millis=True),
                # The whole of the front matter: this tool speaks the title and the
                # author in one piece, so it has no point to split them at.
                "clipEnd": _clock(front.duration, millis=True),
            },
        )
    if book.author:
        author = ElementTree.SubElement(root, f"{{{NCX}}}docAuthor")
        ElementTree.SubElement(author, f"{{{NCX}}}text").text = book.author

    nav_map = ElementTree.SubElement(root, f"{{{NCX}}}navMap")
    for order, part in enumerate(parts, start=1):
        point = ElementTree.SubElement(
            nav_map, f"{{{NCX}}}navPoint", {"class": "h1", "id": part.stem, "playOrder": str(order)}
        )
        label = ElementTree.SubElement(point, f"{{{NCX}}}navLabel")
        ElementTree.SubElement(label, f"{{{NCX}}}text").text = part.title
        ElementTree.SubElement(point, f"{{{NCX}}}content", {"src": f"{part.smil.name}#{part.stem}"})
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def opf(book: Book, front: _Part | None, parts: list[_Part], text_name: str, outline_name: str) -> str:
    """The package document: the book's metadata, and every file the pack is made of."""
    ElementTree.register_namespace("", OPF)
    ElementTree.register_namespace("dc", DUBLIN_CORE)
    root = ElementTree.Element(f"{{{OPF}}}package", {"version": "2005-1", "unique-identifier": UID})
    # The DAISY-only fields of a 3.x package sit in its own namespace, which ElementTree
    # would otherwise write unprefixed - and an unprefixed attribute has no namespace.
    root.set("xmlns:dtb", OPF)

    metadata = ElementTree.SubElement(root, f"{{{OPF}}}metadata")
    dc_metadata = ElementTree.SubElement(metadata, f"{{{OPF}}}dc-metadata")
    for name, value in (
        ("Title", book.title),
        ("Creator", book.author),
        ("Publisher", book.publisher),
        ("Language", book.language),
        ("Source", book.source),
    ):
        if value:
            ElementTree.SubElement(dc_metadata, f"{{{DUBLIN_CORE}}}{name}").text = value
    identifier = ElementTree.SubElement(dc_metadata, f"{{{DUBLIN_CORE}}}Identifier", {"id": UID})
    identifier.text = _identifier(book, _prefix(book.title))
    ElementTree.SubElement(dc_metadata, f"{{{DUBLIN_CORE}}}Format").text = FORMAT3
    if book.narrator:
        _meta(metadata, "dtb:narrator", book.narrator)
    _meta(metadata, "dtb:generator", f"daisy-convertor {__version__}")
    _meta(metadata, "dtb:depth", "1")
    _meta(metadata, "dtb:totalPageCount", "0")
    _meta(metadata, "dtb:maxPageNumber", "0")

    manifest = ElementTree.SubElement(root, f"{{{OPF}}}manifest")
    ElementTree.SubElement(
        manifest, f"{{{OPF}}}item", {"href": outline_name, "id": "ncx", "media-type": "application/x-dtbncx+xml"}
    )
    ElementTree.SubElement(
        manifest,
        f"{{{OPF}}}item",
        {"href": text_name, "id": "text", "media-type": "application/x-dtbook+xml", "dtb:id": "true"},
    )
    for part in [front, *parts]:
        if part is None:
            continue
        duration = _clock(part.duration, millis=True)
        ElementTree.SubElement(
            manifest,
            f"{{{OPF}}}item",
            {"href": part.smil.name, "id": f"smil-{part.stem}", "media-type": "application/smil+xml", "dtb:duration": duration},
        )
        ElementTree.SubElement(
            manifest,
            f"{{{OPF}}}item",
            {"href": part.audio.name, "id": f"audio-{part.stem}", "media-type": "audio/mpeg", "dtb:duration": duration},
        )

    spine = ElementTree.SubElement(root, f"{{{OPF}}}spine")
    ElementTree.SubElement(spine, f"{{{OPF}}}itemref", {"idref": "text"})
    ElementTree.indent(root)
    return _document(ElementTree.tostring(root, encoding="unicode"))


def _write(text: str, dest: Path) -> Path:
    dest.write_text(text, encoding="utf-8")
    return dest


def _record(chapter: Chapter, announce: Announce | None, dest: Path) -> float:
    """Put one chapter's audio on disk and say how long it came out at."""
    if chapter.segments:
        log.info("writing %s (%d audio clip group(s)) <- %s", dest.name, len(chapter.segments), chapter.title)
        audio.render(chapter.segments, dest)
    else:
        log.info("speaking %s (%d characters) <- %s", dest.name, len(chapter.body), chapter.title)
        narrate(chapter.body, announce, dest)
    return audio.duration(dest) or 0.0


def _parts(book: Book, announce: Announce | None, folder: Path) -> tuple[_Part | None, list[_Part]]:
    """Put the book's audio on disk, and describe every part the pack is made of."""
    prefix = _prefix(book.title)
    width = digits(len(book.chapters))
    front: _Part | None = None
    elapsed = 0.0
    if book.front_matter:
        stem = f"{prefix}0000"
        audio_file = folder / f"{stem}.mp3"
        audio.render(book.front_matter, audio_file)
        duration = audio.duration(audio_file) or 0.0
        front = _Part(
            stem=stem,
            title=book.title,
            heading=f"{prefix}h0",
            audio=audio_file,
            smil=folder / f"{stem}.smil",
            duration=duration,
            elapsed=elapsed,
            paragraphs=(),
            marks=(),
        )
        elapsed += duration

    parts: list[_Part] = []
    for index, chapter in enumerate(book.chapters, start=1):
        stem = f"{prefix}{index:0{width}}"
        audio_file = folder / f"{stem}.mp3"
        duration = _record(chapter, announce, audio_file)
        marks = _synced(chapter)
        slack = _CLIP_SLACK * max(1, len(chapter.segments))
        if not marks or abs(marks[-1][2] - duration) > slack:
            log.info("%s: its %d mark(s) do not cover the %s s of audio written for it", stem, len(marks), duration)
            marks = ()
        parts.append(
            _Part(
                stem=stem,
                title=chapter.title,
                heading=f"{prefix}h{index}",
                audio=audio_file,
                smil=folder / f"{stem}.smil",
                duration=duration,
                elapsed=elapsed,
                paragraphs=tuple(words for words, _, _ in marks) or tuple(_paragraphs(chapter)),
                marks=marks,
            )
        )
        elapsed += duration
    return front, parts


def export(book: Book, folder: Path, announce: Announce | None = None) -> list[Path]:
    """Write the book as a DAISY 2.02 pack in `folder`, and list the files written."""
    folder.mkdir(parents=True, exist_ok=True)
    front, parts = _parts(book, announce, folder)
    written: list[Path] = [part.audio for part in [front, *parts] if part is not None]
    for part in [front, *parts]:
        if part is not None:
            written.append(_write(smil(part), part.smil))
    written.append(_write(ncc(book, front, parts, len(written) + 1), folder / "ncc.html"))
    log.info("wrote %d chapter(s) as a %s pack", len(parts), FORMAT)
    return written


def export3(book: Book, folder: Path, announce: Announce | None = None) -> list[Path]:
    """Write the book as a DAISY 3 pack in `folder`, and list the files written."""
    folder.mkdir(parents=True, exist_ok=True)
    front, parts = _parts(book, announce, folder)
    prefix = _prefix(book.title)
    text_name = f"{prefix}.xml"
    outline_name = f"{prefix}.ncx"

    written: list[Path] = [part.audio for part in [front, *parts] if part is not None]
    for part in [front, *parts]:
        if part is not None:
            written.append(_write(smil3(part, text_name), part.smil))
    written.append(_write(dtbook(book, parts), folder / text_name))
    written.append(_write(ncx(book, front, parts), folder / outline_name))
    written.append(_write(opf(book, front, parts, text_name, outline_name), folder / f"{prefix}.opf"))
    log.info("wrote %d chapter(s) as a %s pack", len(parts), FORMAT3)
    return written
