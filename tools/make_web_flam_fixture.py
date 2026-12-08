"""Write the story folder and the Flam pack the web page's tests compare against.

    .venv/bin/python tools/make_web_flam_fixture.py

`tests/web/fixtures/flam/story/` is the story folder a Flam conversion writes.
`pack.json` beside it is what `flam_pk.write_pack` wrote out of it: the entry names in
the order the launcher reads them, the pack's name, and the bytes of every entry the
page can write without drawing a picture of its own. The pictures the page draws on its
own canvas are named,
not compared; the story runtime's entries are named too, and compared off the folder
each build ships.
"""

from __future__ import annotations

import base64
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from daisy2telmi import flam_pk, images
from daisy2telmi.extractor import AudioSegment, Book, Chapter, Item, ItemOp
from daisy2telmi.telmi_builder import build_metadata, build_nodes, build_notes

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "web" / "fixtures" / "flam"

FRAME = bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)
MP3 = FRAME * 6
CHAPTERS = 3


def story_folder(directory: Path) -> Path:
    card = images.placeholder_png(320, 240)
    (directory / "audios").mkdir(parents=True)
    (directory / "images").mkdir(parents=True)
    (directory / "title.mp3").write_bytes(MP3)
    (directory / "title.png").write_bytes(card)
    (directory / "cover.png").write_bytes(card)
    for k in range(CHAPTERS):
        (directory / "audios" / f"s{k}.mp3").write_bytes(MP3)
        (directory / "audios" / f"c{k}.mp3").write_bytes(MP3)
        (directory / "images" / f"m{k}.png").write_bytes(card)
    (directory / "images" / "i0.png").write_bytes(card)

    coin = Item("pièce dorée", 0, 3, 1, directory / "images" / "i0.png")
    lamp = Item("lampe", 1, 1, 0)
    book = Book(
        title="Wesh la fée",
        chapters=tuple(
            Chapter(f"Partie {k}", (AudioSegment(directory / "audios" / f"s{k}.mp3"),)) for k in range(CHAPTERS)
        ),
        inventory=(coin, lamp),
    )
    (directory / "metadata.json").write_text(json.dumps(build_metadata(book)), encoding="utf-8")
    nodes = build_nodes(
        [f"s{k}" for k in range(CHAPTERS)],
        [f"c{k}.mp3" for k in range(CHAPTERS)],
        [True, False, True],
        [f"m{k}.png" for k in range(CHAPTERS)],
        book.inventory,
        [[ItemOp(type=0, item=0, number=1)], [], [ItemOp(type=1, item=1, playing_time=True)]],
        [False, False, True],
        [None, (2,), (0, 1)],
        card_role="title",
    )
    (directory / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")
    (directory / "notes.json").write_text(json.dumps(build_notes(book)), encoding="utf-8")
    return directory


def drawn(name: str) -> bool:
    """The pictures the page draws again, so only their names can be compared."""
    return name.startswith("img/") and name != "img/empty.lif" and not name.startswith("img/script/")


def runtime_entries() -> set[str]:
    """The pack entries the shipped story runtime writes, which the tests read off disk."""
    manifest = ROOT / "src" / "daisy2telmi" / "flam_runtime" / "runtime" / "manifest.txt"
    held = {"main.lua", "script/story.lua"}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            held.add(line.lstrip("!"))
    return held


def main() -> int:
    if not TARGET.parent.is_dir():
        print(f"no {TARGET.parent}", file=sys.stderr)
        return 1
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)
    story = story_folder(TARGET / "story")

    # The pack is built from a copy, so its own name comes from the default the
    # desktop build gives it, and the fixture folder keeps only the story.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "story"
        shutil.copytree(story, copy)
        pk = flam_pk.write_pack(copy)
        with zipfile.ZipFile(pk) as archive:
            infos = archive.infolist()
            entries = [info.filename for info in infos]
            held = {info.filename: archive.read(info.filename) for info in infos}

    runtime = runtime_entries()
    pack = {
        "name": pk.name,
        "entries": entries,
        "drawn": sorted(name for name in entries if drawn(name)),
        "runtime": sorted(name for name in entries if name in runtime),
        "bytes": {
            name: base64.b64encode(held[name]).decode("ascii")
            for name in entries
            if not drawn(name) and name not in runtime
        },
    }
    (TARGET / "pack.json").write_text(json.dumps(pack, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {len(entries)} pack entries into {TARGET.relative_to(ROOT)}/pack.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
