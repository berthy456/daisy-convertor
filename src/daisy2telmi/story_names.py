"""The names a card's stories have in the stores that sold them.

A card names its stories by uuid. A Flam keeps a title in the ciphered `info` of a story
this tool wrote, and nothing readable for the ones its own store put there; a Lunii keeps
no title for any story. The two lists the Lunii and Flam stores answer with are kept in a
file of this app's own, so a card is named offline afterwards, and asked for again every
three days.

The official list is the one the Lunii app itself reads. It is served to a guest: a first
call asks for a token, a second sends it. The community list is the file the Lunii.QT
project keeps for stories no store sells, which it maintains in the open.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import settings

log = logging.getLogger(__name__)

TOKEN_URL = "https://server-auth-prod.lunii.com/guest/create"
OFFICIAL_URL = "https://server-data-prod.lunii.com/v2/packs"
COMMUNITY_URL = "https://raw.githubusercontent.com/o-daneel/Lunii.QT/master/res/unofficial.json"

TIMEOUT = 20
CACHE_NAME = "story_names.json"
SOURCES = ("official", "community")
# The store adds stories and the community list is edited in the open, so a copy older than
# this is asked for again the next time a card is read.
AGE = 3 * 24 * 3600

# The stores name their titles by their own locale codes. Each of this app's languages
# gets the ones it can read, in the order it should take them.
LOCALES = {
    "en": ("en_US", "en_GB"),
    "fr": ("fr_FR", "fr_CA"),
    "de": ("de_DE",),
    "es": ("es_ES", "es_MX"),
    "it": ("it_IT",),
    "nl": ("nl_NL", "nl_BE"),
    "pt": ("pt_BR", "pt_PT"),
}


def cache_path() -> Path:
    return settings.data_dir() / CACHE_NAME


def _read(url: str, headers: dict[str, str] | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def _official() -> dict[str, dict]:
    """The store's own catalogue: one entry per pack, each with a title per language it is sold in."""
    token = json.loads(_read(TOKEN_URL))["response"]["token"]["server"]
    body = json.loads(_read(OFFICIAL_URL, {"X-AUTH-TOKEN": token, "Application-Sender": "luniistore_desktop"}))
    found: dict[str, dict] = {}
    for entry in (body.get("response") or {}).values():
        uuid = str(entry.get("uuid") or "").lower()
        locales = {
            code: title
            for code, info in (entry.get("localized_infos") or {}).items()
            if (title := str((info or {}).get("title") or "").strip())
        }
        title = str(entry.get("title") or "").strip() or next(iter(locales.values()), "")
        if uuid and title:
            found[uuid] = {"title": title, "locales": locales}
    return found


def _community() -> dict[str, dict]:
    """The list the Lunii.QT project keeps for stories no store sells."""
    found: dict[str, dict] = {}
    for entry in json.loads(_read(COMMUNITY_URL)).values():
        uuid = str(entry.get("uuid") or "").lower()
        title = str(entry.get("title") or "").strip()
        if uuid and title:
            found[uuid] = {"title": title}
    return found


FETCHERS = {"official": _official, "community": _community}


def refresh() -> dict[str, int]:
    """Both lists, merged into the cache. A store that cannot be reached leaves the entries
    it gave before, so a card is no less named after a run with no network."""
    names = load()
    counts = {}
    for source in SOURCES:
        try:
            found = FETCHERS[source]()
        except Exception as exc:
            log.warning("the %s story list could not be read: %s", source, exc)
            counts[source] = 0
            continue
        counts[source] = len(found)
        for uuid, entry in found.items():
            held = names.get(uuid) or {}
            merged = {**held, **entry}
            # A story the store sells stays the store's own even where the community list
            # is the one whose title is shown.
            merged["source"] = "official" if source == "official" else held.get("source") or source
            names[uuid] = merged
    # A run with no network answered nothing: leaving the cache out means the next start
    # asks again, rather than keeping an empty file that says the app is done.
    if any(counts.values()):
        _write(names)
    return counts


def _stale() -> bool:
    """Whether the copy held is older than AGE, or does not say when it was read."""
    try:
        written = datetime.fromisoformat(str(_saved().get("written") or ""))
    except ValueError:
        return True
    if written.tzinfo is None:
        written = written.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - written).total_seconds() > AGE


def ensure() -> dict[str, int] | None:
    """Fetch both lists when nothing is held, or what is held is older than AGE."""
    if cache_path().is_file() and not _stale():
        return None
    return refresh()


def _saved() -> dict:
    try:
        raw = json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load() -> dict[str, dict]:
    return {
        str(uuid).lower(): entry
        for uuid, entry in (_saved().get("names") or {}).items()
        if isinstance(entry, dict) and entry.get("title")
    }


def count() -> tuple[int, str]:
    """How many names the cache holds, and when it was last written."""
    return len(load()), str(_saved().get("written") or "")


def names(language: str | None = None) -> dict[str, str]:
    """uuid -> title, in the language asked for wherever a store has one for it."""
    wanted = LOCALES.get(language or "", ())
    out = {}
    for uuid, entry in load().items():
        locales = entry.get("locales") or {}
        for code in wanted:
            if code in locales:
                out[uuid] = locales[code]
                break
        else:
            out[uuid] = str(entry["title"])
    return out


def title(uuid: str, language: str | None = None) -> str:
    """The name one story has in the cache, or nothing when no store knows it."""
    return names(language).get(str(uuid).lower(), "")


def source(uuid: str) -> str:
    """Which list names this story: "official", "community", or nothing when neither has it."""
    return str((load().get(str(uuid).lower()) or {}).get("source") or "")


def _write(names: dict[str, dict]) -> None:
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    written = {"written": datetime.now(timezone.utc).isoformat(timespec="seconds"), "names": names}
    path.with_suffix(".json.new").write_text(json.dumps(written, ensure_ascii=False), encoding="utf-8")
    path.with_suffix(".json.new").replace(path)
