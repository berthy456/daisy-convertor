"""Read a story pack back in: Telmi's layout, the STUdio archive a Lunii takes, the
four tables a Lunii story is written from, the `.plain.pk` a Flam reads, or the export
a Yoto card's servers gave back.

A Telmi story, a Lunii story and a Flam story are one thing written three ways — a
cover, a card before each part, and the part's own audio — so any one of them reads
back into the same part list a DAISY pack gives, and the same conversion runs over it.
The four tables are the same thing with its graph written as fixed-size records, which
`lunii_tables` reads into the same stage graph a `script/nodes.lua` holds. A Yoto story
is that thing stripped of its cards: audio and part titles only, which `yoto` reads into
the same part list.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Sequence

from . import flam_store, images, lunii_tables, lua_table, yoto
from .detector import DaisyPackError, StoryPack, child_ci
from .extractor import AudioSegment, Book, Chapter, Item, ItemOp, Span, looser_gate, renumber_targets
from .flam_device import story_folder

_LISTED_PART = re.compile(r"^- (.+) \(\d+/\d+\)$", re.M)
_STAGE_NAME = re.compile(r"^[ms]\d+$")
_NODE_ID = re.compile(r"^[msa]\d+$")
_MENU_ACTION = "m"
# One stage a move can land on: its name, its stage, where its entry sits in the action it
# names, and the conditions that entry waits for.
Landed = tuple[str, dict, int, tuple[dict, ...]]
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
    next: tuple[int, ...] | None = None
    # Each target's gate, in the order of `next`: the conditions the pack wrote on the entry
    # that reaches it. Empty for a part whose targets are not tests.
    gates: tuple[tuple[dict, ...], ...] = ()
    image: Path | None = None
    # The picture of the card that announces this part, kept apart from the part's own:
    # a story that draws each chapter on its own card marks it with a picture the chapter
    # itself never shows.
    card_image: Path | None = None
    card_audio: Path | None = None
    autoplay: bool = True
    hidden: bool = False
    back: int | None = None
    listed: bool = False
    # The number the story's own chapter book gives this part, where it numbers them.
    listed_at: int | None = None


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
    card_uuid: str | None = None
    cover: Path | None = None


def _text(value: object) -> str | None:
    """A JSON string worth keeping: not missing, not empty."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _part_title(value: object) -> str:
    """A part's name, unless it is only the id its own node was built with.

    A story made in the Telmi studio keeps the note title the stage was given, which is
    the stage name until its author writes one: `s1`, `s420`, `a170`. Those are the
    graph's names, and a chapter menu of them is unreadable, so they are no title and
    the part is named by its place in the story instead.
    """
    title = _text(value) or ""
    return "" if _NODE_ID.match(title) else title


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


def _drawn_cards(nodes: dict) -> bool:
    """Whether this graph's pictures are cards a converter drew, not illustrations.

    `build_nodes` and Telmi-Sync's own audio-list importer both write a menu action
    named `m`, and name each card's picture after the card: `m0.png` for the stage
    `m0`. A story drawn in Telmi Sync Studio's editor has actions of its own instead,
    and its stages carry the illustrations they play with, named after the stage:
    `s3.png` for the stage `s3`.

    A branching story this tool wrote has no menu to name, so it is told apart the same
    way: its stage `s0` shows the card picture `m0.png`, which only a converter names
    after a card that is not there.
    """
    actions = nodes.get("actions")
    if isinstance(actions, dict) and _MENU_ACTION in actions:
        return True
    stages = nodes.get("stages")
    if not isinstance(stages, dict):
        return False
    return any(
        _STAGE_NAME.match(key)
        and isinstance(stage, dict)
        and isinstance(stage.get("image"), str)
        and Path(stage["image"]).stem == f"m{key[1:]}"
        for key, stage in stages.items()
    )


def _stage_autoplay(stage: dict) -> bool:
    """Whether the story runs on when this stage's audio ends.

    A stage that says nothing about its own controls runs on: that is what every
    published player does when the graph leaves the choice to it. Telmi's graph names
    its controls `control`, the Flam launcher's names them `ctrl`.
    """
    for name in ("control", "ctrl"):
        control = stage.get(name)
        if isinstance(control, dict):
            return bool(control.get("autoplay", True))
    return True


