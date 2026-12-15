"""Locate DAISY 2.02, DAISY 3 and EPUB books, on disk or inside a .zip or .epub archive."""

from __future__ import annotations

import json
import tempfile
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

from . import flam_device, lif

_MAX_SEARCH_DEPTH = 4


class DaisyPackError(RuntimeError):
    """Raised when the input is not a usable DAISY or EPUB pack."""


@dataclass(frozen=True)
class DaisyPack:
    """A located pack. `root` is the folder holding every file the book links to.

    `folder` is that folder's name as the user sees it, or None when the archive has no
    folder of its own: there the only readable name is the archive's own.
    """

    root: Path
    ncc: Path | None = None
    opf: Path | None = None
    ncx: Path | None = None
    folder: str | None = None

    @property
    def toc_file(self) -> Path | None:
        """Table of contents source, preferring the NCC."""
        return self.ncc or self.ncx


@dataclass(frozen=True)
class StoryPack(DaisyPack):
    """A story this tool already wrote, read back in.

    `layout` is which story layout the folder uses — Telmi's own, the STUdio archive a
    Lunii takes, the four tables a Lunii story is written from, the `.plain.pk` a Flam
    reads, that same story still on the card ("flam"), or the export a Yoto card's
    servers gave back — and `cover` the picture it carries, which its cards were drawn
    over.
    """

    layout: str = "telmi"
    cover: Path | None = None


def child_ci(directory: Path, name: str) -> Path | None:
    """Find a child file by name, ignoring case (packs vary by producer)."""
    wanted = name.lower()
    for entry in directory.iterdir():
        if entry.is_file() and entry.name.lower() == wanted:
            return entry
    return None


def _scan(directory: Path, max_depth: int = _MAX_SEARCH_DEPTH) -> DaisyPack | None:
    """Breadth-first search for a folder that contains a DAISY table of contents."""
    frontier = [directory]
    depth = 0
    while frontier and depth <= max_depth:
        for current in frontier:
            ncc = child_ci(current, "ncc.html")
            ncx = next((p for p in sorted(current.glob("*.ncx")) if p.is_file()), None)
            if ncc is None and ncx is None:
                continue
            # A 2.02 pack names its package document `package.opf`; a 3.x one and an
            # EPUB name it after the book, so any .opf beside the outline will do.
            opf = child_ci(current, "package.opf") or next(
                (p for p in sorted(current.glob("*.opf")) if p.is_file()), None
            )
            return DaisyPack(root=current, ncc=ncc, opf=opf, ncx=ncx)
        frontier = [p for d in frontier for p in sorted(d.iterdir()) if p.is_dir()]
        depth += 1
    return None


def detect(path: Path) -> DaisyPack | None:
    """Return the pack inside `path` (a folder), or None if it holds no DAISY book."""
    if not path.is_dir():
        return None
    pack = _scan(path)
    return None if pack is None else replace(pack, folder=pack.root.name)


# Telmi-Sync's readStoryMetadata() deletes a story folder missing one of these files.
_TELMI_MARKERS = ("metadata.json", "nodes.json", "title.mp3", "title.png")
# STUdio's own archive: one JSON graph, and the assets it names.
_STUDIO_MARKER = "story.json"
# The Flam launcher's pack: what it lists the story under, and the Lua graph it runs.
_PLAIN_MARKERS = ("info.plain", "version")
_PLAIN_GRAPH = "script/nodes.lua"
# The same launcher running a story the store sold it: the launcher's own `main.lua` and the
# story's Lua under `script/`, where a pack this tool wrote keeps its graph.
_PLAIN_MAIN = "main.lua"
# The story a Lunii's own tools wrote: its stage records, and the stage index beside them. A
# Flam card holds the same folder, with the index ciphered under the name `li` instead.
_LUNII_RECORDS = "ni"
_LUNII_INDEX = "li.plain"
# A Yoto export: the card's own JSON beside the audio its player fetched. The card is a
# link, not a container, so this is the only shape a Yoto story arrives in.
YOTO_DATA_DIR = "data"
YOTO_AUDIO_DIR = "audio"
YOTO_COVER_DIR = "cover"
YOTO_CARD_FILES = ("card-data.json", "resolved-card-data.json", "simplified-card-data.json")


