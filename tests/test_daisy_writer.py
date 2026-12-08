"""The DAISY 2.02 and DAISY 3 packs: their outline, the audio their paragraphs are read over, reading them back."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from daisy2telmi import audio, daisy_writer
from daisy2telmi.cli import main
from daisy2telmi.detector import open_pack
from daisy2telmi.extractor import AudioSegment, Book, Chapter, Span, extract

_PACK_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "gon-ruby-mp3.zip",
    Path("~/daisy/gon-ruby-mp3.zip").expanduser(),
)
PACK = next((p for p in _PACK_CANDIDATES if p.exists()), _PACK_CANDIDATES[-1])
requires_pack = pytest.mark.skipif(not PACK.exists(), reason=f"test pack missing: {PACK}")
requires_ffmpeg = pytest.mark.skipif(audio.ffmpeg_executable() is None, reason="ffmpeg not installed")

XHTML = "{http://www.w3.org/1999/xhtml}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def make_book(**overrides) -> Book:
    defaults = dict(
        title="Le loup et l'agneau",
        chapters=(),
        front_matter=(),
        author="Jean de La Fontaine",
        language="fr",
        publisher="ATDO",
        identifier="1234567890",
    )
    defaults.update(overrides)
    return Book(**defaults)


def make_chapter(clip: Path) -> Chapter:
    return Chapter(
        title="Un loup",
        segments=(AudioSegment(clip),),
        text="Un loup",
        body="Un loup dormait.\nIl rêvait.",
        spans=(Span("Un loup dormait.", clip, 0.0, 2.0), Span("Il rêvait.", clip, 2.0, 5.0)),
    )


def make_part(**overrides) -> daisy_writer._Part:
    defaults = dict(
        stem="loup001",
        title="Un loup",
        heading="louph1",
        audio=Path("loup001.mp3"),
        smil=Path("loup001.smil"),
        duration=5.0,
        elapsed=0.0,
        paragraphs=("Un loup dormait.", "Il rêvait."),
        marks=(("Un loup dormait.", 0.0, 2.0), ("Il rêvait.", 2.0, 5.0)),
    )
    defaults.update(overrides)
    return daisy_writer._Part(**defaults)


def metas(root: ElementTree.Element, prefix: str = XHTML) -> dict[str, str]:
    return {m.get("name"): m.get("content") for m in root.findall(f"{prefix}head/{prefix}meta")}


def test_the_part_files_are_named_after_the_titles_letters() -> None:
    assert daisy_writer._prefix("Gon Ruby no Kitsune") == "gonrub"
    assert daisy_writer._prefix("Le loup : chapitre 1") == "leloup"
    assert daisy_writer._prefix("ごんぎつね") == "book"


def test_the_times_are_written_the_way_a_daisy_pack_writes_them() -> None:
    assert daisy_writer._clock(1376.0) == "00:22:56"
    assert daisy_writer._clock(7.197, millis=True) == "00:00:07.197"
    assert daisy_writer._npt(83.5) == "npt=83.500s"
    assert daisy_writer._dur(7.197) == "7.197s"


def test_the_marks_are_laid_end_to_end_on_the_chapters_own_audio() -> None:
    chapter = Chapter(
        "Un loup",
        (),
        spans=(Span("Un loup dormait.", Path("c.mp3"), 0.0, 2.0), Span("Il rêvait.", Path("c.mp3"), 2.0, 5.0)),
    )
    assert daisy_writer._synced(chapter) == [("Un loup dormait.", 0.0, 2.0), ("Il rêvait.", 2.0, 5.0)]


def test_a_heading_repeated_on_every_clip_of_its_level_covers_them_all() -> None:
    chapter = Chapter(
        "Un loup",
        (),
        spans=(Span("Chapitre 1", Path("c.mp3"), 0.0, 1.0), Span("Chapitre 1", Path("c.mp3"), 1.0, 3.0)),
    )
    assert daisy_writer._synced(chapter) == [("Chapitre 1", 0.0, 3.0)]


def test_a_mark_without_words_or_length_leaves_the_chapter_unsynced() -> None:
    chapter = Chapter("Un loup", (), spans=(Span("Un loup dormait.", Path("c.mp3"), 0.0, 2.0), Span("", Path("c.mp3"), 2.0, 5.0)))
    assert daisy_writer._synced(chapter) == []


def test_a_pause_between_two_marks_leaves_the_second_where_the_pack_put_it() -> None:
    chapter = Chapter(
        "Un loup",
        (
            AudioSegment(Path("a.mp3"), 0.0, 5.0),
            AudioSegment(Path("pause.mp3"), 0.0, 3.0),
            AudioSegment(Path("b.mp3"), 0.0, 4.0),
        ),
        spans=(Span("Un loup dormait.", Path("a.mp3"), 0.0, 5.0), Span("Il rêvait.", Path("b.mp3"), 0.0, 4.0)),
    )
    assert daisy_writer._synced(chapter) == [("Un loup dormait.", 0.0, 5.0), ("Il rêvait.", 8.0, 12.0)]


def test_the_ncc_carries_the_book_and_its_outline() -> None:
    root = ElementTree.fromstring(daisy_writer.ncc(make_book(), None, [make_part()], files=3))
    assert root.tag == f"{XHTML}html"
    assert root.get(XML_LANG) == "fr"
    assert metas(root) == {
        "dc:format": "Daisy 2.02",
        "dc:title": "Le loup et l'agneau",
        "dc:creator": "Jean de La Fontaine",
        "dc:publisher": "ATDO",
        "dc:language": "fr",
        "dc:identifier": "1234567890",
        "ncc:generator": f"daisy-convertor {daisy_writer.__version__}",
        "ncc:charset": "utf-8",
        "ncc:totalTime": "00:00:05",
        "ncc:tocItems": "1",
        "ncc:depth": "1",
        "ncc:files": "3",
        "ncc:setInfo": "1 of 1",
        "ncc:footnotes": "0",
        "ncc:sidebars": "0",
        "ncc:pageNormal": "0",
    }


def test_the_ncc_is_one_xhtml_document_the_book_text_lives_in() -> None:
    text = daisy_writer.ncc(make_book(), None, [make_part()], files=3)
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"')
    root = ElementTree.fromstring(text)
    heading = root.find(f"{XHTML}body/{XHTML}h2")
    assert heading.get("id") == "louph1"
    assert heading.find(f"{XHTML}a").get("href") == "loup001.smil#loup001"
    assert heading.find(f"{XHTML}a").text == "Un loup"
    paragraphs = root.findall(f"{XHTML}body/{XHTML}p")
    assert [p.get("id") for p in paragraphs] == ["loup001p1", "loup001p2"]
    assert [p.text for p in paragraphs] == ["Un loup dormait.", "Il rêvait."]


def test_the_book_title_leads_to_its_own_audio_only_when_there_is_one() -> None:
    plain = ElementTree.fromstring(daisy_writer.ncc(make_book(), None, [], files=1))
    title = plain.find(f"{XHTML}body/{XHTML}h1")
    assert title.get("class") == "title"
    assert title.find(f"{XHTML}a") is None
    assert title.text == "Le loup et l'agneau"

    front = make_part(stem="loup0000", heading="louph0", audio=Path("loup0000.mp3"), smil=Path("loup0000.smil"))
    spoken = ElementTree.fromstring(daisy_writer.ncc(make_book(), front, [], files=3))
    link = spoken.find(f"{XHTML}body/{XHTML}h1/{XHTML}a")
    assert link.get("href") == "loup0000.smil#loup0000"
    assert spoken.find(f"{XHTML}body/{XHTML}h1").get("id") == "louph0"


def test_the_smil_pairs_each_paragraph_with_the_audio_it_was_read_over() -> None:
    root = ElementTree.fromstring(daisy_writer.smil(make_part()))
    assert root.find("head/meta").get("content") == "Daisy 2.02"
    assert metas(root, "")["ncc:timeInThisSmil"] == "00:00:05.000"
    assert metas(root, "")["ncc:totalElapsedTime"] == "00:00:00.000"
    seq = root.find("body/seq")
    assert seq.get("dur") == "5.000s"
    clips = seq.findall("par")
    assert [c.find("audio").get("src") for c in clips] == ["loup001.mp3", "loup001.mp3"]
    assert [c.find("audio").get("clip-begin") for c in clips] == ["npt=0.000s", "npt=2.000s"]
    assert [c.find("audio").get("clip-end") for c in clips] == ["npt=2.000s", "npt=5.000s"]
    assert [c.find("text").get("src") for c in clips] == ["ncc.html#loup001p1", "ncc.html#loup001p2"]


def test_the_second_part_says_where_it_starts_in_the_book() -> None:
    root = ElementTree.fromstring(daisy_writer.smil(make_part(elapsed=5.0)))
    assert metas(root, "")["ncc:totalElapsedTime"] == "00:00:05.000"


def test_the_last_paragraph_holds_to_the_end_of_the_audio() -> None:
    part = make_part(duration=5.4)
    clips = ElementTree.fromstring(daisy_writer.smil(part)).findall("body/seq/par")
    assert [c.find("audio").get("clip-end") for c in clips] == ["npt=2.000s", "npt=5.400s"]


def test_a_chapter_that_cannot_be_timed_is_written_as_one_piece_of_audio() -> None:
    par = ElementTree.fromstring(daisy_writer.smil(make_part(marks=(), paragraphs=()))).find("body/seq/par")
    assert par.find("text") is None
    assert par.find("audio").get("clip-begin") == "npt=0.000s"
    assert par.find("audio").get("clip-end") == "npt=5.000s"


def test_the_package_document_lists_every_file_the_pack_is_made_of() -> None:
    root = ElementTree.fromstring(daisy_writer.opf(make_book(), None, [make_part()], "loup.xml", "loup.ncx"))
    assert root.tag == f"{{{daisy_writer.OPF}}}package"
    assert root.get("unique-identifier") == daisy_writer.UID
    items = {i.get("href"): i.get("media-type") for i in root.iter(f"{{{daisy_writer.OPF}}}item")}
    assert items == {
        "loup.ncx": "application/x-dtbncx+xml",
        "loup.xml": "application/x-dtbook+xml",
        "loup001.smil": "application/smil+xml",
        "loup001.mp3": "audio/mpeg",
    }
    spine = [r.get("idref") for r in root.iter(f"{{{daisy_writer.OPF}}}itemref")]
    assert spine == ["text"]


def dc_fields(book: Book) -> dict[str, str]:
    """The package document's Dublin Core block, keyed by field name."""
    root = ElementTree.fromstring(daisy_writer.opf(book, None, [make_part()], "loup.xml", "loup.ncx"))
    block = root.find(f"{{{daisy_writer.OPF}}}metadata/{{{daisy_writer.OPF}}}dc-metadata")
    return {element.tag.split("}", 1)[1]: element.text for element in block}