def _stage_picture(root: Path, folder: str, key: str, stage: dict, drawn: bool) -> Path | None:
    """The picture a stage carries of its own, or None when it shows a card instead.

    A part with a picture of its own shows it unlettered — `s0.png` for the stage `s0`,
    the ground the card `m0.png` was lettered over — and that file is the only copy of
    the picture a pack this tool wrote keeps, so it reads back as the part's own. A part
    with no picture of its own shows the card it was read from, lettering and all:
    handing that to the part would letter it a second time. The STUdio archive renames
    every asset and keeps the stage's own name beside it, which is what names a ground
    this tool wrote. `drawn` says whether this graph is one of them.
    """
    given = stage.get("image")
    if not isinstance(given, str):
        return None
    name = _text(stage.get("name"))
    written = {f"m{key[1:]}"} if key.startswith("s") else {key}
    if (drawn and _STAGE_NAME.match(key) and Path(given).stem in written) or given.lower() == images.PLAY_IMAGE or (
        name is not None and _STAGE_NAME.match(name)
    ):
        return None
    return _asset(root, folder, given)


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


def _action_name(move: object) -> object:
    if not isinstance(move, dict):
        return None
    return move.get("action", move.get("actionNode"))


def _option_index(move: object) -> int:
    """Which option of the action a move lands on. The player starts there, and the
    wheel it cannot name is what a choice is made of."""
    if not isinstance(move, dict):
        return 0
    for field in ("index", "optionIndex"):
        value = move.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return 0


def _follow(
    lands: Callable[[object], list[Landed]], move: object, known: Iterable[str] = ()
) -> list[tuple[str, dict]]:
    """Every stage the graph reaches from `move`, in the order the player reaches them.

    A move names one action, and an action can lead to several stages: all of them
    are taken, so a story with a choice keeps the parts sitting on each branch.
    """
    order: list[tuple[str, dict]] = []
    seen: set[str] = set(known)
    queue = [move]
    while queue:
        for key, stage, _, _ in lands(queue.pop(0)):
            if key in seen:
                continue
            seen.add(key)
            order.append((key, stage))
            queue.append(stage.get("ok") or stage.get("okTransition"))
    return order


def _graph_lands(stages: object, actions: object) -> Callable[[object], list[Landed]]:
    """Every stage one move can land on, with where each sits in its action.

    An entry's `conditions` come along: an action whose entries wait for an item is the story's
    own test, and its player takes the first entry whose test passes.
    """
    stages = stages if isinstance(stages, dict) else {}
    actions = actions if isinstance(actions, dict) else {}

    def lands(move: object) -> list[Landed]:
        if not isinstance(move, dict):
            return []
        found: list[Landed] = []
        for position, option in enumerate(actions.get(move.get("action")) or []):
            key = option.get("stage") if isinstance(option, dict) else None
            stage = stages.get(key) if isinstance(key, str) else None
            if isinstance(stage, dict):
                rows = option.get("conditions")
                found.append((key, stage, position, tuple(rows) if isinstance(rows, list) else ()))
        return found

    return lands


def _studio_lands(story: dict) -> Callable[[object], list[Landed]]:
    nodes = [node for node in story.get("stageNodes") or [] if isinstance(node, dict)]
    options = {
        action.get("id"): action.get("options") or []
        for action in story.get("actionNodes") or []
        if isinstance(action, dict)
    }

    def lands(move: object) -> list[Landed]:
        if not isinstance(move, dict):
            return []
        found: list[Landed] = []
        for position, uuid in enumerate(options.get(move.get("actionNode")) or []):
            node = next((n for n in nodes if n.get("uuid") == uuid), None)
            if isinstance(node, dict):
                found.append((uuid, node, position, ()))
        return found

    return lands


