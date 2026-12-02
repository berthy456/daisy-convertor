"""Read a story pack back in: Telmi's layout, the STUdio archive a Lunii takes, or the
`.plain.pk` a Flam reads.

A Telmi story, a Lunii story and a Flam story are one thing written three ways — a
cover, a card before each part, and the part's own audio — so any one of them reads
back into the same part list a DAISY pack gives, and the same conversion runs over it.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from . import images, lua_table
from .detector import DaisyPackError, StoryPack, child_ci
from .extractor import AudioSegment, Book, Chapter, Item, ItemOp, Span
from .flam_device import story_folder

_LISTED_PART = re.compile(r"^- (.+) \(\d+/\d+\)$", re.M)
_STAGE_NAME = re.compile(r"^[ms]\d+$")
_SRT_MARK = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})")
_LRC_MARK = re.compile(r"^\[(\d+):(\d{2})[,.](\d{1,3})\](.*)$")
_CREDIT_LABELS = ("Author", "Narrator", "Publisher", "Language")
_PNG_HEAD = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class _Line:
    """One line of the part's own text, on the timeline of that part's audio."""

    start: float
    end: float | None
    text: str


@dataclass(frozen=True)
class _Part:
    title: str
    audio: Path | None
    lines: tuple[_Line, ...]
    items: tuple[ItemOp, ...] = ()
    reset: bool = False


@dataclass(frozen=True)
class _Story:
    title: str
    identifier: str | None
    author: str | None
    narrator: str | None
    publisher: str | None
    language: str | None
    cover_audio: Path | None
    parts: tuple[_Part, ...]
    inventory: tuple[Item, ...] = ()


def _text(value: object) -> str | None:
    """A JSON string worth keeping: not missing, not empty."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _read_json(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DaisyPackError(f"could not read {path.name}: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _read_lua(path: Path) -> dict:
    """The story graph a Flam pack keeps as one Lua table."""
    try:
        graph = lua_table.parse(path.read_text(encoding="utf-8"))
    except (OSError, lua_table.LuaTableError) as exc:
        raise DaisyPackError(f"could not read {path.name}: {exc}") from exc
    if not isinstance(graph, dict):
        raise DaisyPackError(f"{path.name} holds no story table")
    return graph


def _credits(description: object) -> dict[str, str]:
    """The credits line `build_metadata` writes above the part list."""
    if not isinstance(description, str):
        return {}
    found: dict[str, str] = {}
    for piece in description.split("\n", 1)[0].split(" - "):
        label, mark, value = piece.partition(":")
        if mark and label.strip() in _CREDIT_LABELS and value.strip():
            found[label.strip().lower()] = value.strip()
    return found


def _asset(root: Path, folder: str, name: object) -> Path | None:
    """A file the story's graph names, found in the folder its layout keeps assets in."""
    if not isinstance(name, str) or not name.strip():
        return None
    wanted = name.strip()
    for candidate in (root / folder / wanted, root / wanted):
        if candidate.is_file():
            return candidate
    return None


def _clock(parts: Sequence[str]) -> float:
    """A clock as written, whose fraction is worth as many digits as it has."""
    hours, minutes, seconds, fraction = parts
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(fraction) / 10 ** len(fraction)


def _timed_lines(text: str) -> tuple[_Line, ...]:
    """The part's subtitle file, or its lyric file, back onto its audio's timeline.

    Subtitles carry the end of every line; a lyric file carries only the start of the
    next one, so its last line is left open and plays to the end of the part.
    """
    lines: list[_Line] = []
    for block in text.split("\n\n"):
        mark = _SRT_MARK.search(block)
        if mark is None:
            continue
        groups = mark.groups()
        body = " ".join(block[mark.end() :].split())
        if body:
            lines.append(_Line(_clock(groups[:4]), _clock(groups[4:]), body))
    if lines:
        return tuple(lines)

    stamps: list[tuple[float, str]] = []
    for raw in text.splitlines():
        mark = _LRC_MARK.match(raw.strip())
        if mark is None:
            continue
        body = mark[4].strip()
        if body:
            stamps.append((_clock((0, mark[1], mark[2], mark[3])), body))
    return tuple(
        _Line(start, stamps[index + 1][0] if index + 1 < len(stamps) else None, body)
        for index, (start, body) in enumerate(stamps)
    )


