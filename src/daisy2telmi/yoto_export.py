"""Write a story out as the export a Yoto card's servers give back.

A Yoto card carries no audio: it holds a `https://yoto.io/<cardId>` link, and the player
fetches the story from Yoto's servers when it scans it. A story written for Yoto is
therefore not a folder a device reads off a disk — it is the payload an upload takes: the
card's own JSON beside one sound per chapter, written in the shape the export arrives in,
which is why `yoto` reads what is written here straight back.

The card is audio-only. It carries no text beside its sound, and the only picture it
shows is the 16x16 icon a chapter names, so the story's cards and its bigger pictures are
left out: what goes over is the chapter sounds, the card's sleeve, and the part list with
its choices.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from . import audio
from .detector import YOTO_AUDIO_DIR, YOTO_CARD_FILES, YOTO_COVER_DIR, YOTO_DATA_DIR
from .extractor import Book, Chapter, renumber_targets
from .telmi_builder import Announce, narrate
from .yoto import BUTTONS

log = logging.getLogger(__name__)

# A chapter key in the card's own shape: ten letters and digits.
KEY_LENGTH = 10
# How long the player waits between two scans before it starts the story over.
RESUME_TIMEOUT = 2592000
CATEGORY = "stories"
_SLUG = re.compile(r"[^a-z0-9]+")
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class YotoError(RuntimeError):
    """A story that cannot be put on a card."""


def card_key(number: int, title: str) -> str:
    """The card's key for one chapter: the same ten characters on every run.

    Deterministic on purpose — a chapter's buttons name other chapters by key, so a
    story written twice has to land on the same keys or its choices move.
    """
    digest = hashlib.sha256(f"{number}\0{title}".encode()).digest()
    return "".join(c for c in base64.b64encode(digest).decode() if c.isalnum())[:KEY_LENGTH]


def slug(title: str) -> str:
    """The name the card files a story under: lower case, one dash between its words.

    A story named in letters the card's own names never carry gets a hash instead, so
    two of them do not end up filed under the same name.
    """
    named = _SLUG.sub("-", title.lower()).strip("-")
    return named or hashlib.sha256(title.encode()).hexdigest()[:12]


def file_name(key: str, title: str) -> str:
    """The export's name for one chapter's sound: its key, then its title.

    The key leads so the files sort in the order the export names its chapters, and the
    title is kept in the story's own letters — only what a path cannot hold is dropped.
    """
    named = _UNSAFE.sub("-", title).strip("-")
    return f"{key}-{named or 'chapter'}.mp3"


def hash_name(digest: bytes) -> str:
    """How Yoto writes a sha256: base64, the url-safe alphabet, no padding."""
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def reference(digest: bytes) -> str:
    """How the card's JSON names a sound or a picture it holds on Yoto's servers."""
    return f"yoto:#{hash_name(digest)}"


def playable(book: Book) -> tuple[Chapter, ...]:
    """The parts a card can play, with their leads renumbered to these numbers.

    A part only the Back button reaches has no button on a Yoto player, and a part with
    neither a sound nor words to be spoken from has nothing to play.
    """
    chapters = renumber_targets(
        book.chapters, [k for k, chapter in enumerate(book.chapters) if not chapter.hidden]
    )
    return renumber_targets(
        chapters, [k for k, chapter in enumerate(chapters) if chapter.segments or chapter.body]
    )


def _goto(key: str) -> dict:
    return {"cmd": "goto", "params": {"chapterKey": key, "trackKey": key}}


def events_of(chapter: Chapter, keys: Sequence[str]) -> dict:
    """The card's answers to its three moves, from where this part leads.

    A part that plays on to the next one names no move. One that ends the story stops at
    the end of its sound. A single jump goes where it leads when its sound ends; a
    choice puts its answers on the left button and the right button, and a third on the
    end of the sound — three moves at most, which is all a Yoto player can answer.
    """
    lead = chapter.next
    if lead is None:
        return {}
    if not lead:
        return {"onEnd": {"cmd": "stop"}}
    targets = [keys[position] for position in lead if 0 <= position < len(keys)]
    if not targets:
        return {}
    if len(targets) == 1:
        return {"onEnd": _goto(targets[0])}
    if len(targets) > len(BUTTONS):
        log.warning(
            "%s offers %d choices: the card answers %d and the rest is dropped",
            chapter.title,
            len(targets),
            len(BUTTONS),
        )
    events = {button: _goto(key) for button, key in zip(BUTTONS, targets[: len(BUTTONS)])}
    if len(targets) < len(BUTTONS):
        events["onEnd"] = {"cmd": "stop"}
    return events


def interactive(chapters: Sequence[Chapter]) -> bool:
    """Whether the card has to be played as a branching story.

    A chapter that leads on to the one after it, or that simply stops, is a chapter of a
    linear story; one that offers a choice, or jumps to a chapter that is not the next,
    needs the player's own buttons.
    """
    return any(
        chapter.next
        and (len(chapter.next) > 1 or any(target != number + 1 for target in chapter.next))
        for number, chapter in enumerate(chapters)
    )


@dataclass(frozen=True)
class Part:
    """One chapter's sound in the export, and what the card says about it."""

    key: str
    title: str
    path: Path
    duration: int
    size: int
    digest: bytes
    channels: str
    events: dict