def _choice_actions(
    moves: Iterable[object], lands: Callable[[object], list[Landed]], opening: object
) -> set[object]:
    """The actions a player chooses between.

    A move lands on one option of an action. An action whose every option is the one
    some stage's own move lands on is the chain the story walks along by itself; an
    option nobody lands on is only reached by scrolling the wheel onto it.

    `opening`, the move the story starts on, names its chapter menu: the player
    already scrolls that list from the title screen, so a part running back to it is
    not a choice the story makes.
    """
    landed: dict[object, set[int]] = {}
    width: dict[object, int] = {}
    for move in moves:
        found = lands(move)
        if not found:
            continue
        name = _action_name(move)
        width[name] = max(width.get(name, 0), len(found))
        landed.setdefault(name, set()).add(_option_index(move))
    menu = _action_name(opening)
    return {name for name, count in width.items() if count > 1 and len(landed[name]) < count and name != menu}


def _part_targets(
    order: list[tuple[str, dict]],
    lands: Callable[[object], list[Landed]],
    choices: set[object],
    menu: object = None,
) -> tuple[dict[str, tuple[int, ...] | None], dict[str, tuple[tuple[dict, ...], ...]]]:
    """Where each part's OK press leads, as the numbers of the parts it can land on.

    None means the part that follows it, which is what a story without a choice does;
    an empty tuple means the story ends there. A card is not a part, so a move that
    lands on one is followed on to the part it introduces.

    The second answer holds each part's targets' gates, in the same order as its numbers:
    the conditions the story wrote on the entry that reaches that part, which its own
    player reads to take one arm of a test instead of showing a wheel.
    """
    parts = _story_stages(order, menu)
    at = {key: number for number, (key, _) in enumerate(parts)}

    def reached(
        move: object, walked: frozenset[str], gate: tuple[dict, ...], origin: int
    ) -> list[tuple[int, tuple[dict, ...]]]:
        options = lands(move)
        # A choice list and a test both stand on every entry they hold: the player picks one of
        # the first, and of the second takes the first whose test passes. Only a move the story
        # walks on its own names one entry.
        if _action_name(move) in choices or any(held for *_, held in options):
            landed = options
        else:
            index = _option_index(move)
            landed = options[index : index + 1] or options[:1]
        found: dict[int, tuple[dict, ...]] = {}
        for key, stage, _, conditions in landed:
            # A card carries no test of its own, so the part behind it keeps the gate that
            # reached the card. Two arms reaching one part are one entry, gated by what the two
            # tests add up to — so a part both arms lead to is not gated at all.
            held = conditions or gate
            if key in at:
                if at[key] != origin:
                    found[at[key]] = looser_gate(found[at[key]], held) if at[key] in found else held
            elif key not in walked:
                # `walked` follows one way through the screens, not the whole walk: two arms
                # reaching one card are two ways, and each has its own test to carry.
                for index, inner in reached(
                    stage.get("ok") or stage.get("okTransition"), walked | {key}, held, origin
                ):
                    found[index] = looser_gate(found[index], inner) if index in found else inner
        return sorted(found.items())

    targets: dict[str, tuple[int, ...] | None] = {}
    gates: dict[str, tuple[tuple[dict, ...], ...]] = {}
    for number, (key, stage) in enumerate(parts):
        move = stage.get("ok") or stage.get("okTransition")
        if not move:
            targets[key] = ()
            continue
        reached_on = reached(move, frozenset(), (), number)
        numbers = [index for index, _ in reached_on]
        if numbers == [number + 1]:
            targets[key] = None
        else:
            targets[key] = tuple(numbers)
            gates[key] = tuple(held for _, held in reached_on)
    return targets, gates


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


def _stage_ops(
    order: list[tuple[str, dict]], reset_key: str, menu: object = None
) -> dict[str, tuple[tuple[ItemOp, ...], bool]]:
    """The inventory operations each part stage performs, with those written on the
    stages that lead into it.

    A stage that is not a part is a card or a choice the rebuilt story has no stage
    of its own for, so the operations it performs move onto the part that follows:
    the story still changes its inventory once, when that part plays.
    """
    parts = {key for key, _ in _story_stages(order, menu)}
    found: dict[str, tuple[tuple[ItemOp, ...], bool]] = {}
    carried: tuple[ItemOp, ...] = ()
    reset = False
    for key, stage in order:
        raw = stage.get("items")
        operations = tuple(_operation(value) for value in raw if isinstance(value, dict)) if isinstance(raw, list) else ()
        stage_reset = bool(stage.get(reset_key))
        if key in parts:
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