def _part_text(root: Path, name: object) -> tuple[_Line, ...]:
    stem = Path(name).stem if isinstance(name, str) and name.strip() else ""
    if not stem:
        return ()
    for suffix in (".srt", ".lrc"):
        path = root / "text" / f"{stem}{suffix}"
        if path.is_file():
            try:
                return _timed_lines(path.read_text(encoding="utf-8"))
            except OSError:
                return ()
    return ()


def _follow(
    lands: Callable[[object], list[tuple[str, dict]]], move: object, known: Iterable[str] = ()
) -> list[tuple[str, dict]]:
    """Every stage the graph reaches from `move`, in the order the player reaches them.

    A move names one action, and an action can lead to several stages: all of them
    are taken, so a story with a choice keeps the parts sitting on each branch.
    """
    order: list[tuple[str, dict]] = []
    seen: set[str] = set(known)
    queue = [move]
    while queue:
        for key, stage in lands(queue.pop(0)):
            if key in seen:
                continue
            seen.add(key)
            order.append((key, stage))
            queue.append(stage.get("ok") or stage.get("okTransition"))
    return order


def _graph_order(stages: object, actions: object, start: object) -> list[tuple[str, dict]]:
    """The stages a graph of stages and actions reaches from its start."""
    stages = stages if isinstance(stages, dict) else {}
    actions = actions if isinstance(actions, dict) else {}

    def lands(move: object) -> list[tuple[str, dict]]:
        if not isinstance(move, dict):
            return []
        found: list[tuple[str, dict]] = []
        for option in actions.get(move.get("action")) or []:
            key = option.get("stage") if isinstance(option, dict) else None
            stage = stages.get(key) if isinstance(key, str) else None
            if isinstance(stage, dict):
                found.append((key, stage))
        return found

    return _follow(lands, start)


def _telmi_order(nodes: dict) -> list[tuple[str, dict]]:
    return _graph_order(nodes.get("stages"), nodes.get("actions"), nodes.get("startAction"))


def _studio_order(story: dict) -> list[tuple[str, dict]]:
    nodes = [node for node in story.get("stageNodes") or [] if isinstance(node, dict)]
    options = {
        action.get("id"): action.get("options") or []
        for action in story.get("actionNodes") or []
        if isinstance(action, dict)
    }

    def lands(move: object) -> list[tuple[str, dict]]:
        if not isinstance(move, dict):
            return []
        found: list[tuple[str, dict]] = []
        for uuid in options.get(move.get("actionNode")) or []:
            node = next((n for n in nodes if n.get("uuid") == uuid), None)
            if isinstance(node, dict):
                found.append((uuid, node))
        return found

    cover = next((n for n in nodes if n.get("type") == "cover"), None)
    if cover is None:
        return []
    return [(cover.get("uuid"), cover)] + _follow(lands, cover.get("okTransition"), known=[cover.get("uuid")])


def _amount(value: object) -> int | float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _operation(value: dict) -> ItemOp:
    return ItemOp(
        type=value["type"] if isinstance(value.get("type"), int) else 0,
        item=value["item"] if isinstance(value.get("item"), int) else 0,
        number=value["number"] if isinstance(value.get("number"), (int, float)) else None,
        assign_item=value["assignItem"] if isinstance(value.get("assignItem"), (int, float)) else None,
        playing_time=bool(value.get("playingTime")),
    )


def _stage_ops(order: list[tuple[str, dict]], reset_key: str) -> dict[str, tuple[tuple[ItemOp, ...], bool]]:
    """The inventory operations each part stage performs, with those written on the
    stages that lead into it.

    A stage that is not a part is a card or a choice the rebuilt story has no stage
    of its own for, so the operations it performs move onto the part that follows:
    the story still changes its inventory once, when that part plays.
    """
    parts = [(key, stage) for key, stage in order if stage.get("home") or stage.get("homeTransition")]
    if not parts:
        parts = [(key, stage) for key, stage in order if stage.get("audio")]
    found: dict[str, tuple[tuple[ItemOp, ...], bool]] = {}
    carried: tuple[ItemOp, ...] = ()
    reset = False
    for key, stage in order:
        raw = stage.get("items")
        operations = tuple(_operation(value) for value in raw if isinstance(value, dict)) if isinstance(raw, list) else ()
        stage_reset = bool(stage.get(reset_key))
        if key in {name for name, _ in parts}:
            found[key] = (carried + operations, reset or stage_reset)
            carried, reset = (), False
        else:
            carried += operations
            reset = reset or stage_reset
    return found


