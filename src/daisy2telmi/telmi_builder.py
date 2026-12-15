"""Write the Telmi story folder: metadata.json, nodes.json, notes.json, title assets, audios/, images/, text/."""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from PIL import Image

from . import audio, images, lif, tts
from .extractor import AudioSegment, Book, Chapter, Item, ItemOp, language_sample
from .i18n import Language, language, story_language
from .textfiles import book_text, synced_text

log = logging.getLogger(__name__)

CARD_SNIPPET_SECONDS = 3.5
# A book cut to the sentence level has hundreds of parts; Telmi-Sync shows this
# list, so it stops short rather than filling the story's description.
LISTED_PARTS = 30

_UUID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://wiki.telmi.fr/developments/daisy2telmi")

# Telmi-Sync's readStoryMetadata() deletes any story folder missing one of these.
REQUIRED_ENTRIES = (
    "audios",
    "images",
    "metadata.json",
    "nodes.json",
    "title.mp3",
    "title.png",
)

class StoryError(RuntimeError):
    """Raised when a story cannot be produced."""


@dataclass(frozen=True)
class StoryReport:
    out_dir: Path
    stages: tuple[str, ...]
    title_source: str
    cards: int = 0
    captions: int = 0
    parts: int = 0
    audio_mode: str = "encoded"


# The two machines whose screen is big enough to read a sentence on. A Lunii's is
# not, and a Merlin card has none at all.
CAPTION_PLAYERS = ("telmi", "flam", "flam-pk")

# The machine whose launcher keeps a chapter book: it counts every stage it reads
# aloud, so the cards announcing the parts have to be marked as titles.
FLAM_PLAYERS = ("flam", "flam-pk")


# What a card can say about the part it introduces. The title patterns need a
# pack whose parts carry synced text; where they do not, they fall back to
# `chapter`, which every pack can say. `snippet` says nothing: the card plays the
# part's own opening instead.
ANNOUNCE_MODES = (
    "prompt",
    "chapter",
    "chapter_of",
    "number",
    "number_of",
    "title",
    "number_title",
    "title_number",
    "snippet",
    "off",
)

# Where the story stops for the player: after every part of the named kind, or
# nowhere at all. A pause below chapter level needs a book cut that finely.
PAUSE_LEVELS = ("sentence", "paragraph", "chapter", "never")


@dataclass(frozen=True)
class Announce:
    """What each chapter card says, and whether the story advances by itself.

    `prompt` is the default because the player stops at the end of a chapter:
    the card has to say which chapter is next and that OK starts it.
    """

    mode: str = "prompt"
    # How long a card that plays the part's own opening plays it for.
    seconds: float = CARD_SNIPPET_SECONDS
    # `auto_language` says whether `language` was chosen for this book or is only what
    # to fall back on when the book itself says nothing.
    language: str = "en"
    auto_language: bool = True
    autoplay: bool = False
    # Where an autoplaying story stops: one of PAUSE_LEVELS. With autoplay off the
    # story stops at its chapters whatever was asked for.
    pause_after: str = "chapter"
    # Whether the drawn card counts the parts as well as numbering them.
    show_total: bool = True
    # Whether the drawn card writes the word for the part beside its number.
    show_word: bool = True
    # Whether the drawn card letters the part's own name beside its number.
    show_title: bool = False
    # Whether the drawn card carries its on-screen lettering at all: switched off,
    # the card is the plain cover, its number and title included.
    show_osd: bool = True
    # Where the two lettered lines sit on the card: two of images.CARD_PLACES.
    number_at: str = images.CARD_NUMBER_PLACE
    title_at: str = images.CARD_TITLE_PLACE
    # Whether the part's name is lettered at twice the size of the card's opening words.
    title_big: bool = False
    # How far apart the cover's lights and shadows are drawn: a teller's screen shows
    # far fewer greys than the one a cover was picked out on.
    contrast: float = 1.0
    # How high or low the whole cover is drawn: a dark cover disappears on a small
    # screen, a washed-out one loses its shadows.
    luminosity: float = 1.0
    engine: str = tts.AUTO
    voice: str | None = None
    command: str | None = None
    python: str | None = None
    clip: str | None = None
    device: str = tts.AUTO
    speed: str = "normal"
    expression: str = "natural"
    # The book's own text, when it has to be spoken rather than read off the pack,
    # can be given an engine and a voice of its own: the short phrase a card says and a
    # page of prose are not read the same way. Each one falls back to the card's setting.
    read_engine: str | None = None
    read_voice: str | None = None
    read_clip: str | None = None
    read_device: str | None = None
    read_speed: str | None = None
    read_expression: str | None = None

    def reading(self) -> tuple[str, str | None, str | None, str, str, str]:
        """The engine, voice, clip, device, speed and expressiveness the book's text gets.

        A voice belongs to an engine, so the cards' voice is only taken over when the book
        is read with the cards' engine as well: a Piper model name is not a Coqui model.
        """
        engine = self.read_engine or self.engine
        same = engine == self.engine
        return (
            engine,
            self.read_voice or (self.voice if same else None),
            self.read_clip or self.clip,
            self.read_device or self.device,
            self.read_speed or self.speed,
            self.read_expression or self.expression,
        )

    def phrase(self, number: int, total: int | None = None, title: str = "") -> str | None:
        """What the card says for one part.

        The DAISY outline names its parts, so a card can read that name instead of
        a bare number. A pack whose parts carry no text has nothing to read, so
        every title pattern falls back to the chapter and its number out of the total.
        """
        if self.mode == "off":
            return None
        lang = language(self.language)
        chapter = lang.chapter.format(n=number)
        title = part_title(title, self.language)
        if self.mode == "prompt":
            return f"{chapter} {lang.next_prompt}"
        if self.mode == "number":
            return str(number)
        if self.mode == "number_of":
            return lang.number_of.format(n=number, total=total) if total else chapter
        if self.mode == "chapter":
            return chapter
        if self.mode == "chapter_of":
            return lang.chapter_of.format(n=number, total=total) if total else chapter
        if not title:
            return lang.chapter_of.format(n=number, total=total) if total else chapter
        if self.mode == "title":
            return title
        if self.mode == "number_title":
            return lang.number_title.format(n=number, title=title)
        if self.mode == "title_number":
            return lang.title_number.format(n=number, title=title)
        return chapter


