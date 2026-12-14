"""Detector tests against synthetic packs; no network, no ffmpeg."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from daisy2telmi import flam_device
from daisy2telmi.detector import DaisyPackError, StoryPack, detect, find_story, open_pack

NCC = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml">
  <head>
    <title>Test</title>
    <meta name="dc:title" content="Test Book"/>
    <meta name="dc:format" content="Daisy 2.02"/>
  </head>
  <body>
    <h1 class="title" id="t1"><a href="a.smil#t1">Front</a></h1>
    <h1 id="c1"><a href="b.smil#c1">One</a></h1>
  </body>
</html>
"""

NCX = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2002/ncx/">
  <head><meta name="dc:title" content="Ncx Book"/></head>
  <navMap>
    <navPoint id="n1" playLevel="1"><text>One</text><content src="a.smil#n1"/></navPoint>
  </navMap>
</ncx>
"""

OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2006/01/opf" unique-identifier="uid">
  <metadata><dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">Opf Book</dc:title></metadata>
</package>
"""


def write_pack(root: Path, *, ncc: bool = True, opf: bool = False, ncx: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if ncc:
        (root / "ncc.html").write_text(NCC, encoding="utf-8")
    if opf:
        (root / "package.opf").write_text(OPF, encoding="utf-8")
    if ncx:
        (root / "book.ncx").write_text(NCX, encoding="utf-8")
    return root


def test_folder_with_ncc_is_detected(tmp_path: Path) -> None:
    pack = detect(write_pack(tmp_path / "book", opf=True))
    assert pack is not None
    assert pack.ncc is not None and pack.ncc.name == "ncc.html"
    assert pack.opf is not None and pack.opf.name == "package.opf"


def test_ncc_alone_is_enough_without_an_opf(tmp_path: Path) -> None:
    """The gon-ruby-mp3 fixture ships no package.opf at all."""
    pack = detect(write_pack(tmp_path / "book"))
    assert pack is not None
    assert pack.opf is None


def test_ncx_only_pack_is_detected(tmp_path: Path) -> None:
    pack = detect(write_pack(tmp_path / "book", ncc=False, ncx=True))
    assert pack is not None
    assert pack.toc_file is not None and pack.toc_file.name == "book.ncx"


def test_a_package_document_named_after_the_book_is_found(tmp_path: Path) -> None:
    """A DAISY 3 pack and an EPUB name their .opf after the book, never `package.opf`."""
    root = write_pack(tmp_path / "book", ncc=False, ncx=True)
    (root / "areyouready.opf").write_text(OPF, encoding="utf-8")
    pack = detect(tmp_path)
    assert pack is not None
    assert pack.opf is not None and pack.opf.name == "areyouready.opf"


def test_opf_without_a_toc_is_not_a_pack(tmp_path: Path) -> None:
    assert detect(write_pack(tmp_path / "book", ncc=False, opf=True)) is None


def test_random_folder_is_not_a_pack(tmp_path: Path) -> None:
    (tmp_path / "stuff").mkdir()
    (tmp_path / "stuff" / "readme.txt").write_text("hello", encoding="utf-8")
    assert detect(tmp_path / "stuff") is None


def test_pack_nested_one_level_below_the_search_root(tmp_path: Path) -> None:
    """Archives usually unpack into a single top-level folder."""
    write_pack(tmp_path / "gon-ruby-mp3")
    pack = detect(tmp_path)
    assert pack is not None
    assert pack.root.name == "gon-ruby-mp3"


def test_open_pack_reads_a_zip(tmp_path: Path) -> None:
    source = tmp_path / "book"
    write_pack(source, opf=True)
    archive = tmp_path / "book.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(source.rglob("*")):
            zf.write(file, file.relative_to(source))
    with open_pack(archive) as pack:
        assert pack.ncc is not None and pack.ncc.is_file()
        assert (pack.root / "ncc.html").read_text(encoding="utf-8").startswith("<?xml")


def test_a_pack_is_named_after_the_folder_it_lives_in(tmp_path: Path) -> None:
    source = tmp_path / "book"
    write_pack(source, opf=True)
    archive = tmp_path / "book.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(source.rglob("*")):
            zf.write(file, file.relative_to(source.parent))
    with open_pack(source) as folder, open_pack(archive) as packed:
        assert folder.folder == "book"
        assert packed.folder == "book"


def test_an_archive_holding_its_files_at_the_root_has_no_folder_of_its_own(tmp_path: Path) -> None:
    source = tmp_path / "book"
    write_pack(source, opf=True)
    archive = tmp_path / "book.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(source.rglob("*")):
            zf.write(file, file.relative_to(source))
    with open_pack(archive) as pack:
        assert pack.folder is None


def test_an_epub_spreading_its_files_over_the_archive_has_no_folder_of_its_own(tmp_path: Path) -> None:
    """A real .epub carries `mimetype` and `META-INF` at its root, with the book's own
    folder beside them; that folder is the format's, not a name the user gave."""
    archive = tmp_path / "book.epub"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("OEBPS/book.ncx", NCX)
        zf.writestr("OEBPS/book.opf", OPF)
    with open_pack(archive) as pack:
        assert pack.root.name == "OEBPS"
        assert pack.folder is None


def test_open_pack_reads_an_epub(tmp_path: Path) -> None:
    """An .epub is a .zip whose outline is an NCX, so the same reader takes it."""
    source = tmp_path / "book"
    write_pack(source, ncc=False, opf=True, ncx=True)
    archive = tmp_path / "book.epub"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(source.rglob("*")):
            zf.write(file, file.relative_to(source))
    with open_pack(archive) as pack:
        assert pack.ncc is None
        assert pack.ncx is not None and pack.ncx.is_file()


def test_open_pack_rejects_a_traversal_archive(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../ncc.html", NCC)
    with pytest.raises(DaisyPackError, match="escapes"):
        with open_pack(archive):
            pass


def test_open_pack_skips_macos_resource_forks(tmp_path: Path) -> None:
    archive = tmp_path / "book.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("book/ncc.html", NCC)
        zf.writestr("__MACOSX/book/._ncc.html", "junk")
        zf.writestr("book/._ncc.html", "junk")
    with open_pack(archive) as pack:
        assert pack.root is not None
        assert not any(p.name.startswith("._") for p in pack.root.iterdir())


def test_open_pack_rejects_a_missing_path(tmp_path: Path) -> None:
    with pytest.raises(DaisyPackError):
        with open_pack(tmp_path / "nope.zip"):
            pass


def test_open_pack_rejects_a_non_zip_file(tmp_path: Path) -> None:
    (tmp_path / "plain.zip").write_text("not an archive", encoding="utf-8")
    with pytest.raises(DaisyPackError, match="readable"):
        with open_pack(tmp_path / "plain.zip"):
            pass


def write_telmi_story(root: Path) -> Path:
    story = root / "story"
    for name in ("metadata.json", "nodes.json", "title.mp3", "title.png"):
        (story / name).parent.mkdir(parents=True, exist_ok=True)
        (story / name).write_bytes(b"x")
    return story


def test_find_story_recognises_a_story_folder(tmp_path: Path) -> None:
    story = write_telmi_story(tmp_path)
    assert find_story(tmp_path) == (story, "telmi")


def test_find_story_recognises_a_studio_archive(tmp_path: Path) -> None:
    story = tmp_path / "story"
    story.mkdir()
    (story / "story.json").write_text("{}", encoding="utf-8")
    assert find_story(tmp_path) == (story, "studio")


def test_find_story_ignores_a_pack_missing_a_marker(tmp_path: Path) -> None:
    write_telmi_story(tmp_path)
    (tmp_path / "story" / "nodes.json").unlink()
    assert find_story(tmp_path) is None


def write_flam_story(root: Path) -> Path:
    story = root / "story"
    for name in ("info.plain", "version", "script/nodes.lua"):
        (story / name).parent.mkdir(parents=True, exist_ok=True)
        (story / name).write_bytes(b"x")
    return story


def test_find_story_recognises_a_flam_pack_folder(tmp_path: Path) -> None:
    story = write_flam_story(tmp_path)
    assert find_story(tmp_path) == (story, "plain")


def test_find_story_ignores_a_flam_folder_without_its_graph(tmp_path: Path) -> None:
    write_flam_story(tmp_path)
    (tmp_path / "story" / "script" / "nodes.lua").unlink()
    assert find_story(tmp_path) is None


def test_a_story_folder_is_read_as_a_story(tmp_path: Path) -> None:
    story = write_telmi_story(tmp_path)
    with open_pack(tmp_path / "story") as pack:
        assert isinstance(pack, StoryPack)
        assert pack.layout == "telmi"
        assert pack.root == story
        assert pack.cover == story / "title.png"


def test_a_story_archive_is_read_as_a_story(tmp_path: Path) -> None:
    archive = tmp_path / "story.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for name in ("metadata.json", "nodes.json", "title.mp3", "title.png"):
            zf.writestr(f"story/{name}", "x")
    with open_pack(archive) as pack:
        assert isinstance(pack, StoryPack)
        assert pack.layout == "telmi"


def test_a_flam_archive_is_read_as_a_story(tmp_path: Path) -> None:
    archive = tmp_path / "story.pk"
    with zipfile.ZipFile(archive, "w") as zf:
        for name in ("info.plain", "version", "script/nodes.lua"):
            zf.writestr(f"story/{name}", "x")
    with open_pack(archive) as pack:
        assert isinstance(pack, StoryPack)
        assert pack.layout == "plain"
        assert pack.folder == "story"


FLAM_UUID = "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f708"
OTHER_UUID = "00112233-4455-6677-8899-aabbccddeeff"


def write_flam_card(root: Path, uuid: str = FLAM_UUID) -> Path:
    """A mounted Flam holding one story this tool wrote onto it."""
    device = flam_device.Device(
        "2.4.2", bytes.fromhex("0123456789abcd"), bytes(range(16)), bytes(range(16, 32))
    )
    card = root / "FLAM"
    story = card / "str" / uuid
    story.mkdir(parents=True)
    field = bytearray(126)
    field[0:2] = b"\x01\x00"
    field[2:0x32] = b"main: 2.4.2-1199".ljust(48, b"\x00")
    field[0x32 : 0x32 + 24] = b"0123456789abcd".ljust(24, b"\x00")
    field[0x4E : 0x4E + 16] = bytes(range(16))
    field[0x5E : 0x5E + 16] = bytes(range(16, 32))
    (card / ".mdf").write_bytes(bytes(field))
    for name, body in (
        ("info", "Le loup et le renard"),
        ("main.lsf", "return require('script/story.lua')"),
        ("script/nodes.lsf", "return {meta = {title = 'Le loup et le renard'}}"),
    ):
        (story / name).parent.mkdir(parents=True, exist_ok=True)
        (story / name).write_bytes(device.encrypt(body.encode("utf-8")))
    (story / "version").write_bytes(b"1")
    (story / "key").write_bytes(device.key_file)
    (story / "img").mkdir()
    (story / "img" / "thumbnail.lif").write_bytes(b"not a picture")
    return story


def test_find_story_recognises_a_story_installed_on_a_flam(tmp_path: Path) -> None:
    story = write_flam_card(tmp_path)
    assert find_story(tmp_path) == (story, "flam")


def test_a_story_on_a_flam_is_read_back_as_a_story(tmp_path: Path) -> None:
    story = write_flam_card(tmp_path)
    with open_pack(story) as pack:
        assert isinstance(pack, StoryPack)
        assert pack.layout == "plain"
        assert pack.folder == FLAM_UUID
        assert pack.root != story
        assert pack.root.joinpath("script", "nodes.lua").read_text(encoding="utf-8")
        assert not (pack.root / "key").exists()
        assert (pack.root / "uuid.bin").read_bytes() == bytes.fromhex(FLAM_UUID.replace("-", ""))


def test_a_flam_holding_one_story_is_read_back(tmp_path: Path) -> None:
    write_flam_card(tmp_path)
    with open_pack(tmp_path / "FLAM") as pack:
        assert pack.layout == "plain"
        assert pack.folder == FLAM_UUID


def test_a_flam_holding_two_stories_asks_which_one(tmp_path: Path) -> None:
    write_flam_card(tmp_path)
    (tmp_path / "FLAM" / "str" / OTHER_UUID).mkdir()
    with pytest.raises(DaisyPackError, match="2 stories"):
        with open_pack(tmp_path / "FLAM"):
            pass


def test_a_flam_story_copied_off_its_card_is_refused(tmp_path: Path) -> None:
    story = write_flam_card(tmp_path)
    loose = tmp_path / "loose" / story.name
    shutil.copytree(story, loose)
    with pytest.raises(DaisyPackError, match="card"):
        with open_pack(loose):
            pass


def test_a_flam_story_zipped_off_its_card_is_refused(tmp_path: Path) -> None:
    story = write_flam_card(tmp_path)
    archive = tmp_path / "story.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(story.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(story.parent))
    with pytest.raises(DaisyPackError, match="card"):
        with open_pack(archive):
            pass


def test_a_zipped_flam_card_is_read_back(tmp_path: Path) -> None:
    write_flam_card(tmp_path)
    card = tmp_path / "FLAM"
    archive = tmp_path / "card.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for file in sorted(card.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(card))
    with open_pack(archive) as pack:
        assert pack.layout == "plain"
        assert pack.folder == FLAM_UUID
        assert not (pack.root / "key").exists()


def test_a_cover_that_cannot_be_redrawn_is_dropped(tmp_path: Path) -> None:
    story = write_flam_story(tmp_path)
    (story / "img").mkdir()
    (story / "img" / "thumbnail.lif").write_bytes(b"not a picture")
    with open_pack(story) as pack:
        assert pack.cover is None


def test_the_cover_a_story_names_is_the_one_it_is_read_with(tmp_path: Path) -> None:
    story = write_telmi_story(tmp_path)
    (story / "cover.png").write_bytes(b"x")
    (story / "metadata.json").write_text('{"image": "cover.png"}', encoding="utf-8")
    with open_pack(story) as pack:
        assert pack.cover == story / "cover.png"