def _parts(chapters: Sequence[Chapter], into: Path, announce: Announce | None) -> list[Part]:
    into.mkdir(parents=True, exist_ok=True)
    keys = [card_key(number, chapter.title) for number, chapter in enumerate(chapters)]
    parts: list[Part] = []
    for number, chapter in enumerate(chapters):
        sound = into / file_name(keys[number], chapter.title)
        if chapter.segments:
            log.info("rendering %s <- %s", sound.name, chapter.title)
            audio.render(chapter.segments, sound)
        else:
            log.info("speaking %s <- %s", sound.name, chapter.title)
            narrate(chapter.body, announce, sound)
        spec = audio.probe(sound)
        parts.append(
            Part(
                key=keys[number],
                title=chapter.title,
                path=sound,
                duration=round(audio.duration(sound) or 0),
                size=sound.stat().st_size,
                digest=hashlib.sha256(sound.read_bytes()).digest(),
                channels=spec[2] if spec else "mono",
                events=events_of(chapter, keys),
            )
        )
    return parts


def card_of(
    book: Book,
    chapters: Sequence[Chapter],
    parts: Sequence[Part],
    cover: str | None = None,
    card_id: str | None = None,
) -> dict:
    """The card's own JSON, in the shape its servers write it in.

    `chapters` and `parts` are the same chapters: the part list, and the sound written
    for each of them. `cover` is the reference the card's sleeve gets once it is on
    Yoto's servers.
    """
    name = slug(book.title)
    branching = interactive(chapters)
    entries = []
    for number, part in enumerate(parts):
        # The sound goes up as an MP3; `transcodeAudioUploads` below is what makes Yoto
        # store the AAC the player plays, which an upload names instead of this.
        track = {
            "key": part.key,
            "title": part.title,
            "type": "audio",
            "format": "mp3",
            "channels": part.channels,
            "duration": part.duration,
            "fileSize": part.size,
            "trackUrl": reference(part.digest),
        }
        if part.events:
            track["events"] = part.events
        entries.append(
            {
                "key": part.key,
                "title": part.title,
                "overlayLabel": str(number + 1),
                "duration": part.duration,
                "fileSize": part.size,
                "tracks": [track],
            }
        )
    config: dict = {"resumeTimeout": RESUME_TIMEOUT, "autoadvance": "none"}
    if branching:
        # A branching story is played with its own buttons, so the player's chapter and
        # track skipping are switched off: they would walk past the choice.
        config.update({"disableTrackNav": True, "disableChapterNav": True})
    content: dict = {
        "version": "1",
        "activity": "yoto_Player",
        "playbackType": "interactive" if branching else "linear",
        "config": config,
        "editSettings": {
            "autoOverlayLabels": "chapters",
            "transcodeAudioUploads": True,
            "transcodePreset": "auto",
        },
        "chapters": entries,
    }
    if cover:
        content["cover"] = {"imageL": cover}
    metadata: dict = {"category": CATEGORY}
    if book.author:
        metadata["author"] = book.author
    if book.language:
        metadata["languages"] = [book.language]
    card = {"title": book.title, "slug": name, "sortkey": name, "content": content, "metadata": metadata}
    if card_id:
        card["cardId"] = card_id
    return card


def export(
    book: Book,
    dest: Path,
    cover: Path | None = None,
    announce: Announce | None = None,
    card_id: str | None = None,
) -> list[Path]:
    """Write `book` into `dest` as a Yoto export, and list what was written."""
    chapters = playable(book)
    if not chapters:
        raise YotoError("the story has no part with a sound to put on a card")
    parts = _parts(chapters, dest / YOTO_AUDIO_DIR, announce)
    written = [part.path for part in parts]
    if cover is not None and cover.is_file():
        sleeve = dest / YOTO_COVER_DIR / cover.name
        sleeve.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cover, sleeve)
        written.append(sleeve)
    data = dest / YOTO_DATA_DIR / YOTO_CARD_FILES[0]
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text(
        json.dumps(card_of(book, chapters, parts, card_id=card_id), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    written.append(data)
    log.info(
        "%s card: %d chapter(s) at %d s",
        "interactive" if interactive(chapters) else "linear",
        len(parts),
        sum(part.duration for part in parts),
    )
    return written
