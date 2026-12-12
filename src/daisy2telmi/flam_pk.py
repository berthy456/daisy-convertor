"""Write the pack the Flam launcher loads off its own card: a `.plain.pk`.

The story folder is Telmi's. Here the same story takes the layout the launcher
reads: `script/nodes.lua` holds the graph as one Lua table, `img/*.lif` its
pictures, `sounds/*.mp3` its audio with a `.mp3map` seek table beside each one,
`main.lua` and `script/*.lua` the story runtime the pack runs on, and
`info.plain`, `version` and `uuid.bin` what the launcher lists the story under.
Entries are stored, not deflated: the media is MP3 and LIF already.

The pictures are the ones the story folder holds, drawn again at the sizes the
Flam has: 320x212 for a scene, 104x136 for the story's thumbnail, 89x120 for the
title card, 128x128 for an inventory icon. An inventory the Telmi story carries
comes across with its items, its icons and its per-stage operations.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sys
import unicodedata
import uuid as uuid_module
import zipfile
from pathlib import Path

from PIL import Image, ImageFilter

from . import lif, mp3map
from .images import COVER_IMAGE, TITLE_IMAGE
from .story_reader import NODE_ID

log = logging.getLogger(__name__)

RUNTIME = Path(__file__).resolve().parent / "flam_runtime"

SCENE = (320, 212)
THUMBNAIL = (104, 136)
TITLE_SLOT = (89, 120)
INVENTORY = (128, 128)
THUMB_BLUR = 8
EMPTY_SIDE = 8
THUMB_FIT = "bandes"

# The launcher's fonts cover printable ASCII and Latin-1 only.
FONT_MAX = 0xFF
FONT_MAP = {
    "‘": "'",
    "’": "'",
    "‚": "'",
    "‛": "'",
    "′": "'",
    "‹": "<",
    "›": ">",
    "“": '"',
    "”": '"',
    "„": '"',
    "‟": '"',
    "″": '"',
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "–": "-",
    "—": "-",
    "―": "-",
    "−": "-",
    "•": "-",
    "…": "...",
    "œ": "oe",
    "Œ": "OE",
    "€": "EUR",
    "™": "TM",
}
LABEL_MAX = 40

UNTITLED = "Histoire"
# A Telmi plays every option of an action full-screen, one at a time; the Flam's
# carousel shrinks them to vignettes, so a choice keeps the Telmi's own picture.
SELECTOR = "image"
INFO_ID = "000000"
VERSION = b"1"
TITLE_SOUND = "title.mp3"

SILENT_FRAME = bytes([0xFF, 0xFB, 0x90, 0x00])
SILENT_FRAME_LEN = 417
SILENT_FRAMES = 24

NODES_LUA_HEADER = "-- written by daisy2telmi, do not edit by hand\nreturn "
LUA_KEYWORDS = frozenset(
    "and break do else elseif end false for function goto if in local nil not or "
    "repeat return then true until while global".split()
)
LUA_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

# The launcher keeps these for its own files.
RESERVED = (
    "img/title.lif",
    "img/thumbnail.lif",
    "img/empty.lif",
    "sounds/title.mp3",
    "sounds/silent.mp3",
)

# Windows answers to these as a device, whatever the extension.
WINDOWS_DEVICE = re.compile(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])\Z")


class FlamError(RuntimeError):
    """The story folder cannot be written as a Flam pack."""


def _check_name(name: str, what: str) -> str:
    """Refuse a name the pack could not hold as an entry."""
    if not name or "\0" in name:
        raise FlamError(f"{what} names a picture or a sound without a name")
    if name.startswith("/") or "\\" in name or ":" in name or any(
        part in ("", "..") for part in name.split("/")
    ):
        raise FlamError(f"{what} names {name}, which is not a file the pack can hold")
    return name


def _fold(name: str) -> str:
    """A name compared without case and without Unicode form."""
    return unicodedata.normalize("NFC", name).lower()


def _index(story_dir: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """Every file the story folder holds, keyed by its exact path and by its folded one."""
    exact: dict[str, Path] = {}
    folded: dict[str, Path] = {}
    for path in sorted(story_dir.rglob("*")):
        if not path.is_file() or path.name.startswith("._") or "__MACOSX" in path.parts:
            continue
        name = "/".join(path.relative_to(story_dir).parts)
        exact.setdefault(name, path)
        folded.setdefault(_fold(name), path)
    return exact, folded


def _asset(index: tuple[dict[str, Path], dict[str, Path]], name: str, folder: str = "") -> Path | None:
    """The file the story names: the one spelled like that, else the first of the same name."""
    exact, folded = index
    key = name if not folder else f"{folder}/{name}"
    return exact.get(key) or folded.get(_fold(key))


def _base(name: str) -> str:
    """The name without its extension; leading dots are not an extension."""
    tail = name.rsplit("/", 1)[-1]
    dot = tail.rfind(".")
    return tail[:dot] if dot and tail[:dot].strip(".") else tail


def _slug(base: str) -> str:
    """The name a card can hold anywhere: ASCII letters, digits, `_` and `-`."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_") or "asset"