def part_title(title: str, code: str) -> str:
    """The part's own name, or nothing when its label only numbers it.

    A DAISY outline labels its parts "Chapter 1", "Chapitre II", "第 1 章": the chapter
    word and a number, which is what a card says by itself. A label with a word beside
    them - "Chapitre 1 : Le lapin" - names the part, and is worth reading out.
    """
    folded = _folded(title)
    numbered = False
    for word in _chapter_words(language(code)):
        if re.search(rf"\b{re.escape(word)}\b", folded):
            numbered = True
            folded = folded.replace(word, " ")
    tokens = [token for token in re.split(r"[^\w]+", folded) if token]
    if not tokens:
        return ""
    numbering = r"\d\w*|[ivxlcdm]{1,7}" if numbered else r"\d+"
    return title if any(not re.fullmatch(numbering, token) for token in tokens) else ""


def _chapter_words(lang: Language) -> tuple[str, ...]:
    """What this language calls a chapter, as the outline writes it."""
    words = set(_folded(lang.card).split()) | set(_folded(lang.chapter.replace("{n}", "")).split())
    return tuple(sorted(words | {"part"} - {""}, key=len, reverse=True))


def _folded(text: str) -> str:
    """Lowercase and without accents: a label's spelling is not what matters here."""
    flat = unicodedata.normalize("NFKD", text.casefold())
    words = ["".join(c for c in word if not unicodedata.combining(c)) for word in flat.split()]
    return re.sub(r"(?<=\w)(?=\d)", " ", " ".join(words))


def card_language(announce: Announce | None, book: Book) -> tuple[str, str]:
    """Which of the ten languages this book's cards are written and spoken in, and where it came from.

    A pack names its own language in its metadata; a pack that does not is read off
    the words it carries beside its audio. Only a pack that is audio alone has
    nothing to read, and there the language the app was already using stands.
    """
    fallback = announce.language if announce is not None else "en"
    if announce is not None and not announce.auto_language:
        return fallback, "the language you chose"
    return story_language(book.language, language_sample(book), fallback)


_UUID_TEXT = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def story_uuid(book: Book) -> str:
    """Stable per book, so re-converting the same pack yields the same story id.

    A pack that already names its story with a uuid keeps it: a story read back in
    then lands in the folder the player already knows, instead of beside it.
    """
    named = book.identifier.strip() if isinstance(book.identifier, str) else ""
    if _UUID_TEXT.fullmatch(named):
        return named.lower()
    seed = book.identifier or f"{book.title}|{book.author or ''}|{len(book.chapters)}"
    return str(uuid.uuid5(_UUID_NAMESPACE, seed))


def normalize_file_name(value: str) -> str:
    """Telmi-Sync's stringNormalizeFileName: strip accents, collapse odd characters to spaces."""
    decomposed = unicodedata.normalize("NFD", value)
    stripped = "".join(c for c in decomposed if not 0x300 <= ord(c) <= 0x36F)
    return re.sub(r"[^a-zA-Z0-9\-.]+", " ", stripped)


def slugify(value: str) -> str:
    """Telmi-Sync's stringSlugify."""
    decomposed = unicodedata.normalize("NFD", value)
    stripped = "".join(c for c in decomposed if not 0x300 <= ord(c) <= 0x36F)
    return re.sub(r"[^a-z0-9]+", "-", stripped.lower())


def story_dir_name(title: str, story_id: str, age: int = 0, category: str = "", fallback: str = "") -> str:
    """Telmi-Sync's `generateDirNameStory`: `<category>_<age>_<title>_<uuid>`.

    A title outside the Latin alphabet - `ごんぎつね`, an Arabic one - normalizes to
    nothing, and the name the player shows would be a blank with a uuid after it. The
    folder the pack lives in is the next thing the user can read.
    """
    title_name = normalize_file_name(title).strip(" -.")
    fallback_name = normalize_file_name(fallback).strip(" -.")
    name = title_name or fallback_name or "story"
    return (
        f"{normalize_file_name(category)[:32]}_"
        f"{('0' if age < 10 else '') + str(age)}_"
        f"{name[:32]}_"
        f"{slugify(story_id)[:36]}"
    )


def build_metadata(book: Book) -> dict:
    """`metadata.json`, using the keys Telmi-Sync reads."""
    metadata = {
        "title": book.title,
        "uuid": story_uuid(book),
        "image": images.COVER_IMAGE,
        "category": "",
        "version": 0,
        "age": 0,
    }
    if isinstance(book.card_uuid, str) and book.card_uuid.strip():
        metadata["card_uuid"] = book.card_uuid.strip().lower()
    shown = book.chapters[:LISTED_PARTS]
    details = [f"{chapter.title} ({index + 1}/{len(book.chapters)})" for index, chapter in enumerate(shown)]
    if len(book.chapters) > len(shown):
        details.append(f"... {len(book.chapters) - len(shown)} more")
    credits = [
        f"{label}: {value}"
        for label, value in (
            ("Author", book.author),
            ("Narrator", book.narrator),
            ("Publisher", book.publisher),
            ("Language", book.language),
        )
        if value
    ]
    description = "\n".join(f"- {line}" for line in details)
    if credits:
        description = " - ".join(credits) + "\n" + description
    metadata["description"] = description
    return metadata


def pause_points(chapters: Sequence[Chapter], cut: str, pause: str) -> list[bool]:
    """Which part's card waits for OK before its audio plays.

    A book cut to chapters stops at every part whatever was asked for. Below that, a
    pause the cut cannot find — a paragraph pause in a book cut to sentences — falls
    back to the chapter ends, which the cut keeps as each part's `group`.
    """
    if pause == "never":
        return [False] * len(chapters)
    if cut == "chapter" or pause == "sentence" or pause == cut:
        return [True] * len(chapters)
    return [k == 0 or chapter.group != chapters[k - 1].group for k, chapter in enumerate(chapters)]


def _operation(op: ItemOp) -> dict:
    out: dict = {"type": op.type, "item": op.item}
    if op.playing_time:
        out["playingTime"] = True
    elif op.assign_item is not None:
        out["assignItem"] = op.assign_item
    else:
        out["number"] = 0 if op.number is None else op.number
    return out


def _inventory_entry(item: Item, index: int) -> dict:
    entry: dict = {
        "name": item.name,
        "initialNumber": item.initial_number,
        "maxNumber": item.max_number,
        "display": item.display,
    }
    if item.image is not None:
        entry["image"] = f"i{index}.png"
    return entry


def _icon_png(path: Path) -> bytes:
    """The icon as a PNG, whatever the story that carried it wrote it as."""
    if path.suffix.lower() == ".png":
        return path.read_bytes()
    picture = lif.on_black(lif.decode(path.read_bytes())) if path.suffix.lower() == ".lif" else Image.open(path)
    with picture:
        buffer = io.BytesIO()
        picture.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()


