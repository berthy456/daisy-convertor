"""The four tables a Lunii story is written from, read back into a story graph.

A story put on a Lunii card is not a script and not a JSON graph: it is `ni`, one fixed-size
record per stage, beside `li`, `ri` and `si` - the stage each option of each choice lands on,
and the names of the pictures and the sounds those records point at. A Flam card holds the same
four tables for every story it was given in the Lunii layout, and a `.plain.pk` is those tables
before a device ciphered them.

The tables hold no words: a stage is named by its place in them, and a part is named by its
place in the story. What they do say is which stage is the cover, which sound each one plays,
which picture it draws, and where its OK and its Back lead - so the story comes across as the
graph the launcher walks, with the same cards, choices and chapter sounds any other layout gives.

A record naming no picture says `-1`, which the device reads as "keep what is already on the
screen": a stage is seen against the picture of the stage that reached it, so the walk from the
cover carries each branch's own scene through every screen it runs through.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

from .detector import DaisyPackError, child_ci

HEADER = "<HHIIIII"
NODE = "<8i6H"
HEAD_LENGTH = struct.calcsize(HEADER)
NODE_SIZE = 0x2C
RECORD_SIZE = 12
NO_ASSET = -1
NO_MOVE = -1
TABLES = ("li", "ni", "ri", "si")
IMAGE_DIR = "rf"
SOUND_DIR = "sf"


@dataclass(frozen=True)
class _Move:
    """One stage's OK or Back press: where its action's options start in `li`, how many there
    are, and which of them this press names."""

    start: int
    count: int
    option: int

    def __bool__(self) -> bool:
        return self.start > NO_MOVE and self.count > 0


@dataclass(frozen=True)
class _Node:
    image: int
    sound: int
    ok: _Move
    home: _Move
    autoplay: bool


@dataclass(frozen=True)
class _Head:
    index_size: int
    node_size: int
    stages: int
    images: int
    sounds: int


def _table(root: Path, name: str) -> bytes:
    """One table's bytes: the `.plain` name a pack holds it under first, the name the card
    writes it under after that."""
    for candidate in (f"{name}.plain", name):
        path = root / candidate
        if path.is_file():
            return path.read_bytes()
    raise DaisyPackError(f"{name} is missing: {root} holds no Lunii story tables")


def _head(raw: bytes) -> _Head:
    if len(raw) < HEAD_LENGTH:
        raise DaisyPackError(f"the `ni` table is {len(raw)} bytes: too short for its header")
    _, _, index_size, node_size, stages, images, sounds = struct.unpack(HEADER, raw[:HEAD_LENGTH])
    if index_size < HEAD_LENGTH or node_size < NODE_SIZE or not stages:
        raise DaisyPackError(f"the `ni` header counts {stages} stages of {node_size} bytes")
    if len(raw) < index_size + stages * node_size:
        raise DaisyPackError("the `ni` table holds fewer records than its header counts")
    return _Head(index_size, node_size, stages, images, sounds)


def _nodes(raw: bytes, head: _Head) -> list[_Node]:
    found: list[_Node] = []
    for index in range(head.stages):
        start = head.index_size + index * head.node_size
        row = struct.unpack(NODE, raw[start : start + NODE_SIZE])
        found.append(_Node(row[0], row[1], _Move(*row[2:5]), _Move(*row[5:8]), bool(row[12])))
    return found


def _stage_indices(raw: bytes) -> list[int]:
    if len(raw) % 4:
        raise DaisyPackError(f"the `li` table is {len(raw)} bytes: not a whole stage index")
    return [struct.unpack("<i", raw[i : i + 4])[0] for i in range(0, len(raw), 4)]


def _asset(root: Path, folder: str, record: str) -> str:
    """The file one `ri` or `si` record names.

    The record is the path under the asset folder, written with a backslash - `000\\1D20156D`
    for the picture at `rf/000/1D20156D`. The file itself carries whatever suffix the pack
    gave it: none on a card, `.bmp` and `.mp3` in a pack this tool wrote.
    """
    wanted = record.replace("\\", "/")
    parent, name = Path(wanted).parent, Path(wanted).name
    directory = root / folder / parent
    if directory.is_dir():
        for entry in sorted(directory.iterdir()):
            if entry.is_file() and entry.stem.upper() == name.upper():
                return f"{folder}/{parent.as_posix()}/{entry.name}"
    return f"{folder}/{parent.as_posix()}/{name}"


def _records(root: Path, name: str, count: int, folder: str) -> list[str]:
    raw = _table(root, name)
    found: list[str] = []
    for index in range(count):
        record = raw[index * RECORD_SIZE : (index + 1) * RECORD_SIZE]
        if len(record) != RECORD_SIZE:
            raise DaisyPackError(f"the {name} table is {len(raw)} bytes: short of {count} records")
        try:
            text = record.decode("ascii")
        except UnicodeDecodeError as exc:
            raise DaisyPackError(f"{name} record {index} is not an asset name") from exc
        found.append(_asset(root, folder, text))
    return found


def _runs(nodes: list[_Node]) -> dict[int, int]:
    """Where each action's options start in `li`, and how many it holds.

    A stage's OK or Back press names an action by that run, so the same run reached from two
    stages is the same action - which is how a story walks back to its own chapter menu.
    """
    found: dict[int, int] = {}
    for node in nodes:
        for move in (node.ok, node.home):
            if move:
                found[move.start] = max(found.get(move.start, 0), move.count)
    return found


def _targets(move: _Move, stages: list[int], known: int) -> list[int]:
    """The stages one action's options land on, skipping the padding `li` is grown to a whole
    number of cipher blocks with."""
    if not move:
        return []
    return [
        stage
        for stage in stages[move.start : move.start + move.count]
        if NO_MOVE < stage < known
    ]


def _pictures(nodes: list[_Node], stages: list[int]) -> dict[int, int]:
    """Each stage's own picture, or the one the stage that reached it drew.

    `-1` is not "no picture" but "the one already on the screen", so a branch keeps one scene
    through the screens it runs through, and only the walk from the cover says which.
    """
    found: dict[int, int] = {}
    seen: set[int] = set()
    queue = [(0, NO_ASSET)]
    while queue:
        index, carried = queue.pop(0)
        if index in seen:
            continue
        seen.add(index)
        picture = carried if nodes[index].image == NO_ASSET else nodes[index].image
        found[index] = picture
        queue.extend((stage, picture) for stage in _targets(nodes[index].ok, stages, len(nodes)))
    return found


def _title(root: Path) -> str | None:
    """The title the story was listed under: `_metadata.json` in a published pack, the first
    line of the `info` a card folder carries beside its tables."""
    listed = child_ci(root, "_metadata.json")
    if listed is not None:
        try:
            data = json.loads(listed.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        title = data.get("title") if isinstance(data, dict) else None
        if isinstance(title, str) and title.strip():
            return title.strip()
    for name in ("info.plain", "info"):
        path = root / name
        if path.is_file():
            try:
                lines = path.read_bytes().decode("utf-8-sig").splitlines()
            except UnicodeDecodeError:
                continue
            if lines and lines[0].strip():
                return lines[0].strip()
    return None


def read_tables(root: Path) -> dict:
    """The story graph the four tables describe, in the shape `script/nodes.lua` holds.

    Stages are keyed by their place in `ni`, actions by where their options start in `li`, and
    each move by the option its own record names - which is what tells a choice the player
    scrolls through from the one step the story walks on by itself.
    """
    root = Path(root)
    raw = _table(root, "ni")
    head = _head(raw)
    nodes = _nodes(raw, head)
    stages = _stage_indices(_table(root, "li"))
    images = _records(root, "ri", head.images, IMAGE_DIR)
    sounds = _records(root, "si", head.sounds, SOUND_DIR)
    pictures = _pictures(nodes, stages)

    def named(index: int) -> str | None:
        return f"s{index}" if NO_MOVE < index < len(nodes) else None

    def move(entry: _Move) -> dict | None:
        return None if not entry else {"action": f"a{entry.start}", "index": entry.option}

    actions = {
        f"a{start}": [
            {"stage": stage}
            for stage in (named(index) for index in stages[start : start + count])
            if stage is not None
        ]
        for start, count in _runs(nodes).items()
    }
    graph: dict = {
        "stages": {
            f"s{index}": {
                "audio": sounds[node.sound] if NO_MOVE < node.sound < len(sounds) else None,
                "image": images[pictures[index]] if pictures.get(index, NO_ASSET) > NO_ASSET else None,
                "ok": move(node.ok),
                "home": move(node.home),
                "control": {"autoplay": node.autoplay},
            }
            for index, node in enumerate(nodes)
        },
        "actions": actions,
        "start": move(nodes[0].ok),
        "meta": {"title": _title(root)},
    }
    cover = nodes[0]
    graph["title"] = {
        "image": images[cover.image] if NO_MOVE < cover.image < len(images) else None,
        "audio": sounds[cover.sound] if NO_MOVE < cover.sound < len(sounds) else None,
    }
    return graph