def _story_stages(order: list[tuple[str, dict]], menu: object = None) -> list[tuple[str, dict]]:
    """The stages that are a part's own audio, not the card that introduces it.

    A card is a stage the story's own chapter menu holds, and a stage whose Back button
    goes nowhere — the player is already on the menu. Back from a part goes to the card it
    came from, and a story that rewinds through its own menu names that same card on Back,
    so the menu is what settles it. A story whose stages say nothing about Back has no
    cards to tell apart, so every stage with audio is taken as a part.
    """
    cards = _menu_stages(menu)
    parts = [
        (key, stage)
        for key, stage in order
        if key not in cards and (stage.get("home") or stage.get("homeTransition"))
    ]
    return parts or [(key, stage) for key, stage in order if stage.get("audio")]


def _back_stages(
    order: list[tuple[str, dict]], lands: Callable[[object], list[Landed]]
) -> dict[str, list[tuple[str, dict]]]:
    """The stages a part's Back button leads to that nothing else ever reaches.

    A chapter menu and a game's back menu are made of stages the story walks to on its
    own, so rebuilding the part list rebuilds them too. A hint or an info screen sits
    off that path: only the Back button reaches it, and a story rebuilt from the part
    list alone would drop it. A stage carrying neither a sound nor a picture is routing
    rather than a part — the silent scene the interactive packs set between the Back
    button and their chapter list — and is left out.
    """
    walked = {key for key, _ in order}
    found: dict[str, list[tuple[str, dict]]] = {}
    for key, stage in order:
        move = stage.get("home") or stage.get("homeTransition")
        if not isinstance(move, dict):
            continue
        extra = [
            (name, node)
            for name, node, _, _ in lands(move)
            if name != key and name not in walked and (node.get("audio") or node.get("image"))
        ]
        if extra:
            found[key] = extra
            walked.update(name for name, _ in extra)
    return found


def _back_parts(
    root: Path,
    parts: list[_Part],
    stages: list[tuple[str, dict]],
    backs: dict[str, list[tuple[str, dict]]],
    notes: dict | None,
    audio_folder: str,
    image_folder: str,
    drawn: bool,
) -> None:
    """Each Back-only stage appended as a hidden part, with the chapter it hangs off saying so."""
    at = {key: number for number, (key, _) in enumerate(stages)}
    for key, nodes in backs.items():
        number = at.get(key)
        if number is None:
            continue
        for name, stage in nodes:
            note = notes.get(name) if notes else None
            title = _part_title(note.get("title")) if isinstance(note, dict) else _part_title(stage.get("text"))
            parts.append(
                _Part(
                    title=title or "",
                    audio=_asset(root, audio_folder, stage.get("audio")),
                    lines=_part_text(root, stage.get("audio")),
                    next=(),
                    image=_stage_picture(root, image_folder, name, stage, drawn),
                    autoplay=False,
                    hidden=True,
                )
            )
            parts[number] = replace(parts[number], back=len(parts) - 1)


def _card_pictures(
    root: Path,
    folder: str,
    order: list[tuple[str, dict]],
    lands: Callable[[object], list[Landed]],
    drawn: bool,
    opening: str | None = None,
    menu: object = None,
) -> dict[str, Path]:
    """Each part's picture, taken from the card the player reaches it from.

    A story pack draws one picture per card, and the part behind that card keeps
    showing it, so the card is where the pack keeps the part's illustration. Only the
    card a part is landed on from counts: the story's own cover sits further up the
    graph, and every part would take that one picture.

    The chain is followed past a card to the part it introduces, and past an option to
    the part it leads to. A choice option carries the illustration of the part it was
    offered for, and it is walked before the card it leads on to, so it is the one that
    reaches the part: the card's own picture is the same for every part of the story.
    The screen the story opens on is left out — its picture is the cover, which sits
    above every part rather than on the way to one of them.
    """
    parts = {key for key, _ in _story_stages(order, menu)}
    found: dict[str, Path] = {}

    def landed(move: object, walked: set[str]) -> list[str]:
        reached: list[str] = []
        for key, stage, _, _ in lands(move):
            if key in walked:
                continue
            walked.add(key)
            if key in parts:
                reached.append(key)
            else:
                reached += landed(stage.get("ok") or stage.get("okTransition"), walked)
        return reached

    for key, stage in order:
        if key in parts or key == opening:
            continue
        picture = _stage_picture(root, folder, key, stage, drawn)
        if picture is None:
            continue
        for part in landed(stage.get("ok") or stage.get("okTransition"), {key}):
            found.setdefault(part, picture)
    return found