def _write_inventory_images(inventory: Sequence[Item], target: Path) -> None:
    """Each icon beside the story that keeps it, named as its `nodes.json` says."""
    if not inventory:
        return
    (target / "images").mkdir(parents=True, exist_ok=True)
    for index, item in enumerate(inventory):
        if item.image is not None:
            (target / "images" / f"i{index}.png").write_bytes(_icon_png(item.image))


def _direct(stage: str, actions: dict[str, list[dict]]) -> dict:
    """An action holding one stage, which the player is taken to rather than shown.

    A one-option action is entered directly by every published player; the chapter
    menu is not, because it holds the whole story and is scrolled.
    """
    actions[stage] = [{"stage": stage}]
    return {"action": stage, "index": 0}


def _next_move(
    k: int,
    targets: Sequence[int] | None,
    gates: Sequence[tuple[dict, ...]],
    count: int,
    actions: dict[str, list[dict]],
    entries: Sequence[str],
) -> dict | None:
    """Where chapter k's OK press leads, as the move the player takes.

    A move to one chapter names that chapter alone, so the player is carried to it.
    Only a move with several targets becomes an action of its own: the player lands
    on the first and scrolls the wheel to reach the others.

    `gates` is each target's test, in the order of `targets`. An entry that waits for an
    item is the story's own test: its player takes the first entry whose test passes and
    never shows the wheel, which is how a store story's `Condition_*` fork reads on the
    device. A move to one chapter has nowhere to write a test — its entry belongs to that
    chapter's own action, which every way in shares — so it is carried ungated.

    `entries` is what a move names, chapter by chapter: the card of a chapter the story's
    own menu holds, the chapter's own stage for one it does not.
    """
    if targets is None:
        return _direct(f"{entries[k + 1]}{k + 1}", actions) if k + 1 < count else None
    if not targets:
        return None
    if len(targets) == 1:
        return _direct(f"{entries[targets[0]]}{targets[0]}", actions)
    held = tuple(gates) + ((),) * len(targets)
    actions[f"c{k}"] = [
        {"stage": f"{entries[target]}{target}", **({"conditions": list(gate)} if gate else {})}
        for target, gate in zip(targets, held)
    ]
    return {"action": f"c{k}", "index": 0}