def _story_layout(directory: Path) -> str | None:
    """Which story layout this folder holds: "telmi", "studio", "plain", "flam-store",
    "lunii", "flam", "yoto", or None.

    "flam" is the story as it sits on the card: the same pack, with its scripts and its
    `info` encrypted under the card's keys and renamed `.lsf`. "flam-store" is a story the
    Flam store sold, decrypted: the launcher runs it from its own Lua instead of the graph
    this tool writes. "lunii" is a story the Lunii's own tools wrote, whether a pack holds
    its tables plain or the card holds them ciphered.
    """
    names = {p.name.lower() for p in directory.iterdir() if p.is_file()}
    if _STUDIO_MARKER in names:
        return "studio"
    if all(marker in names for marker in _TELMI_MARKERS):
        return "telmi"
    if all(marker in names for marker in _PLAIN_MARKERS):
        if (directory / _PLAIN_GRAPH).is_file():
            return "plain"
        if (directory / _PLAIN_MAIN).is_file():
            return "flam-store"
    if (directory / _LUNII_RECORDS).is_file() and (directory / _LUNII_INDEX).is_file():
        return "lunii"
    if (directory / YOTO_AUDIO_DIR).is_dir() and any(
        (directory / YOTO_DATA_DIR / name).is_file() for name in YOTO_CARD_FILES
    ):
        return "yoto"
    if flam_device.is_story_folder(directory):
        return "flam"
    return None


def _story_cover(root: Path, layout: str) -> Path | None:
    """The picture the story's own cards were drawn over.

    metadata.json names it; a story written by hand does not always, so the two names
    this tool writes are tried after it.
    """
    if layout in ("plain", "flam", "flam-store"):
        # The pack holds the cover only as the two cards it was drawn into; the story's own
        # card is the bigger of them, and a story the store sold keeps the picture its own
        # story list draws for it under the same name.
        for name in ("img/thumbnail.lif", "img/title_card.lif", "img/title.lif"):
            found = root / name
            if found.is_file():
                return found
        return None
    if layout == "lunii":
        # The card lists the story under the thumbnail its own story menu draws; a pack this
        # tool wrote keeps no cover of its own, only the cover stage's picture in the tables.
        found = root / "img" / "thumbnail.lif"
        if found.is_file():
            return found
        return child_ci(root, "_thumbnail.png")
    if layout == "studio":
        return child_ci(root, "thumbnail.png")
    if layout == "yoto":
        # The export keeps the card's sleeve on its own, under `cover/`.
        folder = root / YOTO_COVER_DIR
        if not folder.is_dir():
            return None
        return next(
            (p for p in sorted(folder.iterdir()) if p.is_file() and not p.name.startswith(".")),
            None,
        )
    named: str | None = None
    metadata = child_ci(root, "metadata.json")
    if metadata is not None:
        try:
            image = json.loads(metadata.read_text(encoding="utf-8")).get("image")
        except (OSError, ValueError):
            image = None
        named = image if isinstance(image, str) else None
    for name in (named, "cover.png", "title.png"):
        found = child_ci(root, name) if name else None
        if found is not None:
            return found
    return None


def find_story(path: Path, max_depth: int = _MAX_SEARCH_DEPTH) -> tuple[Path, str] | None:
    """Find a folder that is already a story, and which layout it uses.

    Worth detecting separately: such an input is this tool's own output, so it can be
    read back into the same part list a DAISY pack gives.
    """
    if not path.is_dir():
        return None
    frontier = [path]
    depth = 0
    while frontier and depth <= max_depth:
        for current in frontier:
            layout = _story_layout(current)
            if layout is not None:
                return current, layout
        frontier = [p for d in frontier for p in sorted(d.iterdir()) if p.is_dir()]
        depth += 1
    return None


def _flam_story(path: Path) -> tuple[Path, str] | None:
    """The card and the story to read back, when the input is a Flam card or one story on it.

    A card holds every story the user installed: naming the card is not enough to know
    which one to open, so the story folder has to be named instead.
    """
    if flam_device.is_flam(path):
        uuids = flam_device.story_folders(path)
        if len(uuids) == 1:
            return path, uuids[0]
        if uuids:
            raise DaisyPackError(
                f"{path} holds {len(uuids)} stories: open the folder of the one you want"
            )
        return None
    card = flam_device.card_of(path)
    if card is not None and flam_device.is_uuid(path.name):
        return card, path.name
    return None


@contextmanager
def _flam_pack(card: Path, uuid: str) -> Iterator[StoryPack]:
    """The story as it sits on the card, decrypted into a pack folder this tool owns.

    The card is not ours to write into, and its scripts are not ours to read plain.
    """
    with tempfile.TemporaryDirectory(prefix="daisy2telmi-") as tmp:
        mirror = flam_device.unpack(card, uuid, Path(tmp) / "story")
        yield _story_pack(
            mirror, _story_layout(mirror) or "plain", folder=uuid, cover_dir=Path(tmp)
        )


