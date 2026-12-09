"""Read a Yoto card's story back in.

A Yoto card carries no audio: it is a tag holding a `https://yoto.io/<cardId>` link, and
the player fetches the story from Yoto's servers when it scans it. What a user can hand
this tool is the export those servers gave back — `data/` with the card's own JSON,
`audio/` with one file per chapter named `<key>-<title>`, `icons/` with the 16x16 picture
each chapter shows, and `cover/` with the card's sleeve.

The card is audio-only. It carries no text beside its audio, so a Yoto story cannot be
cut finer than its chapters, and its chapter pictures are 16x16 icons for the player's
own display rather than scenes, so they are left out of the book.
"""

from __future__ import annotations

import json
from pathlib import Path

from .detector import YOTO_AUDIO_DIR, YOTO_CARD_FILES, YOTO_DATA_DIR, DaisyPackError, StoryPack
from .extractor import AudioSegment, Book, Chapter, renumber_targets

# The three moves an interactive chapter answers: the left button, the right button, and
# the end of its audio.
BUTTONS = ("onLhb", "onRhb", "onEnd")


def card_json(root: Path) -> dict:
    """The card's own JSON, preferring the copy that carries the most."""
    for name in YOTO_CARD_FILES:
        path = root / YOTO_DATA_DIR / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DaisyPackError(f"{path} is not readable JSON: {exc}") from exc
        if isinstance(data, dict):
            return data
    raise DaisyPackError(f"no Yoto card JSON found in {root / YOTO_DATA_DIR}")


def _text(value: object) -> str | None:
    """A JSON string worth keeping: not missing, not empty."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _chapters(card: dict) -> list[dict]:
    content = card.get("content")
    listed = content.get("chapters") if isinstance(content, dict) else None
    if not isinstance(listed, list):
        # The stripped-down export a downloader writes lists its chapters at the top.
        listed = card.get("chapters")
    if not isinstance(listed, list):
        raise DaisyPackError("the card JSON carries no chapters")
    return [chapter for chapter in listed if isinstance(chapter, dict)]


def _tracks(chapter: dict) -> list[dict]:
    tracks = chapter.get("tracks")
    found = [track for track in tracks if isinstance(track, dict)] if isinstance(tracks, list) else []
    # That stripped-down export names its audio after the chapter and lists no tracks.
    return found or [{}]


def _named(files: list[Path], key: str) -> Path | None:
    """The export's file for one chapter or track key, named `<key>-<title>`."""
    wanted = key.lower()
    for path in files:
        name = path.name.lower()
        if name == wanted or name.startswith(wanted + "-") or name.startswith(wanted + "."):
            return path
    return None


def _metadata(card: dict) -> dict:
    meta = card.get("metadata")
    return meta if isinstance(meta, dict) else {}


def _language(meta: dict) -> str | None:
    languages = meta.get("languages")
    if isinstance(languages, list):
        for value in languages:
            language = _text(value)
            if language:
                return language
    return None


def _lead(events: dict, at: dict[str, int]) -> tuple[tuple[int, ...] | None, bool]:
    """Where the card's own buttons lead, and whether the card waits for one.

    The leads are part numbers: None is the part that follows it, an empty tuple is the
    end of the story, and several numbers are the choice the player is offered. A linear
    card names no buttons at all.
    """
    leads: list[int] = []
    stops = False
    for name in BUTTONS:
        event = events.get(name)
        if not isinstance(event, dict):
            continue
        command = event.get("cmd")
        if command == "goto":
            params = event.get("params")
            target = at.get(str(params.get("chapterKey"))) if isinstance(params, dict) else None
            if target is not None and target not in leads:
                leads.append(target)
        elif command == "stop":
            stops = True
    if leads:
        return tuple(leads), False
    return ((), True) if stops else (None, True)


def read_yoto(pack: StoryPack) -> Book:
    """The card's chapters, as the part list a DAISY pack gives."""
    card = card_json(pack.root)
    drafts = _chapters(card)
    audio = sorted(
        (
            p
            for p in (pack.root / YOTO_AUDIO_DIR).iterdir()
            if p.is_file() and not p.name.startswith(".")
        ),
        key=lambda p: p.name,
    )
    at = {str(chapter.get("key")): number for number, chapter in enumerate(drafts) if chapter.get("key")}
    chapters: list[Chapter] = []
    for number, draft in enumerate(drafts):
        key = str(draft.get("key") or "")
        segments: list[AudioSegment] = []
        events: dict = {}
        for track in _tracks(draft):
            path = _named(audio, str(track.get("key") or key))
            if path is None:
                continue
            segments.append(AudioSegment(path))
            if not events and isinstance(track.get("events"), dict):
                events = track["events"]
        lead, autoplay = _lead(events, at)
        chapters.append(
            Chapter(
                title=_text(draft.get("title")) or f"Chapter {number + 1}",
                segments=tuple(segments),
                group=number + 1,
                next=lead,
                autoplay=autoplay,
            )
        )
    if not any(chapter.segments for chapter in chapters):
        raise DaisyPackError(
            f"no file under {pack.root / YOTO_AUDIO_DIR} is named after the card's chapters"
        )
    meta = _metadata(card)
    return Book(
        title=_text(card.get("title")) or pack.folder or "Untitled",
        chapters=renumber_targets(chapters, range(len(chapters))),
        author=_text(meta.get("author")),
        language=_language(meta),
        identifier=_text(card.get("slug")),
        card_uuid=_text(card.get("cardId")),
        source="yoto",
    )