def build_nodes(
    chapter_names: Sequence[str],
    card_audio: Sequence[str | None] | None = None,
    card_autoplay: bool | Sequence[bool] = False,
    chapter_images: Sequence[str | None] | None = None,
    inventory: Sequence[Item] = (),
    chapter_items: Sequence[Sequence[ItemOp]] | None = None,
    chapter_resets: Sequence[bool] | None = None,
    chapter_next: Sequence[Sequence[int] | None] | None = None,
    chapter_autoplay: bool | Sequence[bool] = True,
    chapter_hidden: Sequence[bool] | None = None,
    chapter_back: Sequence[int | None] | None = None,
    chapter_audio: Sequence[str | None] | None = None,
    card_role: str | None = None,
    menu: bool = True,
    menu_parts: Sequence[bool] | None = None,
    chapter_gates: Sequence[Sequence[dict]] | None = None,
    menu_back: bool = False,
    chapter_order: Sequence[int | None] | None = None,
) -> dict:
    """`nodes.json`: a chapter menu for a story read as a book, its scenes alone for one that branches.

    `m<k>` is a menu card naming chapter k, `s<k>` the chapter audio.
    `ok` on the last chapter is null: the published packs use null, not a
    wrap-around, to end a story.

    A card plays its `audio` as soon as it is drawn, whether or not autoplay is
    on (`readStage` calls `audio_play` for any defined audio); autoplay only
    decides whether the player waits for OK afterwards.

    A chapter stage shows the card it was read from until its own picture, if the
    story has one, replaces it: `chapter_images` is that picture per chapter. A
    story built by `build_story` names a picture for every chapter — its caption,
    its own illustration, or the card it was read from when it brought neither.

    `card_autoplay` is one answer for every card or one per card, for a story that
    runs the parts inside a chapter on their own and stops at its end.

    `chapter_autoplay` is one answer for every chapter or one per chapter, for a
    story whose parts differ: a chapter that runs on by itself is reached from the
    one before it, and a chapter that waits stays on its own picture until the
    player presses OK. A waiting chapter has to take OK, or nothing carries on.

    A story that had an inventory of its own keeps it: `inventory` is its list,
    `chapter_items` the operations each chapter's stage performs on it, and
    `chapter_resets` the chapters that empty it first.

    `chapter_next` is where each chapter's OK press leads: nothing for the chapter
    that follows it, an empty list for the end of the story, one chapter number to
    jump to, or several, which becomes a choice the player scrolls through.

    `chapter_gates` is each target's test, held beside the targets of `chapter_next`: the
    conditions the story wrote on the way to that chapter. Written onto the entry, they are
    the story's own test — its player takes the first entry whose test passes, so a fork
    takes one arm instead of showing a wheel the player has to guess at.

    `chapter_hidden` marks the parts no card announces and no chapter menu lists —
    the hint or the info screen a chapter keeps behind its Back button. `chapter_back`
    is, for the chapter that keeps one, the number of that hidden part: HOME leads to
    it directly, its OK press leads back to the chapter, and its own HOME leads to the
    chapter menu.

    `chapter_audio` is the sound each chapter stage plays, or nothing for the stage no
    audio was written for: a part that carries only its picture, an inventory change or
    a choice to scroll through is a stage of the story too, and plays its card alone.

    `card_role` marks every card with a role the player reads. The Flam export marks them
    "title": its launcher plays and shows such a stage as the announced title of the part
    behind it, and leaves it out of its chapter book, so the gauge and the chapter menu
    hold the story's parts rather than twice as many entries. A Telmi pack has no use for
    a role and gets none.

    `menu` is False for a story whose parts lead into each other by choice rather than in
    order. Neither reference for that shape carries a chapter menu: Telmi's own interactive
    story holds 416 scenes with no `m` action, its `startAction` naming an action that opens
    the first of them, and its Back button walking a chain of `backStage` screens; the
    `melange` sample in Telmi-Sync's source holds six scenes whose every `home` names the
    stage it stands on. A branching story written as a book gets the other shape: a menu of
    one entry per part, mixing the questions a choice asks with the chapters it announces,
    pressing its player through a card before each part. `menu=False` writes the shape those
    packs use — no `m` action, no `m<k>` card, `ok` naming `s<k>` — and names `home` after the
    stage it stands on, which this tool's launcher reads as no home at all: Back stays the
    player's own way out, as the store stories leave it.

    `menu_parts` narrows that menu to the parts the story's own player lists. A story the
    Flam store sold numbers its chapters on the card it announces each one on, and its own
    list holds those and none of the screens a chapter runs through after them; a move to a
    part the list holds names that part directly, so the player is not pressed through a card
    the story never showed.

    `menu_back` puts the published packs' own way out under HOME from a chapter's card: the card
    names one `backAction`, which leads to a silent scene whose OK press opens `backChildAction`.
    That action is left empty, as the reference pack leaves it — Telmi reads an action with no
    entry as "leave the story" — so a second HOME closes the story instead of landing back on the
    card the player is standing on. HOME from a part lands on the card of the chapter it belongs
    to whatever `menu_back` says: the reference's `s<n>.home` names `m` at that chapter's slot. A
    part is never left naming the stage it stands on, which the card answers by replaying the
    same part under every press.

    `chapter_order` is the number the story's own book gives each chapter, where it numbers
    them. The Flam's chapter view walks those numbers 1..n and takes the chapter carrying each,
    so a numbered story gets its menu in that order and not in the order its graph happens to be
    walked in.
    """
    if not chapter_names:
        raise StoryError("no chapters to build a story from")
    if isinstance(card_autoplay, bool):
        card_autoplay = [card_autoplay] * len(chapter_names)

    if card_audio is None:
        card_audio = [None] * len(chapter_names)
    if chapter_images is None:
        chapter_images = [None] * len(chapter_names)
    if chapter_items is None:
        chapter_items = [()] * len(chapter_names)
    if chapter_resets is None:
        chapter_resets = [False] * len(chapter_names)
    if chapter_next is None:
        chapter_next = [None] * len(chapter_names)
    if chapter_gates is None:
        chapter_gates = [()] * len(chapter_names)
    if isinstance(chapter_autoplay, bool):
        chapter_autoplay = [chapter_autoplay] * len(chapter_names)
    if chapter_hidden is None:
        chapter_hidden = [False] * len(chapter_names)
    if chapter_back is None:
        chapter_back = [None] * len(chapter_names)
    if chapter_audio is None:
        chapter_audio = [f"{name}.mp3" for name in chapter_names]

    play = [k for k, hidden in enumerate(chapter_hidden) if not hidden]
    listed = [True] * len(chapter_names) if menu_parts is None else list(menu_parts)
    cards = [k for k in play if menu and listed[k]]
    if chapter_order is not None and all(
        isinstance(chapter_order[k], int) for k in cards
    ):
        # The story's own book lists its chapters by the number each one carries, which is
        # not the order its story reaches them in.
        cards = sorted(cards, key=lambda k: (chapter_order[k], k))
    menu_at = {k: at for at, k in enumerate(cards)}
    menu = bool(cards)
    # A chapter the menu holds is reached through its card; one it does not is reached by
    # the OK press that runs on to it.
    entries = ["m" if k in menu_at else "s" for k in range(len(chapter_names))]
    following = {k: play[at + 1] if at + 1 < len(play) else None for at, k in enumerate(play)}
    # A chapter that runs on to the part after it runs on to the next one the player
    # is taken to, not into the hint sitting behind the chapter before it.
    chapter_next = [
        targets
        if targets is not None or following.get(k) == k + 1
        else ((following[k],) if following.get(k) is not None else ())
        for k, targets in enumerate(chapter_next)
    ]
    # The hidden part a chapter's Back button leads to, and the chapter it hangs off.
    owner = {}
    for k, back in enumerate(chapter_back):
        if back is not None:
            owner.setdefault(back, k)

    # A card or a part one of several branches begins on is reached by scrolling the
    # wheel onto it, which only works while it is waiting for OK.
    chosen = {target for targets in chapter_next if targets and len(targets) > 1 for target in targets}

    stages: dict[str, dict] = {}
    actions: dict[str, list[dict]] = {"m": [{"stage": f"m{k}"} for k in cards]} if menu else {}
    rewind = {"action": "backAction", "index": 0} if menu_back and len(cards) > 1 else None

    def home_of(k: int) -> dict:
        """HOME from part k: onto the card of the chapter it belongs to.

        A part the menu does not hold belongs to the chapter whose card comes before it, so HOME
        from a screen inside a chapter lands on that chapter's entry and not on the screen itself.
        """
        if not menu:
            return {"action": f"s{k}", "index": 0}
        return {"action": "m", "index": menu_at[max((c for c in menu_at if c <= k), default=cards[0])]}

    for k in range(len(chapter_names)):
        if chapter_hidden[k]:
            lead = owner.get(k)
            stage = {
                "image": chapter_images[k],
                "audio": chapter_audio[k],
                "ok": {"action": f"s{lead}", "index": 0} if lead is not None else None,
                "home": home_of(lead) if lead is not None else None,
                "control": {"ok": True, "home": True, "autoplay": False},
            }
            if chapter_items[k]:
                stage["items"] = [_operation(op) for op in chapter_items[k]]
            if chapter_resets[k]:
                stage["inventoryReset"] = True
            stages[f"s{k}"] = stage
            actions[f"s{k}"] = [{"stage": f"s{k}"}]
            continue
        if k in menu_at:
            card: dict = {
                "image": f"m{k}.png",
                "audio": card_audio[k],
                "ok": {"action": f"s{k}", "index": 0},
                "home": rewind,
                "control": {"ok": True, "home": True, "autoplay": card_autoplay[k] and k not in chosen},
            }
            if card_role is not None:
                card["role"] = card_role
            stages[f"m{k}"] = card
        back = chapter_back[k]
        # A part the wheel is scrolled onto waits for OK: an option of a choice runs on
        # by itself only after the player has stopped on it, and a player that reaches an
        # autoplaying option takes it without ever showing the wheel. Where the wheel holds
        # the cards instead, those already wait (above).
        wheel = k in chosen and entries[k] == "s"
        stage = {
            "image": chapter_images[k],
            "audio": chapter_audio[k],
            "ok": _next_move(k, chapter_next[k], chapter_gates[k], len(chapter_names), actions, entries),
            "home": {"action": f"s{back}", "index": 0} if back is not None else home_of(k),
            "control": {
                "ok": not chapter_autoplay[k] or wheel,
                "home": True,
                "autoplay": chapter_autoplay[k] and not wheel,
            },
        }
        ops = [_operation(op) for op in chapter_items[k]]
        if ops:
            stage["items"] = ops
        if chapter_resets[k]:
            stage["inventoryReset"] = True
        stages[f"s{k}"] = stage
        actions[f"s{k}"] = [{"stage": f"s{k}"}]

    # HOME's way out, as the published packs write it: the card names one silent scene, whose OK
    # press opens `backChildAction`. That action is left with no entry, which is how the reference
    # pack ends a story and how the player reads it — an action with nothing to take is a return to
    # the story list. HOME from a card therefore leaves the story instead of landing back on the
    # card the player is standing on.
    if rewind is not None:
        stages["backStage"] = {
            "image": None,
            "audio": None,
            "ok": {"action": "backChildAction", "index": 0},
            "home": rewind,
            "control": {"ok": True, "home": False, "autoplay": True},
        }
        actions["backAction"] = [{"stage": "backStage"}]
        actions["backChildAction"] = []

    # The story opens on its first part: on its card where the menu holds one, and on the
    # part itself where the story's own list starts later, so the parts before it are not
    # left with nothing leading to them.
    opening = menu and play[0] in menu_at
    nodes: dict = {
        "startAction": (
            {"action": "m", "index": menu_at[play[0]]}
            if opening
            else {"action": f"s{play[0]}", "index": 0}
        ),
        "stages": stages,
        "actions": actions,
    }
    if inventory:
        nodes["inventory"] = [_inventory_entry(item, k) for k, item in enumerate(inventory)]
    return nodes