def _card_grounds(
    root: Path,
    folder: str,
    order: list[tuple[str, dict]],
    lands: Callable[[object], list[Landed]],
    drawn: bool,
    menu: object = None,
) -> dict[str, Path]:
    """Each part's card picture: the one the card that announces it is drawn over.

    A story whose player numbers its chapters marks each one on its own card, and that
    card carries a picture of its own — the Flam's key with its coloured cord. It is not
    the picture the chapter shows while it plays: the store's player draws one scene
    behind every part alike, whatever card introduced it. So it is read off the card, and
    kept apart from the part's own picture. Only a graph that names its chapter cards
    says anything here; the cards of a story pack are its parts' pictures already.
    """
    parts = {key for key, _ in _story_stages(order, menu)}
    found: dict[str, Path] = {}
    for key, stage in order:
        if key in parts or stage.get("role") != "chapter":
            continue
        picture = _stage_picture(root, folder, key, stage, drawn)
        if picture is None:
            continue
        for landed, _, _, _ in lands(stage.get("ok") or stage.get("okTransition")):
            if landed in parts:
                found.setdefault(landed, picture)
    return found


def _card_audio(
    root: Path,
    folder: str,
    order: list[tuple[str, dict]],
    lands: Callable[[object], list[Landed]],
    opening: str | None = None,
    menu: object = None,
) -> dict[str, Path]:
    """Each part's card sound, taken from the card the player reaches it from.

    A story pack speaks its own announcement on the card before each part. That sound
    is the pack's, and it is what the story was heard with: saying it again would put
    another voice over the same words, and count the parts as they stand now rather
    than as the story counted them. Only the card a part is landed on from counts, and
    the stage the story opens on is left out — its sound is the title the player
    already plays before any part.
    """
    parts = {key for key, _ in _story_stages(order, menu)}
    found: dict[str, Path] = {}
    for key, stage in order:
        if key in parts or key == opening:
            continue
        sound = _asset(root, folder, stage.get("audio"))
        if sound is None:
            continue
        for part, _, _, _ in lands(stage.get("ok") or stage.get("okTransition")):
            if part in parts:
                found.setdefault(part, sound)
    return found


def _menu_stages(actions: object) -> set[str]:
    """The cards the graph's own chapter menu holds."""
    entries = actions.get("m") if isinstance(actions, dict) else None
    return {
        entry["stage"]
        for entry in entries or ()
        if isinstance(entry, dict) and isinstance(entry.get("stage"), str)
    }


def _named_parts(
    order: list[tuple[str, dict]],
    parts: set[str],
    lands: Callable[[object], list[Landed]],
    menu: object = None,
) -> set[str]:
    """The parts the story's own player counts as its chapters.

    A story that numbers its chapters says so on the card it announces each one on: the
    graph keeps that mark, or holds those cards in its own chapter menu. The screens a
    chapter runs through after that card carry no mark of their own, and the story's own
    list holds none of them. A graph that marks nothing says nothing about its own list,
    and every part is counted.
    """
    named = {key for key, stage in order if stage.get("role") == "chapter"} | _menu_stages(menu)
    found: set[str] = set()
    for key, stage in order:
        if key not in named:
            continue
        for landed, _, _, _ in lands(stage.get("ok") or stage.get("okTransition")):
            if landed in parts:
                found.add(landed)
    return found


def _walked_moves(order: list[tuple[str, dict]], start: object) -> list[object]:
    """Every move the story's stages make, and the one it starts on."""
    return [start] + [stage.get("ok") or stage.get("okTransition") for _, stage in order]