def test_the_package_names_the_book_s_own_identifier_or_this_tool_s_mark() -> None:
    assert dc_fields(make_book())["Identifier"] == "1234567890"
    assert dc_fields(make_book(identifier=""))["Identifier"] == "daisy-convertor-leloup"


def test_the_package_says_which_book_it_is_and_who_reads_it() -> None:
    root = ElementTree.fromstring(daisy_writer.opf(make_book(narrator="Voix ATDO"), None, [make_part()], "loup.xml", "loup.ncx"))
    dc = dc_fields(make_book(narrator="Voix ATDO"))
    assert dc["Title"] == "Le loup et l'agneau"
    assert dc["Creator"] == "Jean de La Fontaine"
    assert dc["Publisher"] == "ATDO"
    assert dc["Language"] == "fr"
    assert dc["Format"] == daisy_writer.FORMAT3
    metas = {m.get("name"): m.get("content") for m in root.iter(f"{{{daisy_writer.OPF}}}meta")}
    assert metas["dtb:narrator"] == "Voix ATDO"


def test_the_outline_gives_one_navpoint_per_chapter_pointing_at_its_smil() -> None:
    second = make_part(stem="loup002", smil=Path("loup002.smil"), audio=Path("loup002.mp3"))
    root = ElementTree.fromstring(daisy_writer.ncx(make_book(), None, [make_part(), second]))
    points = root.findall(f".//{{{daisy_writer.NCX}}}navPoint")
    assert [p.get("class") for p in points] == ["h1", "h1"]
    assert [p.get("playOrder") for p in points] == ["1", "2"]
    assert [p.find(f"{{{daisy_writer.NCX}}}navLabel/{{{daisy_writer.NCX}}}text").text for p in points] == ["Un loup", "Un loup"]
    assert [p.find(f"{{{daisy_writer.NCX}}}content").get("src") for p in points] == ["loup001.smil#loup001", "loup002.smil#loup002"]
    assert root.get(XML_LANG) == "fr"