def build_notes(book: Book, menu: bool = True, listed: Sequence[bool] | None = None) -> dict:
    """`notes.json`: the chapter titles, in the slots Telmi-Sync's Studio reads.

    Only the parts a card is drawn for get a card slot: a story that lists some of its
    parts and runs the rest straight through has no card to name.
    """
    notes: dict[str, dict] = {}
    for k, chapter in enumerate(book.chapters):
        if menu and (listed is None or listed[k]):
            notes[f"m{k}"] = {"title": f"m{k}", "notes": chapter.title}
        notes[f"s{k}"] = {"title": chapter.title, "notes": ""}
    return notes


def build_card_audio(
    count: int,
    announce: Announce,
    audios: Path,
    loudness: str | None = None,
    titles: Sequence[str] = (),
    pauses: Sequence[bool] | None = None,
    numbers: Sequence[tuple[int, int]] | None = None,
) -> tuple[list[str | None], bool]:
    """Speak one announcement per card. A failure silences them all: the same
    engine would fail again, and a silent card is still a valid story.

    A card the story runs through without stopping has nothing to announce.

    `numbers` is the number each card announces itself as and the total it counts
    to, which is not `k + 1` and `count` when a part sits between the cards.
    """
    phrases = {
        k: announce.phrase(
            *(numbers[k] if numbers is not None else (k + 1, count)),
            titles[k] if k < len(titles) else "",
        )
        for k in range(count)
        if pauses is None or pauses[k]
    }
    spoken = [k for k, phrase in phrases.items() if phrase is not None]
    if not spoken:
        return [None] * count, 0
    try:
        tts.synthesize_all(
            [phrases[k] for k in spoken],
            announce.language,
            [audios / f"c{k}.mp3" for k in spoken],
            engine=announce.engine,
            voice=announce.voice,
            command=announce.command,
            python=announce.python,
            clip=announce.clip,
            device=announce.device,
            speed=announce.speed,
            expression=announce.expression,
            loudness=loudness,
        )
    except (tts.TtsError, audio.AudioError) as exc:
        log.warning("chapter cards stay silent: %s", exc)
        return [None] * count, 0
    cards: list[str | None] = [None] * count
    for k in spoken:
        cards[k] = f"c{k}.mp3"
    return cards, len(spoken)


def narrate(text: str, announce: Announce | None, dest: Path) -> None:
    """Speak a part of a pack that carries no audio, on the engine the book is read with.

    Unlike a card, a part that cannot be spoken leaves the story without a scene,
    so the failure is raised rather than logged.
    """
    voice = announce or Announce()
    read_engine, read_voice, read_clip, read_device, read_speed, read_expression = voice.reading()
    try:
        tts.narrate(
            text,
            voice.language,
            dest,
            engine=read_engine,
            voice=read_voice,
            command=voice.command,
            python=voice.python,
            clip=read_clip,
            device=read_device,
            speed=read_speed,
            expression=read_expression,
        )
    except tts.TtsError as exc:
        raise StoryError(f"this pack has no audio, and its text cannot be spoken: {exc}") from exc


def _span(segments: Sequence[AudioSegment]) -> float | None:
    """Seconds the segments cover, or None when the pack left a range open."""
    total = 0.0
    for segment in segments:
        if segment.begin is None or segment.end is None:
            return None
        total += segment.end - segment.begin
    return total


def build_snippets(
    chapters: Sequence[Chapter],
    audios: Path,
    seconds: float = CARD_SNIPPET_SECONDS,
    pauses: Sequence[bool] | None = None,
) -> list[str | None]:
    """The first seconds of each part, so a card can be told apart by ear.

    A book cut to the sentence level has hundreds of parts, and no word in any
    language would say which one a card is; its own opening sound does. A part
    shorter than the clip gets no second copy: its card plays the part. A card the
    story runs through without stopping plays no opening of its own.
    """
    cards: list[str | None] = []
    for k, chapter in enumerate(chapters):
        if pauses is not None and not pauses[k]:
            cards.append(None)
            continue
        if not chapter.segments:
            cards.append(None)
            continue
        span = _span(chapter.segments)
        if span is not None and span <= seconds:
            cards.append(f"s{k}.mp3")
            continue
        name = f"c{k}.mp3"
        try:
            audio.render(chapter.segments, audios / name, limit=seconds)
        except audio.AudioError as exc:
            log.warning("cards stay silent: %s", exc)
            return [None] * len(chapters)
        cards.append(name)
    return cards