def _telmi_story(root: Path, folder: str | None) -> _Story:
    metadata = _read_json(child_ci(root, "metadata.json"))
    nodes = _read_json(child_ci(root, "nodes.json"))
    notes = _read_json(child_ci(root, "notes.json"))
    credits = _credits(metadata.get("description"))
    lands = _graph_lands(nodes.get("stages"), nodes.get("actions"))
    start = nodes.get("startAction")
    menu = nodes.get("actions")
    order = _follow(lands, start)
    targets, gates = _part_targets(
        order, lands, _choice_actions(_walked_moves(order, start), lands, start), menu
    )
    operations = _stage_ops(order, "inventoryReset", menu)
    drawn = _drawn_cards(nodes)
    cards = _card_pictures(root, "images", order, lands, drawn, menu=menu)
    sounds = _card_audio(root, "audios", order, lands, menu=menu)
    stages = _story_stages(order, menu)
    named = _named_parts(order, {key for key, _ in stages}, lands, menu)
    parts: list[_Part] = []
    for key, stage in stages:
        note = notes.get(key)
        title = _part_title(note.get("title")) if isinstance(note, dict) else None
        ops, reset = operations.get(key, ((), False))
        parts.append(
            _Part(
                title=title or "",
                audio=_asset(root, "audios", stage.get("audio")),
                lines=_part_text(root, stage.get("audio")),
                items=ops,
                reset=reset,
                next=targets.get(key),
                gates=gates.get(key, ()),
                image=_stage_picture(root, "images", key, stage, drawn) or cards.get(key),
                card_audio=sounds.get(key),
                autoplay=_stage_autoplay(stage),
                listed=key in named,
            )
        )
    _back_parts(root, parts, stages, _back_stages(order, lands), notes, "audios", "images", drawn)
    return _Story(
        title=_text(metadata.get("title")) or folder or "Untitled",
        identifier=_text(metadata.get("uuid")),
        card_uuid=_text(metadata.get("card_uuid")),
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
    lands = _studio_lands(story)
    cover = next(
        (node for node in story.get("stageNodes") or [] if isinstance(node, dict) and node.get("type") == "cover"),
        None,
    )
    opening = (cover or {}).get("okTransition")
    order: list[tuple[str, dict]] = (
        [(cover.get("uuid"), cover)] + _follow(lands, opening, known=[cover.get("uuid")])
        if cover is not None
        else []
    )
    targets, gates = _part_targets(order, lands, _choice_actions(_walked_moves(order, opening), lands, opening))
    stages = _story_stages(order)
    listed = [title for title in _LISTED_PART.findall(story.get("description") or "")]
    opening = (cover or {}).get("uuid")
    cards = _card_pictures(root, "assets", order, lands, True, opening)
    sounds = _card_audio(root, "assets", order, lands, opening)
    parts: list[_Part] = []
    for index, (key, stage) in enumerate(stages):
        name = _text(stage.get("name")) or ""
        # The part list under the credits is the only text a Lunii archive carries;
        # its own stage names are the graph's, not the part's title.
        title = listed[index] if len(listed) == len(stages) else ("" if _STAGE_NAME.match(name) else name)
        parts.append(
            _Part(
                title=title,
                audio=_asset(root, "assets", stage.get("audio")),
                lines=(),
                next=targets.get(key),
                gates=gates.get(key, ()),
                image=_stage_picture(root, "assets", key, stage, True) or cards.get(key),
                card_audio=sounds.get(key),
                autoplay=_stage_autoplay(stage),
            )
        )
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
    return _graph_story(root, _read_lua(root / "script" / "nodes.lua"), folder)


def _flam_store_story(root: Path, folder: str | None) -> _Story:
    return _graph_story(root, flam_store.read_graph(root), folder)


def _lunii_story(root: Path, folder: str | None) -> _Story:
    return _graph_story(root, lunii_tables.read_tables(root), folder)


def _graph_story(root: Path, graph: dict, folder: str | None) -> _Story:
    """The story a stage graph describes, reading its pictures and sounds off the folder."""
    meta = graph.get("meta") if isinstance(graph.get("meta"), dict) else {}
    title = graph.get("title") if isinstance(graph.get("title"), dict) else {}
    lands = _graph_lands(graph.get("stages"), graph.get("actions"))
    start = graph.get("start")
    menu = graph.get("actions")
    order = _follow(lands, start)
    targets, gates = _part_targets(
        order, lands, _choice_actions(_walked_moves(order, start), lands, start), menu
    )
    operations = _stage_ops(order, "reset", menu)
    drawn = _drawn_cards(graph)
    cards = _card_pictures(root, "img", order, lands, drawn, menu=menu)
    grounds = _card_grounds(root, "img", order, lands, drawn, menu=menu)
    # The scene the story's own player draws behind a part that names no picture of its own:
    # it is what every chapter is seen against, whatever card introduced it.
    scene = _asset(root, "img", graph.get("player"))
    sounds = _card_audio(root, "sounds", order, lands, menu=menu)
    stages = _story_stages(order, menu)
    named = _named_parts(order, {key for key, _ in stages}, lands, menu)
    parts: list[_Part] = []
    for key, stage in stages:
        ops, reset = operations.get(key, ((), False))
        parts.append(
            _Part(
                title=_part_title(stage.get("text")),
                audio=_asset(root, "sounds", stage.get("audio")),
                lines=_part_text(root, stage.get("audio")),
                items=ops,
                reset=reset,
                next=targets.get(key),
                gates=gates.get(key, ()),
                image=_stage_picture(root, "img", key, stage, drawn) or scene or cards.get(key),
                card_image=grounds.get(key),
                card_audio=sounds.get(key),
                autoplay=_stage_autoplay(stage),
                listed=key in named,
                listed_at=stage.get("order") if isinstance(stage.get("order"), int) else None,
            )
        )
    _back_parts(root, parts, stages, _back_stages(order, lands), None, "sounds", "img", drawn)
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
        card_uuid=_pack_uuid(root),
        cover=_asset(root, "img", title.get("image")),
    )


