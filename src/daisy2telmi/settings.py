"""Saved options, shared by the command line and the window.

The file is small JSON in the platform's config folder so a GUI can remember a
language and a speech engine between runs; the command line reads it first and
lets flags override it.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from . import __version__
from .i18n import LANGUAGES
from .proc import NO_WINDOW, UTF8, system_env

log = logging.getLogger(__name__)

DEFAULTS: dict = {
    "captions": False,
    # Whether those sentence pictures are lettered in capitals.
    "captions_upper": False,
    "cut": "chapter",
    "cover_crop": "center",
    # The folder the last file list was left in, so the next one opens there.
    "last_dir": None,
    "language": "en",
    # Whether anyone ever picked the window's language. A language the app guessed for
    # itself is not a choice, so an unchosen one is guessed again at every launch.
    "language_chosen": False,
    # The language of the cards and the voice. Nothing saved means the book's own,
    # read off the pack; what is saved is what the user pinned over it.
    "speech_language": None,
    "announce": "title",
    "autoplay": False,
    # Where an autoplaying story waits for OK. Ignored when autoplay is off: such a
    # story waits at its chapters whatever was asked for here.
    "pause_after": "chapter",
    # How long a card that plays the part's own opening plays it for.
    "card_seconds": 3.5,
    "card_total": True,
    "card_word": True,
    "card_title": True,
    # Whether the part's name is lettered at twice the size of the card's opening words.
    "card_title_big": False,
    # Whether the cards carry their on-screen lettering at all. Off, a card is the
    # plain cover, and so is the preview that shows it.
    "card_osd": True,
    # Where the two lettered lines sit on the card: two of images.CARD_PLACES.
    "card_number_at": "top_right",
    "card_title_at": "top_left",
    "card_contrast": 1.0,
    "card_luminosity": 1.0,
    "card_negative": False,
    # What the cover models were last asked for. Empty means the tested defaults.
    "cover_params": {},
    # Whether the cover models redraw every picture a story pack carries, or only its
    # cover. A story built from a book has no picture per part, so this changes nothing
    # for one.
    "cover_scenes": False,
    # Whether the cover a story pack carries is used as that pack carries it: no crop,
    # no zoom, no contrast or luminosity, and no search for another picture.
    "cover_original": False,
    # Whether the sound a story pack carries for its cover is kept as it is.
    "cover_audio_original": False,
    # Whether anyone ever ticked the bar box. A settings file written by a version
    # that had its own default for it carries that default, not a choice, so an
    # unchosen box follows whatever the current default is.
    "frameless_chosen": False,
    "frameless": True,
    "format": "telmi",
    "tts": "piper",
    # Which version of each engine the app installed, written at install time.
    "tts_versions": {},
    "voice": None,
    "speed": "normal",
    "expression": "natural",
    "command": None,
    "python": None,
    "clip": None,
    "device": "auto",
    # The book's text is read with the cards' settings. Each one of these left empty
    # keeps the cards' own answer for it.
    "read_tts": None,
    "read_voice": None,
    "read_clip": None,
    "read_device": None,
    "read_speed": None,
    "read_expression": None,
    "input_dir": None,
    "output_dir": None,
    # The folder a card is mounted under, for a machine whose own mount folders the
    # app cannot walk. Only a folder carrying that card's own files is ever used.
    "flam_mount": None,
    "lunii_mount": None,
    "merlin_mount": None,
    # The folders each of the boxes above has been pointed at, most recent first, so a
    # folder is picked again instead of retyped. Keyed by the option it belongs to: the
    # folder the packs live in and the folder a card is mounted under are different
    # answers, and one box's history is no help in another.
    "folder_history": {},
}


# The Windows primary language of each language the app has words for.
_WINDOWS_LANGUAGES = {
    0x01: "ar",
    0x04: "zh",
    0x05: "nl",
    0x07: "de",
    0x09: "en",
    0x0A: "es",
    0x0C: "fr",
    0x0F: "it",
    0x16: "pt",
    0x1F: "tr",
}


def _apple_languages() -> str:
    try:
        return subprocess.run(
            ["defaults", "read", "-g", "AppleLanguages"],
            capture_output=True,
            creationflags=NO_WINDOW,
            env=system_env(),
            **UTF8,
        ).stdout
    except OSError:
        return ""


def _windows_language() -> str:
    """The language Windows shows its own interface in right now.

    `GetUserDefaultUILanguage` is the language the system was installed with, and a
    display language chosen afterwards leaves it where it was - a French Windows
    installed from an English disc still answers English. The preferred-language calls
    are the ones that follow what the user actually sees.
    """
    kernel32 = ctypes.windll.kernel32
    for name in ("GetUserPreferredUILanguage", "GetSystemPreferredUILanguage", "GetUserDefaultUILanguage"):
        call = getattr(kernel32, name, None)
        if call is None:
            continue
        primary = call() & 0x3F
        if primary:
            return _WINDOWS_LANGUAGES.get(primary, "en")
    return "en"


def _account_records() -> tuple[Path, ...]:
    """The record a Linux desktop writes the user's own choices into.

    GNOME's Region & Language panel changes the account and not the machine: a box
    installed from an English disc and switched to French leaves `/etc/default/locale`
    English, and the login reads French back out of this record. AccountsService names
    it after the user; the older spelling of its folder is kept beside it.
    """
    try:
        import pwd  # not a Windows module, and this is a Linux-only source

        name = pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return ()
    return (Path("/var/lib/AccountsService/users") / name, Path("/var/lib/accounts") / name)


def _locale_files() -> tuple[Path, ...]:
    """The Linux files a desktop language is written in, most personal first.

    `~/.config/user-dirs.locale` and `~/.config/plasma-localerc` are what the GNOME and
    KDE sessions wrote for this user, the account record what the user changed in their
    own settings, and `/etc/default/locale` and `/etc/locale.conf` what the installer
    wrote for the machine. Elsewhere none of them exists.
    """
    return (
        Path.home() / ".config" / "user-dirs.locale",
        Path.home() / ".config" / "plasma-localerc",
        *_account_records(),
        Path("/etc/default/locale"),
        Path("/etc/locale.conf"),
    )


def _locale_codes(text: str) -> list[str]:
    """The language codes a locale file names, as `LANG=fr_FR.UTF-8` or as a bare `fr_FR`."""
    codes = []
    for line in text.splitlines():
        line = line.strip().lower()
        if not line or line.startswith("#"):
            continue
        value = line.split("=", 1)[-1].strip() if "=" in line else line
        if re.fullmatch(r"[a-z][a-z](_[a-z][a-z])?([.@][^\s]+)?", value):
            codes.append(value[:2])
    return codes


def machine_language() -> tuple[str, str]:
    """The language the machine is set to, and the place it was read from.

    A window opened from a terminal sees LANG; one opened from the desktop does not, so
    each system is asked its own way. The files are the last resort, and the one that
    answers on a machine whose desktop was switched after it was installed.
    """
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        found = re.match(r"([a-z][a-z])", (os.environ.get(name) or "").lower())
        if found and found.group(1) in LANGUAGES:
            return found.group(1), name
    if sys.platform == "win32":
        return _windows_language(), "Windows"
    if sys.platform == "darwin":
        # Finder starts an app from launchd, which knows the user's language but
        # leaves it out of the environment.
        found = re.search(r'"([a-z][a-z])', _apple_languages().lower())
        if found and found.group(1) in LANGUAGES:
            return found.group(1), "AppleLanguages"
    for path in _locale_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for code in _locale_codes(text):
            if code in LANGUAGES:
                return code, str(path)
    return "en", ""


def system_language() -> str:
    """The language the machine itself is set to, when the app has words for it."""
    return machine_language()[0]


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "daisy2telmi"


def config_path() -> Path:
    return config_dir() / "config.json"


def data_dir() -> Path:
    """Where the big downloads go: a gigabyte of speech model does not belong in the config folder."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "daisy2telmi"