def build_story(
    book: Book,
    out_dir: Path,
    announce: Announce | None = None,
    cover: Path | None = None,
    cut: str = "chapter",
    crop: str = "center",
    lunii_dir: Path | None = None,
    player: str = "telmi",
    view: dict | None = None,
    negative: bool = False,
    captions: bool = False,
    captions_upper: bool = False,
    pictures: Sequence[Path | None] = (),
    card_pictures: Sequence[Path | None] = (),
    keep_cover_audio: bool = False,
    own_pictures: bool = False,
    own_screen: tuple[int, int] | None = None,
) -> StoryReport:
    """Render every chapter to `audios/` and write the story's JSON files and images.

    `cover` is the user's picture: it becomes the title image, the cover and the
    background of every card, which carries the chapter number and the total.
    `crop` says which band of it survives the three different aspect ratios, and
    `view` the frame moved or enlarged off that band (see images.crop_view).
    `player` decides the size every picture is drawn at.

    `lunii_dir` gets the same pictures drawn again for a greyscale Lunii screen:
    a plain player has no colour panel, so its set is drawn light-on-dark the
    other way round and flattened to the sixteen greys the card keeps. `negative`
    turns that set inside out, as an old film's negative reads.

    `captions` gives each part a picture of its own words, shown while its audio
    plays. That needs the book cut to sentences — one sentence per part, one
    picture per sentence — and a screen big enough to read a sentence on.
    `captions_upper` letters those pictures in capitals.

    `pictures` is the picture a story pack carries for each of its parts: each card
    is then drawn over its own part's picture, at `player`'s size. `cover` still
    outranks it, and a part with no picture of its own takes the cover's.

    `card_pictures` is the picture a story's chapter cards are drawn over, where that is
    not the picture their parts play over: the card is lettered over its own, and the part
    plays over its own.

    `keep_cover_audio` says the pack's own sounds are this story's sounds: the sound the
    pack carries for its cover is written into title.mp3 as that pack carries it, copied
    rather than re-encoded, and a card the pack left unspeaking gets no sentence made
    here - it keeps the card's picture and its lettering and plays nothing. Which picture
    is kept is decided before this function is reached; the frame, the zoom and the two
    levels are the user's, whatever picture was chosen for the cards.

    `own_pictures` says `cover` is one the pack carries rather than one the user named:
    a picture the pack carries fills the screen it is drawn onto, and a picture the user
    named keeps the frame they set.

    `own_screen` is the screen the story's own pictures were drawn for, so a part's small
    picture is grown to the size the story drew it at against ours.
    """
    if not book.chapters:
        raise StoryError("the pack contains no chapter with audio or text")
    silent = [c for c in book.chapters if not c.segments and not c.body]
    if silent:
        log.warning(
            "%d chapter(s) carry neither audio nor words, starting with %r: they keep their card and their picture",
            len(silent),
            silent[0].title,
        )
    if captions and cut != "sentence":
        raise StoryError("the sentence pictures need one sentence per part: --cut sentence")
    if captions and player not in CAPTION_PLAYERS:
        raise StoryError(f"the sentence pictures are drawn for a {' or a '.join(CAPTION_PLAYERS)} screen, not {player}")

    audios = out_dir / "audios"
    scene = out_dir / "images"
    audios.mkdir(parents=True, exist_ok=True)
    scene.mkdir(parents=True, exist_ok=True)

    count = len(book.chapters)
    chapter_names = [f"s{k}" for k in range(count)]
    # A part only the Back button reaches is not one of the chapters the story counts:
    # it gets no card, no number on a card, and no place in the chapter menu. A story that
    # numbers its own chapters lists those and none of the screens it runs through inside
    # them; a story that numbers none counts every part, which is what a book does.
    named = any(chapter.listed for chapter in book.chapters)
    listed = [chapter.listed for chapter in book.chapters] if named else [True] * count
    shown = [k for k, chapter in enumerate(book.chapters) if not chapter.hidden and listed[k]]
    if all(book.chapters[k].listed_at is not None for k in shown):
        shown = sorted(shown, key=lambda k: (book.chapters[k].listed_at, k))
    card_at = {k: at for at, k in enumerate(shown)}
    numbers = [(card_at[k] + 1, len(shown)) if k in card_at else (k + 1, count) for k in range(count)]
    modes = set()
    spoken = [c for c in book.chapters if not c.segments and c.body]
    if spoken:
        log.info(
            "this pack carries no audio: %d part(s) will be spoken from their text",
            len(spoken),
        )
    # A part with neither audio nor words gets no MP3: its stage plays nothing and
    # shows its own picture, which is what the story it came out of does with it.
    scene_audio = [
        f"{name}.mp3" if chapter.segments or chapter.body else None
        for name, chapter in zip(chapter_names, book.chapters)
    ]
    for name, chapter in zip(chapter_names, book.chapters):
        if chapter.segments:
            log.info("rendering %s (%d audio clip group(s)) <- %s", name, len(chapter.segments), chapter.title)
            modes.add(audio.render(chapter.segments, audios / f"{name}.mp3"))
        elif chapter.body:
            log.info("speaking %s (%d characters) <- %s", name, len(chapter.body), chapter.title)
            narrate(chapter.body, announce, audios / f"{name}.mp3")
            modes.add("spoken")

    # An autoplaying story pauses where it was told to; one that does not autoplay
    # pauses at its chapters, however finely it was cut.
    autoplay = bool(announce.autoplay) if announce is not None else False
    pauses = pause_points(book.chapters, cut, announce.pause_after if autoplay and announce else "chapter")
    pauses = [stop and k in card_at for stop, k in zip(pauses, range(count))]

    # A part several parts lead to is a choice, and a story of choices has no chapter order to
    # announce: its published form is the scenes themselves, each leading onto the next. A
    # story that numbers its own chapters keeps its list whatever its parts lead to.
    choices = sum(1 for chapter in book.chapters if chapter.next and len(chapter.next) > 1)
    menu = choices == 0 or named
    if not menu:
        log.info(
            "the story branches at %d part(s): its parts lead straight onto each other, with no chapter menu",
            choices,
        )
    elif named and choices:
        log.info(
            "the story branches at %d part(s) and keeps the %d chapter(s) its own player numbers",
            choices,
            len(shown),
        )

    chapter_card_audio = [chapter.card_audio for chapter in book.chapters]
    cards = [None] * count
    spoken = 0
    if announce is not None and announce.mode != "off" and menu:
        # A story pack that speaks on its own cards brought that sound in with it. The
        # card keeps it, and only the cards it left silent get one made here.
        for k, sound in enumerate(chapter_card_audio):
            if sound is None or not pauses[k]:
                continue
            try:
                audio.render((AudioSegment(sound),), audios / f"c{k}.mp3")
            except audio.AudioError as exc:
                log.warning("card %d keeps no audio: %s", k + 1, exc)
                continue
            cards[k] = f"c{k}.mp3"
        kept = sum(1 for card in cards if card)
        if kept:
            log.info("keeping the story's own card audio on %d card(s)", kept)
        waiting = [bool(stop) and card is None for stop, card in zip(pauses, cards)]
        to_make = sum(1 for stop in waiting if stop)
        if keep_cover_audio:
            # The pack's own sounds are this story's sounds: a card the pack left
            # unspeaking stays unspeaking, rather than getting a sentence made here.
            log.info("keeping the pack's own chapter sounds: %d card(s) stay silent", to_make)
        elif cut == "chapter" and announce.mode != "snippet":
            # The card is heard over the narration, so it is levelled against it:
            # one pack's audio sits at -18 LUFS, another's at -25.
            story = audio.loudness(audios / f"{chapter_names[0]}.mp3")
            where = f"; the card is levelled to {tts.card_target(story):.1f} LUFS" if story is not None else ""
            log.info("speaking %d chapter card(s) in %s%s", to_make, language(announce.language).name, where)
            made, _ = build_card_audio(
                count,
                announce,
                audios,
                tts.card_loudness(story),
                [c.title for c in book.chapters],
                waiting,
                numbers,
            )
            cards = [carried or fresh for carried, fresh in zip(cards, made)]
        else:
            log.info("playing the first %.1f s of each of the %d stopping card(s)", announce.seconds, to_make)
            made = build_snippets(book.chapters, audios, announce.seconds, waiting)
            cards = [carried or fresh for carried, fresh in zip(cards, made)]
        spoken = sum(1 for card in cards if card)

    # A card the story stops on carries its card audio. A card left with nothing to say
    # is not a stop: `--announce off` and a kept chapter sound both leave one behind at
    # every part, and each would be a silent screen to press through.
    pauses = [stop and card is not None for stop, card in zip(pauses, cards)]

    # The player plays title.mp3 when the story is selected, so the pack's own
    # spoken title belongs there rather than in a second stage inside the story.
    title_path = out_dir / "title.mp3"
    own_title = book.front_matter[0].src if keep_cover_audio and len(book.front_matter) == 1 else None
    if own_title is not None and own_title.resolve() != title_path.resolve():
        # Kept as the pack carries it: the file itself, so it reaches the player at the
        # bitrate and length the pack's own cover sound was made at.
        shutil.copyfile(own_title, title_path)
        log.info("title.mp3: the pack's own %s, copied as it is", own_title.name)
        title_source = "the pack's own cover sound"
    else:
        if keep_cover_audio:
            log.warning("keeping the pack's cover sound: %s carries none to copy", out_dir.name)
        if book.front_matter:
            log.info("rendering title.mp3 from the pack's front matter")
            modes.add(audio.render(book.front_matter, title_path))
            title_source = "front matter"
        elif all(not chapter.segments for chapter in book.chapters):
            log.info("a spoken story has no recorded title; speaking %r as title.mp3", book.title)
            narrate(book.title, announce, title_path)
            title_source = "spoken title"
        else:
            log.info("pack has no front-matter audio; writing 1s of silence as title.mp3")
            audio.render_silence(title_path, 1.0)
            title_source = "generated silence"

    code = announce.language if announce is not None else "en"
    show_total = announce.show_total if announce is not None else True
    show_word = announce.show_word if announce is not None else True
    # A part cut below chapter level has no name of its own: the outline names the
    # chapter, and the part is a piece of it.
    titles = [part_title(c.title, code) for c in book.chapters] if cut == "chapter" else [""] * count
    show_title = bool(announce.show_title) if announce is not None else False
    show_osd = bool(announce.show_osd) if announce is not None else True
    number_at, title_at = images.card_places(
        announce.number_at if announce is not None else images.CARD_NUMBER_PLACE,
        announce.title_at if announce is not None else images.CARD_TITLE_PLACE,
    )
    title_big = bool(announce.title_big) if announce is not None else False
    scene_size = images.screen(player)[0]
    grounds = list(pictures)[:count]
    card_grounds = [
        card_pictures[k] if k < len(card_pictures) and k in card_at else None for k in range(count)
    ]
    # A chapter that has a key of its own is a chapter of a story the listener picks a
    # chapter out of, and its card is drawn as that list of chapter names. The names are
    # then the card itself: they are lettered whatever the card options say, and the
    # counter carries its number alone, because the name it stands under says which
    # chapter it is.
    wheel = any(card_grounds)
    labels = [
        images.card_label(
            code,
            card_at[k] + 1,
            len(shown),
            cut == "chapter" and show_word and not wheel,
            show_total,
            scene_size,
        )
        if k in card_at
        else ""
        for k in range(count)
    ]
    # A title is a line of its own, and only where the card can letter it. A card whose
    # lettering was switched off carries none of it, its title included.
    lettered = [
        images.card_title(title, scene_size, title_big) if show_osd and (show_title or wheel) else ""
        for title in titles
    ]
    # The chapters a story numbers either side of one another are not the parts sitting
    # either side of its card: a wheel card letters the two names the story's own numbering
    # puts before and after the chapter it is on.
    by_number = {card_at[k]: lettered[k] for k in shown}
    beside = (
        [
            (by_number.get(card_at[k] - 1, ""), by_number.get(card_at[k] + 1, "")) if k in card_at else ("", "")
            for k in range(count)
        ]
        if wheel
        else []
    )
    texts = [chapter.text for chapter in book.chapters]
    # A part whose words the font cannot write gets no caption picture: its audio
    # plays over its own card, as it does when no caption was asked for.
    captioned = (
        [bool(images.caption_lines(text, *scene_size, captions_upper)) for text in texts]
        if captions
        else [False] * count
    )
    own = sum(1 for picture in grounds if picture is not None)
    over_cards = sum(1 for picture in card_grounds if picture is not None)
    contrast = announce.contrast if announce is not None else 1.0
    luminosity = announce.luminosity if announce is not None else 1.0
    def draw(target: Path, style: str) -> bool:
        """The title image, the cover and every card, at one player's sizes.

        True when the pictures came out of the story's own artwork, which is when a
        part that brought a picture of its own also gets it unlettered.
        """
        scene, cover_size = images.screen(player)
        # A four-grey card is the Lunii's, and carries its number alone.
        cards = (
            [str(card_at[k] + 1) if k in card_at else "" for k in range(count)]
            if style == "bw"
            else labels
        )
        # A card with its on-screen lettering switched off is the plain cover: no
        # number, no opening words, no title.
        if show_osd:
            words = texts
        else:
            cards, words = [""] * count, [""] * count
        # The negative is asked for where the screen is hard to read: the greys of
        # a Lunii behind its plastic window. A colour card has nothing to invert.
        grey = negative and style == "bw"
        if cover is not None or own:
            try:
                images.write_cover(
                    cover,
                    target,
                    cards,
                    words,
                    crop,
                    style,
                    scene,
                    cover_size,
                    view,
                    grey,
                    contrast,
                    luminosity,
                    lettered,
                    number_at,
                    title_at,
                    title_big=title_big,
                    grounds=grounds,
                    card_grounds=card_grounds,
                    own_pictures=own_pictures,
                    own_screen=own_screen,
                    neighbours=beside,
                    cards=[menu and k in card_at for k in range(count)],
                )
                return True
            except images.ImageError as exc:
                # The audio is already rendered by now, and a picture the machine
                # cannot read is no reason to throw it away: the cards fall back to
                # the placeholder and the pack still plays.
                log.error("drawing without the cover: %s", exc)
        (target / "images").mkdir(parents=True, exist_ok=True)
        for index, text in enumerate(words):
            if not menu or index not in card_at:
                continue
            (target / "images" / f"m{index}.png").write_bytes(
                images.card_png(
                    cards[index],
                    text,
                    *scene,
                    style=style,
                    negative=grey,
                    title=lettered[index],
                    number_at=number_at,
                    title_at=title_at,
                    title_big=title_big,
                )
            )
        (target / images.TITLE_IMAGE).write_bytes(
            images.placeholder_png(*scene, style=style, negative=grey)
        )
        (target / images.COVER_IMAGE).write_bytes(
            images.placeholder_png(*cover_size, style=style, negative=grey)
        )
        (target / "images" / images.PLAY_IMAGE).write_bytes(
            images.placeholder_png(*scene, style=style, negative=grey)
        )
        return False

    def draw_captions(target: Path, style: str) -> None:
        """One picture per part: its whole sentence, on the card's own ground."""
        grey = negative and style == "bw"
        for index, (text, shown) in enumerate(zip(texts, captioned)):
            if shown:
                (target / "images" / f"s{index}.png").write_bytes(
                    images.caption_png(text, *scene_size, style=style, negative=grey, upper=captions_upper)
                )

    from_cover = "" if cover is None else f" from the cover {cover.name}"
    over_own = f", {own} of them over the story's own picture" if own else ""
    over_card = f", {over_cards} card(s) over their chapter's own picture" if over_cards else ""
    if menu:
        log.info("drawing %d card(s)%s%s%s", len(shown), from_cover, over_own, over_card)
    else:
        log.info("no card to draw: the cover and %d part picture(s)%s", own, from_cover)
    drew_cover = draw(out_dir, "colour")
    if captions:
        log.info("drawing %d sentence picture(s) for the %s screen", sum(captioned), player)
        draw_captions(out_dir, "colour")
    if lunii_dir is not None:
        log.info(
            "drawing the same %s in greys for the Lunii",
            f"{count} card(s)" if menu else "part pictures",
        )
        draw(lunii_dir, "bw")

    metadata = build_metadata(book)
    # The picture a part plays over: its own words when they are drawn on screen, its
    # own picture when it brought one, and its own card for the parts that brought
    # none — the one picture that always says which part this is. A story read as its
    # parts alone has no card to borrow, so such a part is left with no picture at all,
    # as the published branching packs leave theirs: the player keeps showing the
    # picture of the part before it.
    chapter_images = [
        f"s{k}.png"
        if shown or (drew_cover and k < len(grounds) and grounds[k] is not None)
        else (f"m{k}.png" if menu and k in card_at else None)
        for k, shown in enumerate(captioned)
    ]
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    nodes = build_nodes(
        chapter_names,
        cards,
        [not stop for stop in pauses],
        chapter_images,
        book.inventory,
        [chapter.items for chapter in book.chapters],
        [chapter.inventory_reset for chapter in book.chapters],
        [chapter.next for chapter in book.chapters],
        [chapter.autoplay for chapter in book.chapters],
        [chapter.hidden for chapter in book.chapters],
        [chapter.back for chapter in book.chapters],
        scene_audio,
        card_role="title" if player in FLAM_PLAYERS else None,
        menu=menu,
        menu_parts=listed,
        chapter_gates=[chapter.next_gates for chapter in book.chapters],
        # The chapter list under HOME is the Telmi player's own shape: the Flam launcher keeps its
        # own chapter book, and the Lunii's archive has no way to say "open this list at the entry
        # the story has reached".
        menu_back=named and player == "telmi",
        chapter_order=[chapter.listed_at for chapter in book.chapters],
    )
    # Counted from the graph rather than from `pauses`: a card several branches begin on
    # waits for OK whatever it carries, so that the wheel can be scrolled onto it.
    waiting = sum(
        1
        for k in range(count)
        if not (nodes["stages"].get(f"m{k}") or nodes["stages"][f"s{k}"])["control"]["autoplay"]
    )
    log.info(
        "the story stops after %s of the %d part(s)",
        f"{waiting} {'card(s)' if menu else 'part(s)'}" if waiting else "nothing",
        count,
    )
    (out_dir / "nodes.json").write_text(
        json.dumps(nodes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    if book.inventory:
        log.info(
            "keeping the story's %d inventory item(s) and their %d picture(s)",
            len(book.inventory),
            sum(1 for item in book.inventory if item.image is not None),
        )
        _write_inventory_images(book.inventory, out_dir)
    (out_dir / "notes.json").write_text(
        json.dumps(build_notes(book, menu, listed), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # No story teller reads these. They are the pack's own words, kept beside the
    # audio they were read over, so the conversion does not throw the text away.
    text_dir = out_dir / "text"
    body = book_text(book)
    if body:
        text_dir.mkdir(parents=True, exist_ok=True)
        (text_dir / "book.txt").write_text(body, encoding="utf-8")
        log.info("keeping the book's text in text/book.txt")
    byline = book.author or book.narrator or ""
    timed = 0
    audio.prefetch(
        audios / f"{name}.mp3" for name, chapter in zip(chapter_names, book.chapters) if chapter.spans
    )
    for name, chapter in zip(chapter_names, book.chapters):
        if not chapter.spans:
            continue
        length = audio.duration(audios / f"{name}.mp3")
        if synced_text(chapter, text_dir, name, length, book.title, byline):
            timed += 1
    if timed:
        log.info("keeping the synced words of %d part(s) in text/ as .lrc and .srt", timed)

    audio_mode = modes.pop() if len(modes) == 1 else ("silent" if not modes else "mixed")
    return StoryReport(
        out_dir=out_dir,
        stages=tuple(chapter_names),
        title_source=title_source,
        cards=spoken,
        captions=sum(captioned),
        parts=count,
        audio_mode=audio_mode,
    )


def write_story_zip(story_dir: Path, parent: Path, player: str = "telmi") -> Path:
    """Package the story folder for Telmi-Sync's zip import.

    `findDirectory` in ConvertZip.js counts the Telmi marker files per zip
    directory and needs exactly four, so the folder goes in nested one level
    rather than unpacked at the archive root. The archive is named after the
    machine the story was drawn for, so the file in the download folder says
    which player it is for.
    """
    zip_path = parent / f"{story_dir.name}-{player}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in sorted(story_dir.rglob("*")):
            if entry.is_file():
                archive.write(entry, f"{story_dir.name}/{entry.relative_to(story_dir)}")
    return zip_path