def test_the_front_matter_is_said_in_the_outline_s_header_not_as_a_chapter() -> None:
    front = make_part(stem="loup0000", audio=Path("loup0000.mp3"), smil=Path("loup0000.smil"))
    root = ElementTree.fromstring(daisy_writer.ncx(make_book(), front, [make_part()]))
    clip = root.find(f"{{{daisy_writer.NCX}}}docTitle/{{{daisy_writer.NCX}}}audio")
    assert clip.get("src") == "loup0000.mp3"
    assert clip.get("clipBegin") == "00:00:00.000"
    assert clip.get("clipEnd") == "00:00:05.000"
    assert len(root.findall(f".//{{{daisy_writer.NCX}}}navPoint")) == 1
    assert root.find(f"{{{daisy_writer.NCX}}}docAuthor/{{{daisy_writer.NCX}}}text").text == "Jean de La Fontaine"


def test_the_dtbook_holds_the_book_s_words_each_anchored_for_its_audio() -> None:
    root = ElementTree.fromstring(daisy_writer.dtbook(make_book(), [make_part()]))
    assert root.get("version") == daisy_writer.DTBOOK_VERSION
    assert root.get(XML_LANG) == "fr"
    paragraphs = root.findall(f".//{{{daisy_writer.DTBOOK}}}p")
    assert [p.text for p in paragraphs] == ["Un loup dormait.", "Il rêvait."]
    assert [p.get("id") for p in paragraphs] == ["loup001p1", "loup001p2"]
    assert [p.get("smilref") for p in paragraphs] == ["loup001.smil#loup001p1", "loup001.smil#loup001p2"]
    assert root.find(f".//{{{daisy_writer.DTBOOK}}}doctitle").text == "Le loup et l'agneau"
    assert root.find(f".//{{{daisy_writer.DTBOOK}}}docauthor").text == "Jean de La Fontaine"