def speech_env(engine: str) -> Path:
    """The Python environment the app builds for one speech engine when asked to.

    Each engine gets its own: Chatterbox and Coqui want different torch versions,
    and one environment holding both spends the install arguing about it.
    """
    return data_dir() / engine


def speech_voices() -> Path:
    """Where the speech voices the app downloads live, next to the models."""
    return data_dir() / "voices"


def cover_env() -> Path:
    """The Python environment the app builds for the Lunii cover tools when asked to."""
    return data_dir() / "ombres"


def cover_models() -> Path:
    """The models the cover tools run on, kept out of the environment they run in."""
    return data_dir() / "ombres-models"


def cover_out() -> Path:
    """Where a cover the models drew is written, beside the pack it was drawn for."""
    return data_dir() / "covers"


def _chosen_against_machine(stored: dict) -> bool:
    """Whether the file records the machine language the saved language was picked against.

    A `language_chosen` written by a version that did not record it was a comparison with
    whatever the run had in its box, and every later save carried the flag on unanswered."""
    return stored.get("language_machine") in LANGUAGES


def load() -> dict:
    """The saved options, with the machine's own language where nothing was saved."""
    # Each run gets its own copy of each mapping: the ones in DEFAULTS are shared by
    # every load, and an install or an Advanced page writes into them.
    options = dict(
        DEFAULTS,
        language=system_language(),
        tts_versions=dict(DEFAULTS["tts_versions"]),
        cover_params=dict(DEFAULTS["cover_params"]),
        folder_history=dict(DEFAULTS["folder_history"]),
    )
    try:
        stored = json.loads(config_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return options
    except (OSError, ValueError) as exc:
        log.warning("ignoring unreadable %s: %s", config_path(), exc)
        return options
    if isinstance(stored, dict):
        options.update({key: value for key, value in stored.items() if key in DEFAULTS})
        if not options.get("frameless_chosen"):
            options["frameless"] = DEFAULTS["frameless"]
    if isinstance(stored, dict) and options["language_chosen"] and options["language"] == "en":
        if not _chosen_against_machine(stored):
            options["language_chosen"] = False
    if not options.get("language_chosen"):
        # A language this file only guessed - written on another machine, or on this one
        # before its own language was read - is not a choice, so the machine is asked again.
        options["language"] = system_language()
    return options


def save(options: dict) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {key: options.get(key, DEFAULTS[key]) for key in DEFAULTS}
    payload["written_by"] = __version__
    # Only a machine that actually answered gets recorded: one that left "en" because
    # nothing answered would mark an unanswered English as a choice.
    language, source = machine_language()
    if source:
        payload["language_machine"] = language
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


# How many folders one box keeps: enough to find the folder worked in last week, short
# enough that the list it is offered in stays readable.
FOLDER_CHOICES = 8


def folder_choices(options: dict, key: str) -> list[str]:
    """The folders one folder box has been pointed at, most recent first."""
    known = options.get("folder_history")
    used = known.get(key, []) if isinstance(known, dict) else []
    return [str(value) for value in used if isinstance(value, str)]


def remember_folder(options: dict, key: str, folder: str | Path | None) -> None:
    """Put one folder at the front of the list the box named by `key` offers again.

    The list belongs to one box: the folder the packs live in and the folder a story is
    written to are different answers, and a history of one is noise in the other.
    """
    if not folder:
        return
    known = [str(folder)]
    for past in folder_choices(options, key):
        if past not in known:
            known.append(past)
    history = options.get("folder_history")
    options["folder_history"] = dict(history if isinstance(history, dict) else {}, **{key: known[:FOLDER_CHOICES]})