def read_story(pack: StoryPack, level: str = "chapter") -> Book:
    """The story's parts, as the part list a DAISY pack would give.

    A story is already cut: its parts are its stages, every one of them, including the
    stages that carry no audio and no words — a picture, an inventory change or a wheel
    to scroll through is a part of the story too. Dropping one would drop the choices
    that lead to it, and the picture it shows. `sentence` cuts each one again, at the
    timings of the text the story carries beside its audio; `paragraph` finds nothing
    finer than the parts themselves.
    """
    if pack.layout == "yoto":
        # The card is already cut at its chapters, and carries no text to cut finer.
        return yoto.read_yoto(pack)
    if pack.layout == "telmi":
        story = _telmi_story(pack.root, pack.folder)
    elif pack.layout == "plain":
        story = _plain_story(pack.root, pack.folder)
    elif pack.layout == "flam-store":
        story = _flam_store_story(pack.root, pack.folder)
    elif pack.layout == "lunii":
        story = _lunii_story(pack.root, pack.folder)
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
                next=part.next,
                next_gates=part.gates,
                image=part.image,
                card_image=part.card_image,
                card_audio=part.card_audio,
                autoplay=part.autoplay,
                hidden=part.hidden,
                back=part.back,
                listed=part.listed,
                listed_at=part.listed_at,
            )
        )
    return Book(
        title=story.title,
        chapters=renumber_targets(chapters, range(len(chapters))),
        front_matter=(AudioSegment(story.cover_audio),) if story.cover_audio else (),
        author=story.author,
        language=story.language,
        publisher=story.publisher,
        narrator=story.narrator,
        identifier=story.identifier,
        card_uuid=story.card_uuid,
        inventory=story.inventory,
        cover=story.cover,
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
    if pack.layout in ("studio", "lunii"):
        return "lunii"
    if pack.layout in ("plain", "flam-store"):
        return "flam"
    if pack.layout == "yoto":
        # The Yoto player shows a 16x16 icon and nothing else: the export carries no
        # picture drawn for any screen, only the card's sleeve.
        return "yoto"
    for name in ("title.png", "cover.png"):
        size = png_size(child_ci(pack.root, name))
        if size is None:
            continue
        for player, (scene, _) in images.SCREENS.items():
            if size == scene:
                return player
    return "telmi"