def test_the_daisy_3_smil_anchors_its_words_in_the_dtbook() -> None:
    pairs = ElementTree.fromstring(daisy_writer.smil3(make_part(), "loup.xml")).findall(f".//{{{daisy_writer.SMIL}}}par")
    assert [p.find(f"{{{daisy_writer.SMIL}}}text").get("src") for p in pairs] == ["loup.xml#loup001p1", "loup.xml#loup001p2"]
    clips = [p.find(f"{{{daisy_writer.SMIL}}}audio") for p in pairs]
    assert [c.get("src") for c in clips] == ["loup001.mp3", "loup001.mp3"]
    assert [c.get("clipBegin") for c in clips] == ["00:00:00.000", "00:00:02.000"]
    assert [c.get("clipEnd") for c in clips] == ["00:00:02.000", "00:00:05.000"]


def test_a_chapter_that_cannot_be_timed_still_gets_one_clip_in_the_daisy_3_smil() -> None:
    par = ElementTree.fromstring(daisy_writer.smil3(make_part(marks=(), paragraphs=()), "loup.xml")).find(f".//{{{daisy_writer.SMIL}}}par")
    assert par.find(f"{{{daisy_writer.SMIL}}}text") is None
    assert par.find(f"{{{daisy_writer.SMIL}}}audio").get("clipBegin") == "00:00:00.000"
    assert par.find(f"{{{daisy_writer.SMIL}}}audio").get("clipEnd") == "00:00:05.000"


