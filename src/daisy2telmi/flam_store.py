"""The story a Flam's own store sold, read back out of the scripts it ships.

A story the store sold is not built on the graph our launcher reads. It is a set of Lua
scripts: `main.lua` picks the branch the player is on, each branch script holds one function
per screen, and every one of them hands the screen to a module of the store's own player -
`audio-player` for a part, `list-choice` for a wheel of options, `horizontal-notification`
for an item the story has just given the player. This reads those scripts back into the graph
our launcher writes, so the story can be rebuilt as a pack of ours: its own pictures, its own
sounds, and a `script/nodes.lua` the launcher can walk.

Each screen lands in the graph as the part of the story it really is. The store's
`audio-player` screen is a part; the chapter title it was introduced by becomes the card that
card-introduces it; a `list-choice` is a part that asks a question and an action whose entries
are its options; a `horizontal-notification` is a card introducing the part it runs on to, and
the item it hands over is granted on that part. A `Condition_*` function is neither: it is a
fork the story walks through on its own, so it becomes an action whose entries are the screens
it can call.

What the store's player keeps to itself does not come across. Its `collection` screens are the
story's inventory and its souvenirs, and our launcher has screens of its own for both; the two
lists come across as the one collection our player has, the malle first and the souvenirs after
them, each unlocked by the screen that hands it over. A `Condition_*` fork is written as the test
it is: `saved.locked` and `saved.hidden` are the store's two ways of saying an item has not been
won yet, so each arm of the fork is gated on that item's count and the store's own player takes
the arm whose test passes. The per-chapter `*_played` marks those tests keep beside them have no
count to be written as.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .extractor import looser_gate

RUNTIME_SCRIPTS = Path(__file__).parent / "flam_runtime" / "runtime" / "script"

_TOKEN = re.compile(
    r"""\s+
      | --\[(?s:.*?)\]
      | --[^\n]*
      | "(?:[^"\\]|\\.)*"
      | '(?:[^'\\]|\\.)*'
      | -?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?)
      | [A-Za-z_][A-Za-z0-9_.]*
      | [\[\]{}().,;:=<>!~+\-*/%#&|^]
    """,
    re.VERBOSE,
)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\Z")
_OPEN = {"if", "do", "function", "repeat"}
_CLOSE = {"end", "until"}
_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_GRANT = re.compile(r"state\.(inventory|compendium)\.([A-Za-z0-9_]+)\.saved\.(hidden|locked)\Z")
_HOLDING = re.compile(r"state\.(inventory|compendium)\.([A-Za-z0-9_]+)\Z")
# The `setup()` call that names the picture the player draws behind the parts it plays.
_PLAYER_COVER = re.compile(r'setDefaultAudioPlayerCover\(\s*("(?:[^"\\]|\\.)*")')
# How the scripts write a flag tested the other way round.
_NEGATING = (["==", "false"], ["~=", "true"])
_BUILTINS = ("Global.", "table.", "string.", "math.", "state.", "context_menu.")
_BARE_BUILTINS = {"require", "print", "ipairs", "pairs", "error", "assert", "tostring", "tonumber", "select"}
# A keyword followed by `(` is the story testing something, not calling one of its own screens.
_KEYWORDS = {
    "if", "then", "else", "elseif", "end", "for", "in", "while", "do", "repeat", "until",
    "function", "local", "return", "break", "and", "or", "not", "nil", "true", "false",
}

# What each screen of the store's player is in the graph our launcher writes.
_PART = "part"
_CARD = "card"
_CHOICE = "choice"
_FORK = "fork"
_OWN = "own"
SCREENS = {
    "audio-player": _PART,
    "modal-info": _PART,
    "horizontal-notification": _CARD,
    "notification": _CARD,
    "list-choice": _CHOICE,
    "list-choice-circular": _CHOICE,
    "image-choice": _CHOICE,
    "list-quiz": _CHOICE,
    "title-card": _OWN,
    "title-screen": _OWN,
    "collection": _OWN,
    "detail": _OWN,
}
# The buttons of a `modal-info`, and the ones of a choice list.
CHOICES = ("choices",)
OPTION_FIELDS = ("label", "audio", "img", "cb")
CHAPTER_FIELDS = ("label", "audio", "img")
# The main.lua functions that are the player's own menu, not a screen of the story.
MENU = ("Start", "EndStory", "LateralBackStory", "DisplayInventory", "DisplayCompendium")
# The story's own cover, kept beside its pictures.
THUMBNAIL = "thumbnail.lif"
# The picture the player draws behind a part when the story never names one of its own.
PLAYER_COVER = "player_cover.lif"
# The store's own "no picture": a story that names it shows nothing behind its parts.
EMPTY_PICTURE = "empty.lif"


class FlamStoreError(ValueError):
    """A story the store sold that these scripts do not describe."""


@dataclass(frozen=True)
class Name:
    """A value the script writes as a name rather than as text: a function to call, or a
    field of `state` the screen reads its wording from."""

    path: str


# One `if` the story's scripts are inside: the flags its current arm tests, whether that arm is an
# `else`, and how many arms the chain it belongs to has.
Arm = tuple[tuple[tuple[str, bool], ...], bool, int]


@dataclass
class Screen:
    """One function of the store's scripts: the screen it shows, and where it goes from there."""

    name: str
    script: str = ""
    module: str = ""
    args: dict = field(default_factory=dict)
    chapter: dict | None = None
    grants: tuple[str, ...] = ()
    calls: tuple[str, ...] = ()
    # One entry per call: the flags of the innermost `if` it sits behind, as `(<item>, <won>)`
    # pairs — `won` is true when that arm runs once the item has been picked up.
    guards: tuple[tuple[tuple[str, bool], ...], ...] = ()
    branch: str = ""
    jump: str = ""


@dataclass
class Scripts:
    """Every function the story ships, and the two collections its inventory script fills."""

    screens: dict[str, Screen] = field(default_factory=dict)
    inventory: dict[str, dict] = field(default_factory=dict)
    compendium: dict[str, dict] = field(default_factory=dict)
    title: dict = field(default_factory=dict)
    # The picture the story's `setup()` puts behind every part it plays; None until a script
    # has been read, and empty when one names the store's blank picture.
    player: str | None = None


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    at = 0
    while at < len(text):
        found = _TOKEN.match(text, at)
        if found is None:
            raise FlamStoreError(f"unexpected {text[at]!r}")
        at = found.end()
        piece = found[0]
        if not piece.isspace() and not piece.startswith("--"):
            out.append(piece)
    return out


def _unquote(token: str) -> str:
    body = token[1:-1]
    out: list[str] = []
    at = 0
    while at < len(body):
        char = body[at]
        if char != "\\":
            out.append(char)
            at += 1
            continue
        at += 1
        if at >= len(body):
            break
        mark = body[at]
        at += 1
        if mark in _ESCAPES or mark in ('"', "'", "\\"):
            out.append(_ESCAPES.get(mark, mark))
        elif mark == "\n":
            out.append("\n")
        elif mark == "z":
            while at < len(body) and body[at].isspace():
                at += 1
        elif mark == "x" and at + 2 <= len(body):
            out.append(chr(int(body[at : at + 2], 16)))
            at += 2
        elif mark.isdigit():
            digits = mark
            while at < len(body) and len(digits) < 3 and body[at].isdigit():
                digits += body[at]
                at += 1
            out.append(chr(int(digits, 10)))
        else:
            out.append(mark)
    return "".join(out)


def _quoted(token: str) -> bool:
    return bool(token) and token[0] in "\"'"


def _number(token: str) -> int | float:
    if token.startswith(("0x", "0X")):
        return int(token, 16)
    if "." in token or "e" in token or "E" in token:
        return float(token)
    return int(token)


def _balanced(tokens: list[str], at: int) -> int:
    """The index just past the bracket closing the one at `at`."""
    opening = tokens[at]
    closing = {"(": ")", "[": "]", "{": "}"}.get(opening, opening)
    depth = 0
    while at < len(tokens):
        if tokens[at] == opening:
            depth += 1
        elif tokens[at] in closing:
            depth -= 1
            if not depth:
                return at + 1
        at += 1
    raise FlamStoreError(f"the {opening} opened at {at} is never closed")


def _value(tokens: list[str], at: int) -> tuple[object, int]:
    """One value of a table: text, a number, a flag, another table, or a name the script reads."""
    if at >= len(tokens):
        return None, at
    piece = tokens[at]
    if _quoted(piece):
        return _unquote(piece), at + 1
    if piece == "{":
        return _fields(tokens, at)
    if piece == "(":
        at += 1
        found, at = _value(tokens, at)
        return found, _closing(tokens, at, ")")
    if piece == "function":
        return None, _end(tokens, at)
    if piece in ("true", "false", "nil"):
        return {"true": True, "false": False, "nil": None}[piece], at + 1
    if piece[0].isdigit() or (piece[0] == "-" and len(piece) > 1 and piece[1].isdigit()):
        return _number(piece), at + 1
    if _NAME.fullmatch(piece):
        return _named(tokens, at)
    return None, at + 1


def _named(tokens: list[str], at: int) -> tuple[object, int]:
    """One name, with the calls and the fields the script reaches through it.

    The name itself is what the value stands for: `state.compendium.inv_portes.notification
    .notif_title` is that field's text, and `Hotel_Fantastique_A.A09` is that function. A call
    is no value at all, so `Global.sortCollectionTable(state.inventory)` comes back as nothing.
    """
    piece = tokens[at]
    at += 1
    called = False
    while at < len(tokens):
        if tokens[at] == "(":
            at = _balanced(tokens, at)
            called = True
            continue
        if tokens[at] == "[":
            at = _balanced(tokens, at)
            continue
        if tokens[at] == "." and at + 1 < len(tokens) and _NAME.fullmatch(tokens[at + 1]):
            at += 2
            continue
        break
    return (None if called else Name(piece)), at


def _closing(tokens: list[str], at: int, token: str) -> int:
    return at + 1 if at < len(tokens) and tokens[at] == token else at


def _end(tokens: list[str], at: int) -> int:
    """The index just past the `end` closing the `function` at `at`."""
    depth = 0
    while at < len(tokens):
        if tokens[at] in _OPEN:
            depth += 1
        elif tokens[at] in _CLOSE:
            depth -= 1
            if not depth:
                return at + 1
        at += 1
    return at


def _fields(tokens: list[str], at: int) -> tuple[dict | list, int]:
    """One table: named fields keyed as spelled, the rest kept in the order they are written."""
    at += 1
    fields: dict[object, object] = {}
    position = 0
    while at < len(tokens) and tokens[at] != "}":
        piece = tokens[at]
        if piece in (",", ";"):
            at += 1
            continue
        if piece == "[":
            key, at = _value(tokens, at + 1)
            at = _closing(tokens, at, "]")
            at = _closing(tokens, at, "=")
            fields[key], at = _joined(tokens, at)
            continue
        if _NAME.fullmatch(piece) and at + 1 < len(tokens) and tokens[at + 1] == "=":
            at += 2
            fields[piece], at = _joined(tokens, at)
            continue
        position += 1
        fields[position], at = _joined(tokens, at)
    if position and len(fields) == position and all(step in fields for step in range(1, position + 1)):
        return [fields[step] for step in range(1, position + 1)], at + 1
    return fields, at + 1


def _joined(tokens: list[str], at: int) -> tuple[object, int]:
    """One value, and the ones `..` joins onto it: the scripts write a sentence in pieces."""
    found, at = _value(tokens, at)
    parts: list[object] = [found]
    while at < len(tokens) and tokens[at] == "." and at + 1 < len(tokens) and tokens[at + 1] == ".":
        at += 2
        piece, at = _value(tokens, at)
        parts.append(piece)
    if len(parts) == 1:
        return parts[0], at
    if all(isinstance(part, str) for part in parts):
        return "".join(parts), at
    named = [part for part in parts if isinstance(part, Name)]
    return (named[0] if len(named) == 1 else None), at


def _functions(tokens: list[str]) -> list[tuple[str, list[str]]]:
    """Every `function <name> ... end`, with the tokens of its body."""
    out: list[tuple[str, list[str]]] = []
    at = 0
    while at < len(tokens):
        if tokens[at] == "function":
            name = tokens[at + 1] if at + 1 < len(tokens) else ""
            at += 2
            depth = 1
            body: list[str] = []
            while at < len(tokens) and depth:
                piece = tokens[at]
                if piece in _OPEN:
                    depth += 1
                elif piece in _CLOSE:
                    depth -= 1
                    if not depth:
                        at += 1
                        break
                body.append(piece)
                at += 1
            if _NAME.fullmatch(name):
                out.append((name, body))
            continue
        at += 1
    return out


def _argument(tokens: list[str], at: int) -> object:
    """The one table a call like `setProgression({...})` is handed."""
    at += 1
    if at >= len(tokens) or tokens[at] != "(":
        return None
    at += 1
    found, at = _value(tokens, at)
    return found


def _tests(tokens: list[str], at: int) -> tuple[tuple[tuple[str, bool], ...], int]:
    """The item flags one `if` tests, and the index just past the `then` closing its condition.

    Only the flags our graph has room for come across: `saved.locked` and `saved.hidden` are the
    two ways the store marks an item not yet won, and the per-chapter `*_played` marks its player
    keeps beside them are left out. A condition joined by `or` tests several things at once, so
    none of it is carried.
    """
    found: list[tuple[str, bool]] = []
    joined = False
    depth = 0
    negated = False
    while at < len(tokens):
        piece = tokens[at]
        if piece == "then" and not depth:
            return (tuple(found) if not joined else ()), at + 1
        if piece in _OPEN:
            depth += 1
        elif piece in _CLOSE:
            depth -= 1
        elif piece == "or":
            joined = True
        elif piece == "not":
            negated = True
        elif _NAME.fullmatch(piece) and piece.startswith("state."):
            held = _GRANT.fullmatch(piece)
            if held is not None:
                compared = tokens[at + 1 : at + 3]
                found.append((held[2], negated or compared in _NEGATING))
            negated = False
        at += 1
    return (), at


def _arm(arms: list[Arm]) -> tuple[tuple[str, bool], ...]:
    """The flags one call of the story's scripts sits behind, read the way that arm tests them.

    The `else` arm of a test runs when the test fails. Negating a whole conjunction is not
    negating each of its flags, so an `else` arm sitting behind more than one is left ungated —
    and so is the last arm of an `if`/`elseif` chain, whose `else` runs whenever none of the
    chain's tests held, not only when the last one fails. Leaving it ungated keeps the chain's
    fallback reachable, which matters: a player given entries that all fail starts the story over.
    """
    if not arms:
        return ()
    tests, negated, branches = arms[-1]
    if negated and (len(tests) != 1 or branches > 1):
        return ()
    return tuple((item, flag != negated) for item, flag in tests)


def _screen(name: str, script: str, body: list[str], scripts: Scripts) -> Screen:
    """What one function of the story's scripts shows, and where its buttons go."""
    screen = Screen(name=name, script=script)
    arms: list[Arm] = []
    at = 0
    while at < len(body):
        piece = body[at]
        if piece == "if":
            tests, at = _tests(body, at + 1)
            arms.append((tests, False, 1))
            continue
        elif piece == "elseif":
            tests, at = _tests(body, at + 1)
            arms[-1:] = [(tests, False, 1 if not arms else arms[-1][2] + 1)]
            continue
        elif piece == "else":
            if arms:
                arms[-1] = (arms[-1][0], True, arms[-1][2])
        elif piece in _CLOSE:
            if arms:
                arms.pop()
        elif piece in _OPEN:
            arms.append(((), False, 1))
        elif piece.endswith(".load_module") or piece == "load_module":
            found = _create(body, at)
            if found is not None:
                screen.module, args, at = found
                if isinstance(args, dict):
                    screen.args = args
                continue
        elif piece.endswith(".setProgression"):
            table = _argument(body, at)
            if isinstance(table, dict) and isinstance(table.get("chapterData"), dict):
                screen.chapter = table["chapterData"]
        elif piece.endswith(".loadBranch"):
            given = _argument(body, at)
            if isinstance(given, str):
                screen.branch = given
        elif piece == "Global.current_branch" and at + 1 < len(body) and body[at + 1] == "[":
            given = body[at + 2] if at + 2 < len(body) else ""
            if _quoted(given):
                screen.jump = _unquote(given)
        elif _NAME.fullmatch(piece) and piece.startswith("state."):
            held = _HOLDING.fullmatch(piece)
            following = body[at + 1] if at + 1 < len(body) else ""
            if held and following == "=" and body[at + 2 : at + 3] == ["{"]:
                table, at = _fields(body, at + 2)
                if isinstance(table, dict):
                    where = scripts.inventory if held[1] == "inventory" else scripts.compendium
                    where[held[2]] = table
                continue
            grant = _GRANT.fullmatch(piece)
            if grant and following == "=" and body[at + 2 : at + 3] == ["false"]:
                screen.grants += (grant[2],)
        elif (
            _NAME.fullmatch(piece)
            and body[at + 1 : at + 2] == ["("]
            and body[at - 1 : at] != ["."]
            and not piece.startswith(_BUILTINS)
            and piece not in _BARE_BUILTINS
            and piece not in _KEYWORDS
            and _bare(piece) != _bare(name)
        ):
            screen.calls += (piece,)
            screen.guards += (_arm(arms),)
        at += 1
    if screen.module == "title-card":
        scripts.title = screen.args
    return screen


def _create(tokens: list[str], at: int) -> tuple[str, object, int] | None:
    """`Global.load_module("<module>", "<version>").create({...})`, and the table it is handed."""
    at += 1
    if at >= len(tokens) or tokens[at] != "(":
        return None
    at += 1
    module = _unquote(tokens[at]) if _quoted(tokens[at]) else ""
    at = _balanced(tokens, at - 1)
    shown = tokens[at : at + 2]
    if shown not in ([".", "create"], [".", "display"]):
        return None
    at += 2
    if at < len(tokens) and tokens[at] == "(":
        at += 1
    args, at = _value(tokens, at)
    return module, args, at


def _read(root: Path) -> Scripts:
    """Every script the story ships: its own, apart from the player modules it calls."""
    scripts = Scripts()
    for path in _story_scripts(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise FlamStoreError(f"could not read {path.name}: {exc}") from exc
        if scripts.player is None:
            scripts.player = _player_cover(text)
        stem = path.stem
        for name, body in _functions(_tokens(text)):
            screen = _screen(name, stem, body, scripts)
            scripts.screens[name] = screen
    return scripts


def _story_scripts(root: Path) -> list[Path]:
    """The scripts in the story's own `script/` folder, which are not the player's modules."""
    folder = root / "script"
    runtime = {path.name for path in RUNTIME_SCRIPTS.glob("*.lua")} if RUNTIME_SCRIPTS.is_dir() else set()
    found = [path for path in sorted(folder.glob("*.lua")) if path.name not in runtime]
    main = root / "main.lua"
    return ([main] if main.is_file() else []) + found


def _player_cover(text: str) -> str:
    """The picture the story's `setup()` puts behind every part it plays.

    The store's `audio-player` draws `Global.apDefaultCover` unless the screen it is showing
    names a picture of its own, and a story sets that default once, in its `setup()`. It is
    the scene the player shows *through* a chapter, which is not the picture the card's list
    shows the story under, nor the small key its chapter book draws for a chapter. A story
    that names none gets the player's own default; one that names the store's blank picture
    shows nothing.
    """
    found = _PLAYER_COVER.search(text)
    name = _unquote(found[1]) if found else PLAYER_COVER
    return "" if name.strip().lower() == EMPTY_PICTURE else name.strip()


def _kind(screen: Screen) -> str:
    """Which part of the graph one screen of the store's player becomes."""
    if screen.module:
        kind = SCREENS.get(screen.module)
        if kind is None:
            kind = _PART if isinstance(screen.args.get("audio_path"), str) else _CARD
        return kind
    if screen.calls or screen.jump:
        return _FORK
    return _OWN


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _name(value: object) -> str | None:
    return value.path if isinstance(value, Name) else None


def _entry(scripts: Scripts) -> str | None:
    """The function the story opens on: the chapter the store numbered first.

    A story whose screens carry no chapter numbering at all opens on the first one of them
    that plays a part of its own.
    """
    chapters = [
        (screen.chapter.get("order"), name)
        for name, screen in scripts.screens.items()
        if isinstance(screen.chapter, dict) and isinstance(screen.chapter.get("order"), int)
    ]
    if chapters:
        return min(chapters)[1]
    for screen in scripts.screens.values():
        if isinstance(screen.chapter, dict):
            return screen.name
    for screen in scripts.screens.values():
        if _kind(screen) == _PART:
            return screen.name
    return None


def _bare(name: str) -> str:
    return name.rsplit(".", 1)[-1]


class _Graph:
    """The story's screens, written as the graph our launcher reads."""

    def __init__(self, scripts: Scripts) -> None:
        self.screens = scripts.screens
        self.jumps = {
            screen.name: self._branch_target(screen)
            for screen in scripts.screens.values()
            if screen.jump
        }
        # The store keeps its malle and its souvenirs in two lists; our player has one collection.
        self.tables = {"inventory": scripts.inventory, "compendium": scripts.compendium}
        self.rows: dict[str, dict] = {}
        for table in (scripts.inventory, scripts.compendium):
            for key, row in sorted(table.items(), key=lambda item: (_order(item[1]), item[0])):
                self.rows.setdefault(key, row)
        self.items = list(self.rows)
        self.at = {key: number for number, key in enumerate(self.items)}
        self.stages: dict[str, dict] = {}
        self.actions: dict[str, list[dict]] = {}
        self.landed: dict[str, str | None] = {}
        self.keys: dict[str, str] = {}
        self.grants: dict[str, list[dict]] = {}
        self.start: dict = {}

    def _branch_target(self, screen: Screen) -> str | None:
        """The function `Global.current_branch["<name>"]()` calls, in the branch it just loaded."""
        if not screen.jump:
            return None
        table = screen.branch.replace("-", "_")
        for name in self.screens:
            if name == f"{table}.{screen.jump}":
                return name
        for name in self.screens:
            if _bare(name) == screen.jump and name != screen.name:
                return name
        return None

    def _key(self, name: str) -> str:
        """Our stage name for one of the story's functions: its own name, kept short."""
        known = self.keys.get(name)
        if known is not None:
            return known
        bare = _bare(name)
        key = bare if bare not in set(self.keys.values()) else f"{self.screens[name].script}.{bare}"
        self.keys[name] = key
        return key

    def _resolve(self, name: str | None, seen: frozenset[str] = frozenset()) -> str | None:
        """The story function a button names, following the jumps `main.lua` makes on its way."""
        if not name or name in MENU or name in seen:
            return None
        jumped = self.jumps.get(name)
        if jumped is not None:
            return self._resolve(jumped, seen | {name})
        return name if name in self.screens else None

    def _move(self, name: str | None, branch: bool = False) -> dict | None:
        landed = self._ensure(name, branch) if name else None
        return {"action": landed, "index": 0} if landed else None

    def _word(self, value: object) -> str | None:
        """The wording a screen reads out of the story's own collections.

        A souvenir announcement writes none of its own: its heading, its line, its sound and its
        picture are the `notification` fields the inventory script fills for that souvenir.
        """
        if isinstance(value, str):
            return _text(value)
        if not isinstance(value, Name):
            return None
        parts = value.path.split(".")
        table = self.tables.get(parts[1]) if parts[:1] == ["state"] and len(parts) > 2 else None
        found: object = table
        for step in parts[2:]:
            if not isinstance(found, dict):
                return None
            found = found.get(step)
        return _text(found)

    def _ensure(self, name: str | None, branch: bool = False) -> str | None:
        """The key a move lands on to show this function, writing the screens it needs first.

        `branch` marks a move the player picks: one entry of a choice list, or one arm of a
        `Condition_*` fork. The part a picked move runs on to waits for OK, the way a Telmi story
        stops on the scene its own choice leads to; a move the story walks on its own runs on.
        """
        name = self._resolve(name)
        if name is None:
            return None
        if name in self.landed:
            if branch:
                self._wait(name)
            return self.landed[name]
        screen = self.screens[name]
        kind = _kind(screen)
        if kind == _OWN:
            self.landed[name] = None
            return None
        key = self._key(name)
        card = f"{key}_c" if screen.chapter and kind != _FORK else None
        self.landed[name] = card or key
        if kind == _FORK:
            self.actions[key] = [
                {"stage": target, **({"conditions": list(gate)} if gate else {})}
                for target, gate in self._targets(screen)
            ]
            return self.landed[name]
        stage: dict = {"ctrl": {"ok": True, "home": True, "autoplay": kind != _CARD and not branch}}
        title = self._word(screen.args.get("song_name")) or self._word(screen.args.get("title"))
        if kind == _CARD:
            title = self._word(screen.args.get("upText")) or title
        if title:
            stage["text"] = title
        sound = (
            self._word(screen.args.get("audio_path"))
            or self._word(screen.args.get("audio"))
            or self._word(screen.args.get("title_audio"))
        )
        if sound:
            stage["audio"] = sound
        picture = (
            self._word(screen.args.get("image"))
            or self._word(screen.args.get("image_path"))
            or self._word(screen.args.get("title_image"))
        )
        if picture:
            stage["image"] = picture
        if kind == _CHOICE:
            options = self._options(key, screen)
            if options:
                self.actions[f"{key}_ch"] = [{"stage": option} for option in options]
                stage["ok"] = {"action": f"{key}_ch", "index": 0}
            else:
                stage["ok"] = self._move(self._callback(screen))
        else:
            stage["ok"] = self._move(self._callback(screen))
        # A notification the player sees something on is a beat of the story, and keeps a Back of
        # its own like every other part. One that shows nothing is only a step on the way to the
        # next screen, and the rebuilt story has no stage of its own for it.
        if kind != _CARD or title or sound or picture:
            stage["home"] = self.start
        number = (screen.chapter or {}).get("order")
        if isinstance(number, int):
            # The place the store's own chapter book holds this chapter: its view walks the
            # numbers 1..n and takes the chapter carrying each, not the order its story reaches them.
            stage["order"] = number
        self.stages[key] = stage
        self.actions[key] = [{"stage": key}]
        if card:
            chapter = screen.chapter or {}
            self.stages[card] = {
                "text": _text(chapter.get("label")) or stage.get("text") or "",
                "audio": _text(chapter.get("audio")),
                "image": _text(chapter.get("img")),
                "ok": {"action": key, "index": 0},
                "home": None,
                "ctrl": {"ok": True, "home": True, "autoplay": True},
                "role": "chapter",
            }
            self.actions[card] = [{"stage": card}]
        self._grant(name, key, kind)
        return self.landed[name]

    def _wait(self, name: str) -> None:
        """Stop the part a picked move runs on to, whichever move wrote it first."""
        stage = self.stages.get(self._key(name))
        if stage is not None:
            stage["ctrl"]["autoplay"] = False

    def _callback(self, screen: Screen) -> str | None:
        """The function the screen's own button calls, under whichever name that module uses."""
        for field in ("callback", "cb", "primary_button_cb"):
            named = _name(screen.args.get(field))
            if named:
                return named
        return None

    def _targets(self, screen: Screen) -> list[tuple[str, tuple[dict, ...]]]:
        """The screens a `Condition_*` function can call, each with the test that reaches it.

        A test calling another test is written as one action: our graph has no name a second
        test could be reached by, so the screens the inner one can call stand in the outer's
        place, each keeping the test it really sits behind.
        """
        return self._lands(screen, frozenset(), ())

    def _lands(
        self, screen: Screen, seen: frozenset[str], outer: tuple[tuple[str, bool], ...]
    ) -> list[tuple[str, tuple[dict, ...]]]:
        found: list[tuple[str, tuple[dict, ...]]] = []
        for call, guard in zip(screen.calls, screen.guards):
            # A test inside another test is only reached when both hold, so the arms of an
            # inlined test keep the flags the test around it was already waiting for.
            for landed, gate in self._call_lands(call, seen | {screen.name}, outer + guard):
                self._reach(found, landed, gate)
        jumped = self._ensure(self.jumps.get(screen.name), True)
        if jumped:
            self._reach(found, jumped, self._conditions(outer))
        return found

    def _reach(self, found: list[tuple[str, tuple[dict, ...]]], landed: str, gate: tuple[dict, ...]) -> None:
        """One more screen the story can call, keeping the looser of the two ways to reach it.

        Two arms calling the same screen are two entries of the same action, which is how the
        store's player reads them too: it takes the first whose test passes.
        """
        for number, (key, held) in enumerate(found):
            if key != landed:
                continue
            found[number] = (landed, looser_gate(held, gate))
            return
        found.append((landed, gate))

    def _call_lands(
        self, name: str, seen: frozenset[str], guard: tuple[tuple[str, bool], ...]
    ) -> list[tuple[str, tuple[dict, ...]]]:
        resolved = self._resolve(name, seen)
        if resolved is None:
            return []
        if resolved not in seen and _kind(self.screens[resolved]) == _FORK:
            return self._lands(self.screens[resolved], seen | {resolved}, guard)
        landed = self._ensure(resolved, True)
        return [(landed, self._conditions(guard))] if landed else []

    def _conditions(self, guard: tuple[tuple[str, bool], ...]) -> tuple[dict, ...]:
        """The graph's own test for one arm of a fork, on the item the store's test looks at.

        `saved.locked` and `saved.hidden` are the store's two ways of saying the item has not
        been won yet, so the arm that runs while the test holds waits for a count of none; the
        arm behind `not` waits for the item to be there. A flag naming an item the story's own
        inventory script never declared is left out, and an arm waiting for one item both to be
        and not to be there is left ungated rather than written unreachable.
        """
        rows: dict[int, dict] = {}
        for item, held in guard:
            at = self.at.get(item)
            if at is None:
                continue
            row = {"comparator": 4, "item": at, "number": 1} if held else {"comparator": 2, "item": at, "number": 0}
            known = rows.get(at)
            if known is not None and known != row:
                return ()
            rows[at] = row
        return tuple(rows.values())

    def _options(self, key: str, screen: Screen) -> list[str]:
        """One stage per entry of a choice list, each introducing the part it leads to."""
        raw = screen.args.get("choices")
        options: list[str] = []
        if not isinstance(raw, list):
            return options
        for position, entry in enumerate(raw):
            if not isinstance(entry, dict):
                continue
            option = f"{key}_{position}"
            stage: dict = {"ctrl": {"ok": True, "home": False, "autoplay": False}}
            label = self._word(entry.get("label"))
            if label:
                stage["text"] = label
            sound = self._word(entry.get("audio"))
            if sound:
                stage["audio"] = sound
            picture = self._word(entry.get("img"))
            if picture:
                stage["image"] = picture
            stage["ok"] = self._move(_name(entry.get("cb")), True)
            self.stages[option] = stage
            self.actions[option] = [{"stage": option}]
            options.append(option)
        return options

    def _grant(self, name: str, key: str, kind: str) -> None:
        """The items a screen hands over, written onto the part that plays after them."""
        screen = self.screens[name]
        if not screen.grants:
            return
        operations = [
            {"type": 2, "item": self.items.index(item), "number": 1}
            for item in screen.grants
            if item in self.items
        ]
        if not operations:
            return
        holder = key if kind != _CARD else self._part_of(key)
        if holder is None:
            return
        self.grants.setdefault(holder, []).extend(operations)

    def _part_of(self, key: str) -> str | None:
        """The part a card runs on to: the first stage behind it that the player can go back from."""
        seen: set[str] = {key}
        while True:
            stage = self.stages.get(key) or {}
            if stage.get("home"):
                return key
            move = stage.get("ok")
            if not isinstance(move, dict):
                return None
            entries = self.actions.get(move.get("action")) or []
            landed = next(
                (entry["stage"] for entry in entries if isinstance(entry, dict) and entry.get("stage") not in seen),
                None,
            )
            if landed is None:
                return None
            seen.add(landed)
            key = landed

    def build(self, entry: str) -> str | None:
        start = self._key(entry)
        self.start = {"action": start, "index": 0}
        landed = self._ensure(entry)
        for name in self.screens:
            self._ensure(name)
        for key, operations in self.grants.items():
            stage = self.stages.get(key)
            if stage is not None:
                stage["items"] = operations
        return landed


def _order(table: dict) -> int:
    value = table.get("order")
    return value if isinstance(value, int) else 0


def read_graph(root: Path) -> dict:
    """The story graph the store's own scripts describe, in the shape our launcher reads.

    `root` is the story as it sits on the card or in a backup of it: `main.lua`, the branch
    scripts under `script/`, its pictures under `img/` and its sounds under `sounds/`.
    `player` is the picture that player draws behind a part which names none of its own.
    """
    scripts = _read(root)
    entry = _entry(scripts)
    if entry is None:
        raise FlamStoreError(f"{root.name} holds no chapter these scripts open on")
    graph = _Graph(scripts)
    start = graph.build(entry)
    if start is None:
        raise FlamStoreError(f"{root.name} holds no screen the story can begin on")
    title = scripts.title
    return {
        "meta": {
            "title": _text(title.get("title")) or _info_title(root),
            "subtitle": _text(title.get("subtitle")) or "",
        },
        "title": {
            "audio": _text(title.get("audio")),
            "image": _cover(root, title),
        },
        "player": _text(scripts.player),
        "start": {"action": start, "index": 0},
        "stages": graph.stages,
        "actions": graph.actions,
        "inventory": [
            {
                "name": _text(row.get("title")) or key,
                "init": 0,
                "max": 1,
                "image": _text(row.get("img")),
            }
            for key, row in graph.rows.items()
        ],
    }


def _cover(root: Path, title: dict) -> str | None:
    """The picture the card's own list shows this story under.

    The store keeps two opening pictures: the one its title screen shows, and the one its
    story list draws for the story, under `img/`. The list picture is the one a rebuilt pack
    is recognised by, so it outranks the title screen's.
    """
    if (root / "img" / THUMBNAIL).is_file():
        return THUMBNAIL
    return _text(title.get("img"))


def _info_title(root: Path) -> str:
    """The story's own name, from the first line of the `info` the card holds."""
    try:
        lines = (root / "info.plain").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    return lines[0].strip() if lines else ""