def _inventory(root: Path, raw: object, folder: str, numbers: tuple[str, str]) -> tuple[Item, ...]:
    """The story's own inventory list, each entry's icon resolved to the file that carries it."""
    if not isinstance(raw, list):
        return ()
    initial, maximum = numbers
    return tuple(
        Item(
            name=_text(entry.get("name")) or "",
            initial_number=_amount(entry.get(initial)),
            max_number=_amount(entry.get(maximum)),
            display=entry["display"] if isinstance(entry.get("display"), int) else 0,
            image=_asset(root, folder, entry.get("image")),
        )
        for entry in raw
        if isinstance(entry, dict)
    )


def _story_stages(order: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """The stages that are a part's own audio, not the card that introduces it.

    Back from a part goes to the card it came from; Back from a card goes nowhere,
    because the player is already on the menu. A story whose stages say nothing about
    Back has no cards to tell apart, so every stage with audio is taken as a part.
    """
    parts = [(key, stage) for key, stage in order if stage.get("home") or stage.get("homeTransition")]
    return parts or [(key, stage) for key, stage in order if stage.get("audio")]


def _telmi_story(root: Path, folder: str | None) -> _Story:
    metadata = _read_json(child_ci(root, "metadata.json"))
    nodes = _read_json(child_ci(root, "nodes.json"))
    notes = _read_json(child_ci(root, "notes.json"))
    credits = _credits(metadata.get("description"))
    order = _telmi_order(nodes)
    operations = _stage_ops(order, "inventoryReset")
    parts: list[_Part] = []
    for key, stage in _story_stages(order):
        note = notes.get(key)
        title = _text(note.get("title")) if isinstance(note, dict) else None
        ops, reset = operations.get(key, ((), False))
        parts.append(
            _Part(
                title=title or "",
                audio=_asset(root, "audios", stage.get("audio")),
                lines=_part_text(root, stage.get("audio")),
                items=ops,
                reset=reset,
            )
        )
    return _Story(
        title=_text(metadata.get("title")) or folder or "Untitled",
        identifier=_text(metadata.get("uuid")),
        author=credits.get("author"),
        narrator=credits.get("narrator"),
        publisher=credits.get("publisher"),
        language=credits.get("language"),
        cover_audio=child_ci(root, "title.mp3"),
        parts=tuple(parts),
        inventory=_inventory(root, nodes.get("inventory"), "images", ("initialNumber", "maxNumber")),
    )


def _studio_story(root: Path, folder: str | None) -> _Story:
    story = _read_json(child_ci(root, "story.json"))
    credits = _credits(story.get("description"))
    order = _studio_order(story)
    stages = _story_stages(order)
    listed = [title for title in _LISTED_PART.findall(story.get("description") or "")]
    cover = next((stage for _, stage in order if stage.get("type") == "cover"), None)
    parts: list[_Part] = []
    for index, (_, stage) in enumerate(stages):
        name = _text(stage.get("name")) or ""
        # The part list under the credits is the only text a Lunii archive carries;
        # its own stage names are the graph's, not the part's title.
        title = listed[index] if len(listed) == len(stages) else ("" if _STAGE_NAME.match(name) else name)
        parts.append(_Part(title=title, audio=_asset(root, "assets", stage.get("audio")), lines=()))
    return _Story(
        title=_text(story.get("title")) or folder or "Untitled",
        identifier=None,
        author=credits.get("author"),
        narrator=credits.get("narrator"),
        publisher=credits.get("publisher"),
        language=credits.get("language"),
        cover_audio=_asset(root, "assets", (cover or {}).get("audio")),
        parts=tuple(parts),
    )


def _pack_uuid(root: Path) -> str | None:
    """`uuid.bin` as the dashed uuid the launcher names the story folder by."""
    try:
        raw = (root / "uuid.bin").read_bytes()
    except OSError:
        return None
    return story_folder(raw) if len(raw) == 16 else None


def _plain_story(root: Path, folder: str | None) -> _Story:
    graph = _read_lua(root / "script" / "nodes.lua")
    meta = graph.get("meta") if isinstance(graph.get("meta"), dict) else {}
    title = graph.get("title") if isinstance(graph.get("title"), dict) else {}
    order = _graph_order(graph.get("stages"), graph.get("actions"), graph.get("start"))
    operations = _stage_ops(order, "reset")
    parts: list[_Part] = []
    for key, stage in _story_stages(order):
        ops, reset = operations.get(key, ((), False))
        parts.append(
            _Part(
                title=_text(stage.get("text")) or "",
                audio=_asset(root, "sounds", stage.get("audio")),
                lines=_part_text(root, stage.get("audio")),
                items=ops,
                reset=reset,
            )
        )
    # The pack carries no credits of its own: only the id its launcher lists it under.
    return _Story(
        title=_text(meta.get("title")) or folder or "Untitled",
        identifier=_pack_uuid(root),
        author=None,
        narrator=None,
        publisher=None,
        language=None,
        cover_audio=_asset(root, "sounds", title.get("audio")),
        parts=tuple(parts),
        inventory=_inventory(root, graph.get("inventory"), "img", ("init", "max")),
    )


def read_story(pack: StoryPack, level: str = "chapter") -> Book:
    """The story's parts, as the part list a DAISY pack would give.

    A story is already cut: its parts are its stages. `sentence` cuts each one again,
    at the timings of the text the story carries beside its audio; `paragraph` finds
    nothing finer than the parts themselves.
    """
    if pack.layout == "telmi":
        story = _telmi_story(pack.root, pack.folder)
    elif pack.layout == "plain":
        story = _plain_story(pack.root, pack.folder)
    else:
        story = _studio_story(pack.root, pack.folder)
    chapters: list[Chapter] = []
    for index, part in enumerate(story.parts, start=1):
        spans = (
            tuple(Span(line.text, part.audio, line.start, line.end) for line in part.lines)
            if part.audio is not None
            else ()
        )
        if part.audio is not None and level == "sentence" and len(part.lines) > 1:
            segments = (AudioSegment(part.audio, line.start, line.end) for line in part.lines)
        elif part.audio is not None:
            segments = (AudioSegment(part.audio),)
        else:
            segments = ()
        if not segments and not part.lines:
            continue
        chapters.append(
            Chapter(
                title=part.title or f"Part {index}",
                segments=tuple(segments),
                text=part.lines[0].text if part.lines else "",
                body=" ".join(line.text for line in part.lines),
                spans=spans,
                group=index,
                items=part.items,
                inventory_reset=part.reset,
            )
        )
    return Book(
        title=story.title,
        chapters=tuple(chapters),
        front_matter=(AudioSegment(story.cover_audio),) if story.cover_audio else (),
        author=story.author,
        language=story.language,
        publisher=story.publisher,
        narrator=story.narrator,
        identifier=story.identifier,
        inventory=story.inventory,
    )


def png_size(path: Path | None) -> tuple[int, int] | None:
    """A PNG's own width and height, read off its header."""
    if path is None:
        return None
    try:
        with path.open("rb") as handle:
            head = handle.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != _PNG_HEAD or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def player_of(pack: StoryPack) -> str:
    """Which player the story's own pictures were drawn for.

    The story says it itself: each player's cards are the size of its screen. Only a
    Telmi-layout story has to be measured — the STUdio archive is a Lunii's own format,
    and the `.plain.pk` a Flam's.
    """
    if pack.layout == "studio":
        return "lunii"
    if pack.layout == "plain":
        return "flam"
    for name in ("title.png", "cover.png"):
        size = png_size(child_ci(pack.root, name))
        if size is None:
            continue
        for player, (scene, _) in images.SCREENS.items():
            if size == scene:
                return player
    return "telmi"