@requires_ffmpeg
def test_the_pack_is_the_parts_the_book_has_one_mp3_and_one_smil_each(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp3"
    audio.render_silence(clip, 5.0)
    book = make_book(chapters=(make_chapter(clip),))
    folder = tmp_path / "pack"
    written = daisy_writer.export(book, folder)
    assert sorted(p.name for p in written) == ["leloup001.mp3", "leloup001.smil", "ncc.html"]
    assert all(p.parent == folder for p in written)
    assert (folder / "leloup001.mp3").stat().st_size > 0
    assert (folder / "ncc.html").read_text(encoding="utf-8").count("<p id=") == 2


@requires_ffmpeg
def test_the_parts_are_numbered_wide_enough_for_the_book_they_belong_to(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp3"
    audio.render_silence(clip, 1.0)
    chapter = Chapter("Un loup", (AudioSegment(clip),), body="Un loup dormait.")
    book = make_book(chapters=(chapter,) * 4)
    written = daisy_writer.export(book, tmp_path / "pack")
    assert sorted(p.stem for p in written if p.suffix == ".mp3") == ["leloup001", "leloup002", "leloup003", "leloup004"]


def test_a_part_with_neither_audio_nor_words_gets_no_part_of_its_own(tmp_path: Path, monkeypatch) -> None:
    """A story pack read back carries parts that say nothing: their pictures, their
    inventory changes and their choices are parts of the game, but a DAISY part is an
    audio file with a heading, and this one has no audio to write."""

    def record(_chapter, _announce, dest: Path) -> float:
        dest.write_bytes(b"\xff\xfb")
        return 4.0

    monkeypatch.setattr(daisy_writer, "_record", record)
    chapters = (
        Chapter("Le loup", (AudioSegment(tmp_path / "a.mp3"),), body="Un loup dormait."),
        Chapter("Le carrefour", ()),
        Chapter("Le lion", (AudioSegment(tmp_path / "b.mp3"),), body="Un lion dormait."),
    )
    written = daisy_writer.export(make_book(chapters=chapters), tmp_path / "pack")

    assert sorted(p.stem for p in written if p.suffix == ".mp3") == ["leloup001", "leloup002"]


def test_a_chapter_whose_marks_stop_short_of_its_audio_is_written_without_sync(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    def record(_chapter, _announce, dest: Path) -> float:
        dest.write_bytes(b"\xff\xfb")
        return 20.0

    monkeypatch.setattr(daisy_writer, "_record", record)
    chapter = Chapter(
        "Un loup",
        (),
        body="Un loup dormait.\nIl rêvait.",
        spans=(Span("Un loup dormait.", Path("c.mp3"), 0.0, 2.0), Span("Il rêvait.", Path("c.mp3"), 2.0, 3.0)),
    )
    with caplog.at_level(logging.INFO):
        daisy_writer.export(make_book(chapters=(chapter,)), tmp_path / "pack")
    assert "do not cover" in caplog.text
    root = ElementTree.fromstring((tmp_path / "pack" / "leloup001.smil").read_text(encoding="utf-8"))
    assert root.find("body/seq/par/text") is None
    assert root.find("body/seq/par/audio").get("clip-end") == "npt=20.000s"


def test_a_chapter_with_a_pause_inside_it_is_still_written_with_sync(tmp_path: Path, monkeypatch) -> None:
    def record(_chapter, _announce, dest: Path) -> float:
        dest.write_bytes(b"\xff\xfb")
        return 12.36

    monkeypatch.setattr(daisy_writer, "_record", record)
    chapter = Chapter(
        "Un loup",
        (
            AudioSegment(Path("a.mp3"), 0.0, 5.0),
            AudioSegment(Path("pause.mp3"), 0.0, 3.0),
            AudioSegment(Path("b.mp3"), 0.0, 4.0),
        ),
        body="Un loup dormait.\nIl rêvait.",
        spans=(Span("Un loup dormait.", Path("a.mp3"), 0.0, 5.0), Span("Il rêvait.", Path("b.mp3"), 0.0, 4.0)),
    )
    daisy_writer.export(make_book(chapters=(chapter,)), tmp_path / "pack")
    root = ElementTree.fromstring((tmp_path / "pack" / "leloup001.smil").read_text(encoding="utf-8"))
    clips = [par.find("audio") for par in root.findall("body/seq/par")]
    assert [clip.get("clip-begin") for clip in clips] == ["npt=0.000s", "npt=8.000s"]
    assert root.findall("body/seq/par/text") != []


def test_a_long_chapter_may_run_past_the_slack_of_a_short_one(tmp_path: Path, monkeypatch) -> None:
    def record(_chapter, _announce, dest: Path) -> float:
        dest.write_bytes(b"\xff\xfb")
        return 410.38

    monkeypatch.setattr(daisy_writer, "_record", record)
    spans = tuple(Span(f"s{index}", Path("c.mp3"), index * 1.0, index * 1.0 + 1.0) for index in range(409))
    chapter = Chapter("Un loup", (AudioSegment(Path("c.mp3")),) * 9, body="Un loup dormait.", spans=spans)
    daisy_writer.export(make_book(chapters=(chapter,)), tmp_path / "pack")
    root = ElementTree.fromstring((tmp_path / "pack" / "leloup001.smil").read_text(encoding="utf-8"))
    assert root.find("body/seq/par/text") is not None


@requires_pack
def test_the_cli_writes_the_pack_and_zips_it_under_the_books_name(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy2", "--announce", "off"]) == 0
    folder = tmp_path / "ごんぎつね"
    assert (folder / "ncc.html").exists()
    assert sorted(p.stem for p in folder.glob("*.mp3")) == ["book0000", "book001", "book002", "book003", "book004", "book005", "book006"]
    with zipfile.ZipFile(tmp_path / "ごんぎつね-daisy2.zip") as archive:
        names = archive.namelist()
    assert "ごんぎつね/ncc.html" in names
    assert sum(1 for name in names if name.endswith(".mp3")) == 7


@requires_pack
def test_the_pack_written_here_reads_back_as_the_book_it_came_from(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy2", "--announce", "off"]) == 0
    with open_pack(PACK) as pack:
        original = extract(pack, "chapter")
    with open_pack(tmp_path / "ごんぎつね") as pack:
        written = extract(pack, "chapter")
    assert written.title == original.title
    assert written.author == original.author
    assert written.language == original.language
    assert written.publisher == original.publisher
    assert written.identifier == original.identifier
    assert written.narrator == original.narrator
    assert [c.title for c in written.chapters] == [c.title for c in original.chapters]
    assert [c.body for c in written.chapters] == [c.body for c in original.chapters]
    assert [[s.text for s in c.spans] for c in written.chapters] == [[s.text for s in c.spans] for c in original.chapters]
    assert [len(c.spans) for c in written.chapters] == [len(c.spans) for c in original.chapters]


@requires_pack
def test_the_pack_reads_back_at_a_cut_below_its_chapters(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy2", "--announce", "off"]) == 0
    with open_pack(PACK) as pack:
        original = extract(pack, "sentence")
    with open_pack(tmp_path / "ごんぎつね") as pack:
        written = extract(pack, "sentence")
    assert len(written.chapters) == len(original.chapters)
    assert [c.body for c in written.chapters] == [c.body for c in original.chapters]


@requires_pack
@requires_ffmpeg
def test_the_pack_reexports_without_touching_its_audio(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert main([str(PACK), str(first), "--format", "daisy2", "--announce", "off"]) == 0
    assert main([str(first / "ごんぎつね"), str(second), "--format", "daisy2", "--announce", "off"]) == 0
    for clip in (first / "ごんぎつね").glob("*.mp3"):
        assert (second / "ごんぎつね" / clip.name).read_bytes() == clip.read_bytes()


@requires_pack
@requires_ffmpeg
def test_the_zipped_pack_is_not_named_after_the_tag_that_zipped_it(tmp_path: Path) -> None:
    """The zip's own name is the only readable thing a Japanese-titled pack leaves,
    and its `-daisy2` tag is not part of the book's name."""
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert main([str(PACK), str(first), "--format", "daisy2", "--announce", "off"]) == 0
    assert main([str(first / "ごんぎつね-daisy2.zip"), str(second), "--announce", "off"]) == 0
    story = next(second.iterdir())
    assert story.name.startswith("_00_story_")


@requires_pack
@requires_ffmpeg
def test_an_archive_without_a_folder_of_its_own_is_named_after_itself(tmp_path: Path) -> None:
    """A pack whose files sit at the archive's root has no folder to fall back to, so
    its own name is used - never the temporary folder it was unpacked into."""
    with zipfile.ZipFile(PACK) as source:
        flat = tmp_path / "gon-flat.zip"
        with zipfile.ZipFile(flat, "w") as out:
            for name in source.namelist():
                if not name.endswith("/"):
                    out.writestr(name.split("/", 1)[-1], source.read(name))
    out_dir = tmp_path / "out"
    assert main([str(flat), str(out_dir), "--announce", "off"]) == 0
    story = next(out_dir.iterdir())
    assert story.name.startswith("_00_gon-flat_")


@requires_pack
def test_the_cli_writes_a_daisy_3_pack_and_zips_it_under_the_books_name(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy3", "--announce", "off"]) == 0
    folder = tmp_path / "ごんぎつね"
    assert sorted(p.name for p in folder.iterdir() if p.suffix in (".opf", ".ncx", ".xml")) == [
        "book.ncx",
        "book.opf",
        "book.xml",
    ]
    assert sorted(p.stem for p in folder.glob("*.mp3")) == [
        "book0000",
        "book001",
        "book002",
        "book003",
        "book004",
        "book005",
        "book006",
    ]
    with zipfile.ZipFile(tmp_path / "ごんぎつね-daisy3.zip") as archive:
        names = archive.namelist()
    assert "ごんぎつね/book.opf" in names
    assert "ごんぎつね/book.xml" in names
    assert sum(1 for name in names if name.endswith(".mp3")) == 7


@requires_pack
def test_the_daisy_3_pack_reads_back_as_the_book_it_came_from(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy3", "--announce", "off"]) == 0
    with open_pack(PACK) as pack:
        original = extract(pack, "chapter")
    with open_pack(tmp_path / "ごんぎつね") as pack:
        written = extract(pack, "chapter")
    assert written.title == original.title
    assert written.author == original.author
    assert written.language == original.language
    assert written.publisher == original.publisher
    assert written.narrator == original.narrator
    # A 3.x package must name an identifier, so a pack that carries none gets this tool's mark.
    assert written.identifier == (original.identifier or f"daisy-convertor-{daisy_writer._prefix(original.title)}")
    assert [c.title for c in written.chapters] == [c.title for c in original.chapters]
    assert [c.body for c in written.chapters] == [c.body for c in original.chapters]
    assert [[s.text for s in c.spans] for c in written.chapters] == [[s.text for s in c.spans] for c in original.chapters]
    assert [len(c.spans) for c in written.chapters] == [len(c.spans) for c in original.chapters]


@requires_pack
def test_the_daisy_3_pack_reads_back_at_a_cut_below_its_chapters(tmp_path: Path) -> None:
    assert main([str(PACK), str(tmp_path), "--format", "daisy3", "--announce", "off"]) == 0
    with open_pack(PACK) as pack:
        original = extract(pack, "sentence")
    with open_pack(tmp_path / "ごんぎつね") as pack:
        written = extract(pack, "sentence")
    assert len(written.chapters) == len(original.chapters)
    assert [c.body for c in written.chapters] == [c.body for c in original.chapters]