def _safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    """Extract while rejecting traversal paths and macOS resource forks."""
    dest = dest.resolve()
    kept: list[str] = []
    for member in archive.namelist():
        parts = Path(member).parts
        if "__MACOSX" in parts or (parts and parts[-1].startswith("._")):
            continue
        target = (dest / member).resolve()
        if not target.is_relative_to(dest):
            raise DaisyPackError(f"archive entry escapes the output folder: {member}")
        kept.append(member)
    archive.extractall(dest, members=kept)


def _folder_name(root: Path, base: Path) -> str | None:
    """The name of the folder the unpacked pack lives in, or None when the archive has
    no folder of its own: a flat archive, or an .epub carrying its `mimetype` and
    `META-INF` beside the folder the book lives in."""
    inner = root.relative_to(base)
    if str(inner) == "." or any(entry.is_file() for entry in base.iterdir()):
        return None
    return inner.name


def _lif_picture(source: Path, into: Path | None) -> Path | None:
    """The pack's cover, redrawn from the launcher's own picture format into a PNG.

    `into` is a folder this tool owns: a story read off a card is not ours to write into.
    """
    if into is None:
        return None
    try:
        image = lif.decode(source.read_bytes())
    except (OSError, lif.LifError):
        return None
    target = into / "cover.png"
    lif.on_black(image).save(target)
    return target


def _story_pack(
    root: Path, layout: str, folder: str | None = None, cover_dir: Path | None = None
) -> StoryPack:
    cover = _story_cover(root, layout)
    if cover is not None and cover.suffix.lower() == ".lif":
        # ffmpeg and the crop tools read a PNG, not a `.lif`.
        cover = _lif_picture(cover, cover_dir)
    return StoryPack(root=root, layout=layout, cover=cover, folder=folder)


@contextmanager
def open_pack(path: Path) -> Iterator[DaisyPack]:
    """Yield a pack rooted on a real folder, unpacking the archive if needed."""
    if path.is_dir():
        pack = detect(path)
        if pack is None:
            flam = _flam_story(path)
            if flam is not None:
                with _flam_pack(*flam) as story_pack:
                    yield story_pack
                return
            story = find_story(path)
            if story is None:
                raise DaisyPackError(
                    f"no table of contents (ncc.html or *.ncx) found under {path}"
                )
            root, layout = story
            if layout == "flam":
                card = flam_device.card_of(root)
                if card is None:
                    raise DaisyPackError(
                        f"{root} is a story written for the Flam, but no card's .mdf sits "
                        "above it: its scripts are read with the card's own keys"
                    )
                with _flam_pack(card, root.name) as story_pack:
                    yield story_pack
                return
            if layout not in ("plain", "flam-store"):
                yield _story_pack(root, layout, folder=root.name)
                return
            # The folder is the user's own, so the PNG its `.lif` cover redraws into
            # goes somewhere else.
            with tempfile.TemporaryDirectory(prefix="daisy2telmi-") as tmp:
                yield _story_pack(root, layout, folder=root.name, cover_dir=Path(tmp))
            return
        yield pack
        return

    if path.is_file() and path.suffix.lower() in {".zip", ".epub", ".pk"}:
        with tempfile.TemporaryDirectory(prefix="daisy2telmi-") as tmp:
            try:
                with zipfile.ZipFile(path) as archive:
                    _safe_extract(archive, Path(tmp))
            except zipfile.BadZipFile as exc:
                raise DaisyPackError(f"not a readable .zip archive: {path}") from exc
            pack = _scan(Path(tmp))
            if pack is None:
                story = find_story(Path(tmp))
                if story is None:
                    raise DaisyPackError(
                        f"no table of contents (ncc.html or *.ncx) found inside {path}"
                    )
                root, layout = story
                if layout == "flam":
                    # A story folder zipped off the card carries no `.mdf`: the archive holds
                    # the story, not the device its scripts were ciphered for.
                    card = flam_device.card_of(root)
                    if card is None:
                        raise DaisyPackError(
                            f"{path} holds a story written for the Flam, but no card's .mdf "
                            "sits above it: its scripts are read with the card's own keys"
                        )
                    with _flam_pack(card, root.name) as story_pack:
                        yield story_pack
                    return
                yield _story_pack(*story, folder=_folder_name(story[0], Path(tmp)), cover_dir=Path(tmp))
                return
            yield replace(pack, folder=_folder_name(pack.root, Path(tmp)))
        return

    raise DaisyPackError(f"input is neither a folder nor a .zip, .epub or .pk archive: {path}")