class _Names:
    """The pack's entry names, each handed out once, whatever system the card runs on."""

    def __init__(self) -> None:
        self.used = {name.lower() for name in RESERVED}
        self.next: dict[tuple[str, str, str], int] = {}

    def take(self, folder: str, base: str, suffix: str) -> str:
        stem = _slug(base)

        def taken(candidate: str) -> bool:
            entry = f"{folder}{candidate}{suffix}".lower()
            return bool(WINDOWS_DEVICE.match(candidate)) or entry in self.used

        candidate = stem
        if taken(candidate):
            key = (folder, stem.lower(), suffix)
            number = self.next.get(key, 2)
            while True:
                candidate = f"{stem}_{number}"
                number += 1
                if not taken(candidate):
                    break
            self.next[key] = number
        self.used.add(f"{folder}{candidate}{suffix}".lower())
        return candidate + suffix


def _str(value: object) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if value is None:
        return "None"
    return str(value)


def _int(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FlamError(f"{what} is not a whole number")
    return value


def _flat(text: str) -> str:
    return " ".join(text.split())


def _in_font(char: str) -> bool:
    return 0x20 <= ord(char) <= 0x7E or 0xA0 <= ord(char) <= FONT_MAX


def _font_safe(text: str, replaced: dict[str, str]) -> str:
    out = []
    for char in unicodedata.normalize("NFC", text):
        if _in_font(char) or char.isspace():
            out.append(char)
            continue
        base = FONT_MAP.get(char)
        if base is None:
            base = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
            if not base or not all(_in_font(c) for c in base):
                base = "?" if unicodedata.category(char)[0] in "LN" else ""
        out.append(base)
        replaced[char] = base
    return "".join(out)


def _text(value: str, replaced: dict[str, str]) -> str:
    return _flat(_font_safe(value, replaced))


def _choice_label(note: object, name: str, replaced: dict[str, str]) -> str:
    """The words the launcher shows for this stage: its title, its text, its notes.

    A name the graph gives one of its own nodes is no title. A story drawn in the Telmi
    studio leaves every stage titled with the id it was drawn with, and a card reading
    `s420` is a chapter menu nobody can read; the launcher's own fallback names the part
    instead.
    """
    if not isinstance(note, dict):
        return ""
    for key in ("title", "text", "notes"):
        value = note.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        label = _flat(value)
        if label == _flat(name) or NODE_ID.match(label):
            continue
        label = _text(label, replaced)
        if not label:
            continue
        if len(label) > LABEL_MAX:
            return label[: LABEL_MAX - 3].rstrip() + "..."
        return label
    return ""


def _describe(replaced: dict[str, str]) -> str:
    items = [
        f"U+{ord(char):04X} -> {'(dropped)' if not rep else repr(rep)}"
        for char, rep in sorted(replaced.items())
    ]
    return ", ".join(items[:12]) + (" ..." if len(items) > 12 else "")


def _lua_str(text: str) -> str:
    out = ['"']
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append(f"\\{ord(char):03d}")
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def _lua(value: object, indent: int = 0) -> str:
    """The story table as the launcher's Lua reads it."""
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return _lua_str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise FlamError(f"{value} cannot be written into the story table")
        return repr(value)
    if isinstance(value, int):
        return str(value)
    pad = "  " * indent
    inner = "  " * (indent + 1)
    if isinstance(value, list):
        if not value:
            return "{}"
        body = ",\n".join(inner + _lua(item, indent + 1) for item in value)
        return "{\n" + body + "\n" + pad + "}"
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = []
        for key, item in value.items():
            name = key if isinstance(key, str) and LUA_NAME.match(key) and key not in LUA_KEYWORDS else "[" + _lua(key, 0) + "]"
            rows.append(f"{inner}{name} = {_lua(item, indent + 1)}")
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    raise FlamError(f"cannot write {value!r} into the story table")


def _transition(value: object, what: str) -> dict | None:
    if not isinstance(value, dict):
        return None
    action = value.get("action")
    if not isinstance(action, str):
        raise FlamError(f"{what} has no action to move to")
    if "indexItem" in value:
        return {"action": action, "indexItem": _int(value["indexItem"], f"{what}.indexItem")}
    return {"action": action, "index": _int(value.get("index", 0), f"{what}.index")}


def _number(value: object, what: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FlamError(f"{what} is not a number")
    return value


def _condition(value: object, what: str) -> dict:
    if not isinstance(value, dict):
        raise FlamError(f"{what} has a condition that is not one")
    out = {
        "cmp": _int(value.get("comparator", 2), f"{what}.comparator"),
        "item": _int(value.get("item", 0), f"{what}.item"),
    }
    if "compareItem" in value:
        out["itemB"] = _int(value["compareItem"], f"{what}.compareItem")
    else:
        out["num"] = _number(value.get("number", 0), f"{what}.number")
    return out


def _item(value: object, what: str) -> dict:
    """One `nodes.json` inventory operation, as the story engine reads it."""
    if not isinstance(value, dict):
        raise FlamError(f"{what} is not an inventory operation")
    out: dict = {
        "type": _int(value.get("type", 0), f"{what}.type"),
        "item": _int(value.get("item", 0), f"{what}.item"),
    }
    if value.get("playingTime"):
        out["playingTime"] = True
    elif "assignItem" in value:
        out["assignItem"] = _int(value["assignItem"], f"{what}.assignItem")
    else:
        out["number"] = _number(value.get("number", 0), f"{what}.number")
    return out


def _transparent(size: tuple[int, int]) -> Image.Image:
    return Image.new("RGBA", size, (0, 0, 0, 0))


def _fit_on_canvas(image: Image.Image, width: int, height: int, grow: bool = True) -> Image.Image:
    """The whole picture, undistorted, centred on a transparent `width` x `height` canvas.

    `grow` lets a picture smaller than the canvas fill it; without it the picture keeps
    the size it was drawn at, which is what a screen shows a small illustration with.
    """
    source_w, source_h = image.size
    scale = min(width / source_w, height / source_h)
    if not grow:
        scale = min(scale, 1.0)
    new_w = max(1, round(source_w * scale))
    new_h = max(1, round(source_h * scale))
    if (new_w, new_h) != (source_w, source_h):
        image = image.resize((new_w, new_h), Image.LANCZOS)
    canvas = _transparent((width, height))
    canvas.paste(image, ((width - new_w) // 2, (height - new_h) // 2))
    return canvas


def _thumb_cover(image: Image.Image) -> Image.Image:
    """The centre window of the picture at the thumbnail's ratio, drawn at 104x136."""
    source_w, source_h = image.size
    if source_w * THUMBNAIL[1] > source_h * THUMBNAIL[0]:
        window = (max(1, round(source_h * THUMBNAIL[0] / THUMBNAIL[1])), source_h)
    else:
        window = (source_w, max(1, round(source_w * THUMBNAIL[1] / THUMBNAIL[0])))
    left, top = (source_w - window[0]) // 2, (source_h - window[1]) // 2
    return image.crop((left, top, left + window[0], top + window[1])).resize(THUMBNAIL, Image.LANCZOS)


def _thumb(image: Image.Image, fit: str) -> Image.Image:
    """The story's 104x136 card, drawn the way `fit` says."""
    if fit == "rogner":
        return _thumb_cover(image)
    if fit == "flou":
        band = Image.alpha_composite(Image.new("RGBA", THUMBNAIL, (128, 128, 128, 255)), _thumb_cover(image))
        band = band.filter(ImageFilter.GaussianBlur(THUMB_BLUR))
        return Image.alpha_composite(band, _fit_on_canvas(image, *THUMBNAIL))
    return _fit_on_canvas(image, *THUMBNAIL)


def _title_card(image: Image.Image) -> Image.Image:
    """The launcher's title picture, inside 89x120, on a square canvas when it is tall.

    A `.lif` taller than it is wide is read a column at a time, which turns the
    picture: the launcher's own build widens a tall one onto a square canvas,
    flush left, where its title card draws it.
    """
    image = image.copy()
    image.thumbnail(TITLE_SLOT, Image.LANCZOS)
    width, height = image.size
    if height > width and height > lif.TALL_FROM:
        canvas = _transparent((height, height))
        canvas.paste(image, (0, 0))
        return canvas
    return image


def _inv_card(image: Image.Image) -> Image.Image:
    """An inventory icon: inside 128x128, never enlarged, centred when it is tall."""
    image = image.copy()
    image.thumbnail(INVENTORY, Image.LANCZOS)
    width, height = image.size
    if height > width and height > lif.TALL_FROM:
        canvas = _transparent((height, height))
        canvas.paste(image, ((height - width) // 2, 0))
        return canvas
    return image


def _chapters(stages: dict) -> list[bool]:
    """Which stages the launcher counts as a chapter: every one it reads aloud.

    The runtime adds one chapter for each stage it enters with audio, whatever
    led the player there, so the gauge's total has to name the same stages.
    """
    return [bool(stage.get("audio")) and stage.get("role") != "title" for stage in stages.values()]


def _opening(actions: dict, start: dict) -> dict:
    """The action the launcher begins on, holding only the stage Telmi starts on.

    The launcher shows an action holding several stages as a wheel it waits on,
    where Telmi's own player enters the option the start names. A story that
    begins on its chapter menu would otherwise open on a wheel of every chapter
    and read its first announcement twice.
    """
    index = _int(start.get("index", 0), "startAction.index")
    entries = actions.get(start["action"]) or []
    if len(entries) < 2 or not 0 <= index < len(entries):
        return {"action": start["action"], "index": index}
    name = start["action"]
    while name in actions:
        name = f"{name}_"
    actions[name] = [entries[index]]
    return {"action": name, "index": 0}


def _total_chapters(stages: dict, actions: dict, start: str) -> int:
    """The most chapters one run of the story can reach, conditions ignored.

    Each stage links to the action of its OK press, and of its home press when
    the stage answers to home; each action links back to its stages. An action
    is a node that is not a chapter, so a run counts the chapters along it.
    """
    order = list(stages)
    stage_at = {name: at for at, name in enumerate(order)}
    action_at = {name: len(order) + at for at, name in enumerate(actions)}
    weight = _chapters(stages)

    successors: list[list[int]] = []
    for stage in stages.values():
        moves = [stage["ok"]] if stage.get("ok") else []
        if stage["ctrl"]["home"] and stage.get("home"):
            moves.append(stage["home"])
        successors.append([action_at[move["action"]] for move in moves if move["action"] in action_at])
    for entries in actions.values():
        successors.append([stage_at[entry["stage"]] for entry in entries if entry["stage"] in stage_at])

    roots = [stage_at[entry["stage"]] for entry in actions.get(start, []) if entry["stage"] in stage_at]
    unvisited = -1
    seen = [unvisited] * len(successors)
    low = [0] * len(successors)
    part = [unvisited] * len(successors)
    open_part = [False] * len(successors)
    stack: list[int] = []
    best: list[int] = []
    counter = 0

    for root in roots:
        if seen[root] != unvisited:
            continue
        seen[root] = low[root] = counter
        counter += 1
        stack.append(root)
        open_part[root] = True
        walking = [[root, 0]]
        while walking:
            node, link = walking[-1]
            if link < len(successors[node]):
                walking[-1][1] = link + 1
                step = successors[node][link]
                if seen[step] == unvisited:
                    seen[step] = low[step] = counter
                    counter += 1
                    stack.append(step)
                    open_part[step] = True
                    walking.append([step, 0])
                elif open_part[step]:
                    low[node] = min(low[node], seen[step])
                continue
            walking.pop()
            if walking:
                low[walking[-1][0]] = min(low[walking[-1][0]], low[node])
            if low[node] != seen[node]:
                continue
            # A part is closed once every part it reaches has been closed, so the
            # longest run past it is already known.
            number = len(best)
            members = []
            while True:
                member = stack.pop()
                open_part[member] = False
                part[member] = number
                members.append(member)
                if member == node:
                    break
            own = sum(1 for member in members if member < len(order) and weight[member])
            ahead = max(
                (best[part[step]] for member in members for step in successors[member] if part[step] != number),
                default=0,
            )
            best.append(own + ahead)
    return max((best[part[root]] for root in roots), default=0)


def _silent() -> tuple[bytes, bytes]:
    """`sounds/silent.mp3`: one silent frame repeated, and its seek table.

    The launcher plays this for a stage, or a menu entry, that has no sound.
    """
    frame = SILENT_FRAME + bytes(SILENT_FRAME_LEN - len(SILENT_FRAME))
    sound = frame * SILENT_FRAMES
    mapping, _ = mp3map.build(sound)
    return mapping, sound


def _runtime() -> dict[str, bytes]:
    """The story runtime the pack runs on, under the names the pack keeps it under."""
    files = {
        "main.lua": (RUNTIME / "engine" / "main.lua").read_bytes(),
        "script/story.lua": (RUNTIME / "engine" / "story.lua").read_bytes(),
    }
    for folder in ("script", "img/script"):
        for path in sorted((RUNTIME / "runtime" / folder).iterdir()):
            files[f"{folder}/{path.name}"] = path.read_bytes()
    return files


def _open(source: Path) -> Image.Image:
    try:
        image = Image.open(source)
        if image.mode == "I;16":
            # Pillow saturates a 16-bit grey image at 255; the launcher keeps its
            # high byte, which is what a 16-bit picture is worth at 8 bits.
            raw = image.tobytes()
            high = raw[1::2] if sys.byteorder == "little" else raw[0::2]
            image = Image.frombytes("L", image.size, high)
        return image.convert("RGBA")
    except (OSError, ValueError) as exc:
        raise FlamError(f"{source.name} cannot be read: {exc}") from exc


def _sound(source: Path) -> tuple[bytes, bytes]:
    """The sound as it is, and the seek table the launcher reads it with."""
    data = source.read_bytes()
    try:
        mapping, _ = mp3map.build(data)
    except mp3map.Mp3MapError as exc:
        raise FlamError(f"{source.name}: {exc}") from exc
    return mapping, data


def _cover(index: tuple[dict[str, Path], dict[str, Path]], metadata: dict) -> Path | None:
    """The picture the launcher lists the story under: the one metadata names, else the story's own."""
    named = metadata.get("image")
    names = ([named] if isinstance(named, str) and named else []) + [TITLE_IMAGE, COVER_IMAGE]
    for name in names:
        _check_name(name, "metadata.json image")
        found = _asset(index, name)
        if found is not None and found.stat().st_size:
            return found
    return None


def _canonical(files: dict[str, bytes]) -> list[tuple[str, bytes]]:
    """The entry order the launcher's own packs use."""
    entries = []
    for head in ("info.plain", "version", "main.lua", "script/nodes.lua"):
        if head in files:
            entries.append((head, files.pop(head)))
    tail = files.pop("uuid.bin", None)
    entries += sorted(files.items())
    if tail is not None:
        entries.append(("uuid.bin", tail))
    return entries


PACK_SUFFIX = ".plain.pk"


def pack_name(title: str, digest: bytes) -> str:
    """`<Title>.flam.<8 hex>.plain.pk`, the launcher's pack name with the format it
    holds written in it. The launcher only reads a name ending `.plain.pk`, so the
    tag goes before that tail.

    A title that already carries the tail - a name someone typed out - has it taken
    off first, so the story's own tail is put on once and the digest stays the
    story's.
    """
    base = title.strip()
    base = base[: -len(PACK_SUFFIX)].strip() if base.lower().endswith(PACK_SUFFIX) else base
    clean = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_")
    return f"{clean or 'story'}.flam.{digest[:4].hex().upper()}{PACK_SUFFIX}"


def write_pack(story_dir: Path, pk_path: Path | None = None, thumb_fit: str = THUMB_FIT) -> Path:
    """Write the `.plain.pk` of the Telmi story folder at `story_dir`.

    `thumb_fit` draws the story's card: "bandes" keeps the whole cover inside the
    card, "rogner" fills it, "flou" blurs the cover behind it.
    """
    story_dir = Path(story_dir)
    try:
        metadata = json.loads((story_dir / "metadata.json").read_bytes().decode("utf-8-sig"))
        nodes_raw = (story_dir / "nodes.json").read_bytes()
        nodes = json.loads(nodes_raw.decode("utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise FlamError(f"{story_dir} is not a converted story: {exc}") from exc
    if not isinstance(metadata, dict) or not isinstance(nodes, dict):
        raise FlamError(f"{story_dir} is not a converted story: metadata.json and nodes.json must be objects")
    notes: dict = {}
    if (story_dir / "notes.json").is_file():
        try:
            loaded = json.loads((story_dir / "notes.json").read_bytes().decode("utf-8-sig"))
        except ValueError as exc:
            log.warning("notes.json ignored: %s", exc)
        else:
            if isinstance(loaded, dict):
                notes = loaded
            else:
                log.warning("notes.json ignored: an object was expected")

    replaced: dict[str, str] = {}
    title = _text(_str(metadata["title"]), replaced) if metadata.get("title") else UNTITLED
    category = metadata.get("category")
    subtitle = _text(_str(category), replaced) if isinstance(category, (str, int, float, bool)) else ""

    raw_uuid = metadata.get("uuid")
    card_uuid = metadata.get("card_uuid")
    if isinstance(card_uuid, str) and card_uuid.strip():
        # The story was read off a card, which names its folder by these bytes. Hashing them
        # a second time would install the story beside the one it came from.
        try:
            card = uuid_module.UUID(card_uuid.strip())
        except ValueError as exc:
            raise FlamError(f"metadata.json card_uuid is not a story id: {card_uuid!r}") from exc
        digest = card.bytes
        log.info("the pack keeps the id the card named it by: %s", card)
    elif isinstance(raw_uuid, str) and raw_uuid.strip():
        digest = hashlib.md5(raw_uuid.encode("utf-8")).digest()
    else:
        log.warning("metadata.json says no uuid: the pack's id comes from its story graph instead")
        digest = hashlib.md5(b"telmi2flam:nodes.json:" + nodes_raw).digest()

    start = nodes.get("startAction")
    if not isinstance(start, dict) or not isinstance(start.get("action"), str):
        raise FlamError(f"{story_dir} has no startAction the launcher can begin on")

    index = _index(story_dir)
    names = _Names()
    stages: dict[str, dict] = {}
    actions: dict[str, list] = {}
    pictures: dict[str, Path] = {}
    icons: dict[str, Path] = {}
    sounds: dict[str, Path] = {}
    used_by: dict[str, str] = {}
    for name, node in (nodes.get("stages") or {}).items():
        if not isinstance(node, dict):
            raise FlamError(f"stage {name} is not a stage")
        stage: dict = {}
        for field, folder, pack_folder, table, suffix in (
            ("image", "images", "img/", pictures, ".lif"),
            ("audio", "audios", "sounds/", sounds, ".mp3"),
        ):
            given = node.get(field)
            if given is None or given == "":
                continue
            if not isinstance(given, str):
                raise FlamError(f"stage {name} names its {field} as {given!r}")
            _check_name(given, f"stage {name} {field}")
            key = f"{field}\0{given}"
            if key not in used_by:
                source = _asset(index, given, folder)
                if source is None:
                    raise FlamError(f"stage {name} asks for {given}, which {story_dir} does not have")
                used_by[key] = names.take(pack_folder, _base(given), suffix)
                table[used_by[key]] = source
            stage[field] = used_by[key]
        stage["ok"] = _transition(node.get("ok"), f"stage {name} ok")
        stage["home"] = _transition(node.get("home"), f"stage {name} home")
        control = node.get("control") or {}
        stage["ctrl"] = {
            "ok": bool(control["ok"]) if "ok" in control else True,
            "home": bool(control.get("home")),
            "autoplay": bool(control.get("autoplay")),
        }
        operations = node.get("items")
        if operations is not None:
            if not isinstance(operations, list):
                raise FlamError(f"stage {name} lists its inventory operations as {operations!r}")
            if operations:
                stage["items"] = [
                    _item(value, f"stage {name} items[{position}]") for position, value in enumerate(operations)
                ]
        if node.get("inventoryReset"):
            stage["reset"] = True
        label = _choice_label(notes.get(name), name, replaced)
        if label:
            stage["text"] = label
        if node.get("role") in ("chapter", "title"):
            stage["role"] = node["role"]
        stages[name] = {key: value for key, value in stage.items() if value is not None}

    for name, entries in (nodes.get("actions") or {}).items():
        if not isinstance(entries, list):
            raise FlamError(f"action {name} is not a list of stages")
        table = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("stage"), str):
                raise FlamError(f"action {name} has an entry with no stage to reach")
            item = {"stage": entry["stage"]}
            conditions = entry.get("conditions")
            if isinstance(conditions, list) and conditions:
                item["cond"] = [_condition(value, f"action {name}") for value in conditions]
            table.append(item)
        actions[name] = table

    raw_inventory = nodes.get("inventory")
    inventory: list[dict] = []
    if raw_inventory is not None:
        if not isinstance(raw_inventory, list):
            raise FlamError("nodes.json inventory is not a list of objects")
        for position, entry in enumerate(raw_inventory):
            what = f"inventory[{position}]"
            if not isinstance(entry, dict):
                raise FlamError(f"{what} is not an inventory object")
            name = entry.get("name")
            item = {
                "name": _text(_str(name), replaced) if isinstance(name, (str, int, float, bool)) else "",
                "init": _number(entry.get("initialNumber", 0), f"{what}.initialNumber"),
                "max": _number(entry.get("maxNumber", 0), f"{what}.maxNumber"),
                "display": _int(entry.get("display", 0), f"{what}.display"),
            }
            given = entry.get("image")
            if given:
                if not isinstance(given, str):
                    raise FlamError(f"{what}.image names a picture as {given!r}")
                _check_name(given, f"{what}.image")
                key = f"inventory\0{given}"
                if key not in used_by:
                    source = _asset(index, given, "images")
                    if source is None:
                        raise FlamError(f"{what}.image asks for {given}, which {story_dir} does not have")
                    used_by[key] = names.take("img/", f"{_base(given)}_inv", ".lif")
                    icons[used_by[key]] = source
                item["image"] = used_by[key]
            else:
                item["image"] = None
            inventory.append(item)

    if replaced:
        log.warning(
            "%d character(s) the launcher's fonts do not carry were replaced in the title, "
            "the subtitle or a chapter label: %s",
            len(replaced),
            _describe(replaced),
        )

    files = _runtime()
    files["img/empty.lif"] = lif.encode(_transparent((EMPTY_SIDE, EMPTY_SIDE)))
    mapping, sound = _silent()
    files["sounds/silent.mp3map"] = mapping
    files["sounds/silent.mp3"] = sound

    title_card: dict = {}
    cover = _cover(index, metadata)
    if cover is not None:
        try:
            card = _open(cover)
        except FlamError as exc:
            log.warning("%s, so the pack has no cover picture", exc)
        else:
            title_card["image"] = "title.lif"
            files["img/title.lif"] = lif.encode(_title_card(card))
            files["img/thumbnail.lif"] = lif.encode(_thumb(card, thumb_fit))
    title_sound = _asset(index, TITLE_SOUND)
    if title_sound is not None:
        title_card["audio"] = TITLE_SOUND

    for pack, source in pictures.items():
        files[f"img/{pack}"] = lif.encode(_fit_on_canvas(_open(source), *SCENE, grow=False))
    for pack, source in icons.items():
        files[f"img/{pack}"] = lif.encode(_inv_card(_open(source)))
    for pack, source in sounds.items():
        mapping, data = _sound(source)
        files[f"sounds/{pack}map"] = mapping
        files[f"sounds/{pack}"] = data
    if title_sound is not None:
        mapping, data = _sound(title_sound)
        files["sounds/title.mp3map"] = mapping
        files["sounds/title.mp3"] = data

    opening = _opening(actions, start)
    graph = {
        "meta": {"title": title, "subtitle": subtitle},
        "totalChapters": max(_total_chapters(stages, actions, opening["action"]), 1),
        "start": opening,
        "title": title_card or None,
        "inventory": inventory or None,
        "stages": stages,
        "actions": actions,
        "selector": SELECTOR,
    }
    files["script/nodes.lua"] = (NODES_LUA_HEADER + _lua(graph) + "\n").encode("utf-8")
    files["info.plain"] = f"{title}\n{subtitle or title}\n{INFO_ID}\n{title}".encode("utf-8")
    files["version"] = VERSION
    files["uuid.bin"] = digest

    pk_path = Path(pk_path) if pk_path else story_dir.parent / pack_name(title, digest)
    pk_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(pk_path, "w", zipfile.ZIP_STORED) as archive:
        for name, data in _canonical(files):
            archive.writestr(name, data)
    log.info("wrote %s (%d entries)", pk_path.name, len(files))
    return pk_path
