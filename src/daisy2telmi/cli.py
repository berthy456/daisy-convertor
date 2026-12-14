"""Command line entry point: daisy-convertor <daisy-pack> <output-folder>."""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from . import (
    __version__,
    audio,
    chapters,
    covers,
    daisy_writer,
    flam_device,
    flam_pk,
    images,
    lunii_device,
    merlin,
    merlin_device,
    ombres,
    playlist,
    settings,
    story_reader,
    tts,
    yoto_api,
    yoto_export,
)
from .chapters import ChapterError
from .detector import DaisyPackError, StoryPack, open_pack
from .extractor import CUT_LEVELS, extract
from .flam_device import FlamDeviceError
from .flam_pk import FlamError
from .i18n import LANGUAGES, language
from .lunii import LuniiError, write_studio_zip
from .lunii_device import LuniiDeviceError
from .lunii_pk import write_pack
from .merlin import MerlinError
from .merlin_device import MerlinDeviceError
from .telmi_builder import (
    ANNOUNCE_MODES,
    PAUSE_LEVELS,
    Announce,
    StoryError,
    build_story,
    card_language,
    part_title,
    story_dir_name,
    story_uuid,
    write_story_zip,
)
from .yoto_api import YotoApiError
from .yoto_export import YotoError

log = logging.getLogger(__name__)

# The players, and the archive each one imports. Telmi, the Flam and a commercial
# Lunii card carry colour; a plain Lunii screen has sixteen greys, so its cards are
# redrawn. The Merlin has no screen and no story graph: it takes a card of flat files.
# The mp3 pack and the DAISY pack have no story graph and no pictures either: one is
# for an ordinary audio player, the other for a DAISY player, which reads the book off
# its own table of contents. The Yoto export has no pictures either: its card is a link
# the player scans, and the story behind it lives on Yoto's servers. These four are the
# formats written without a card.
FORMATS = ("telmi", "lunii", "lunii-pk", "flam", "flam-pk", "merlin", "mp3", "daisy2", "daisy3", "yoto")
NO_CARDS = ("mp3", "daisy2", "daisy3", "yoto")
CARD_FORMATS = tuple(fmt for fmt in FORMATS if fmt not in NO_CARDS)
# The emulator walks a story graph. A Merlin export has none — its story is a flat
# folder of audio whose menu lives in `playlist.bin` — so it is left out of the player
# along with the four above, which have no graph either.
NO_GRAPH = (*NO_CARDS, "merlin")
# Keyed by the formats above, and by the players a story read back in was drawn for:
# "yoto" is both — the Yoto player is one of those, and the Yoto export is one of these.
PLAYER = {
    "telmi": "Telmi Sync",
    "lunii": "the Lunii",
    "lunii-pk": "a commercial Lunii card",
    "flam": "the Flam launcher",
    "flam-pk": "the Flam launcher",
    "merlin": "the Merlin story-teller",
    "yoto": "the Yoto player",
    "mp3": "an ordinary audio player",
    "daisy2": "a DAISY 2.02 player",
    "daisy3": "a DAISY 3 player",
}
# The two Lunii exports hold the same story; the archive and the pictures differ:
# STUdio's zip with grey cards, or the layout the card keeps with colour ones.
LUNII = ("lunii", "lunii-pk")
# The two Flam exports hold the same story too: the Telmi archive drawn at the Flam's
# sizes, or the `.plain.pk` the launcher reads off its own card.
FLAM = ("flam", "flam-pk")
# The machines the window asks for first, each with the archives it can be given. A
# machine with one archive is asked for alone: the second box only appears where there
# is a choice to make.
MACHINES = ("telmi", "lunii", "flam", "merlin", "mp3", "daisy")
MACHINE_FORMATS = {
    "telmi": ("telmi",),
    "lunii": LUNII,
    "flam": FLAM,
    "merlin": ("merlin",),
    "mp3": ("mp3",),
    "daisy": ("daisy2", "daisy3"),
}
MACHINE_OF = {fmt: machine for machine, archives in MACHINE_FORMATS.items() for fmt in archives}
# The formats whose screen is big enough to read a sentence on. A Lunii's is not, and
# a Merlin card has no screen at all.
CAPTION_FORMATS = ("telmi", "flam", "flam-pk")
# The three machines a story is written onto its own card, and the archive each one is
# written from: the two .pk layouts, and the flat card folder the Merlin export writes.
CARDS = {"flam": "Flam", "lunii": "Lunii", "merlin": "Merlin"}
CARD_PACKS = {"flam": "flam-pk", "lunii": "lunii-pk", "merlin": "merlin"}
CARD_MODULES = {"flam": flam_device, "lunii": lunii_device, "merlin": merlin_device}
# The files that say a mounted disk really is that card: the two keep their keys there,
# and the Merlin keeps its whole menu there.
CARD_MARKERS = {"flam": ".mdf", "lunii": ".md and story list", "merlin": "playlist.bin"}

# What a run says when the folder it would write already holds a story. The window reads
# these words to answer with its own short lines instead of repeating the log's whole one.
OVERWRITE = "a file of the same name already exists"


def _cover_param(word: str) -> tuple[str, float | bool]:
    """One `NAME=VALUE` of --cover-param, checked for a name the models know and a value
    they can be given."""
    name, sign, value = word.partition("=")
    name = name.strip()
    if not sign or (name not in ombres.PARAMS and name != ombres.PAINT):
        raise argparse.ArgumentTypeError(
            f"{word}: name one of {', '.join((*ombres.PARAMS, ombres.PAINT))} followed by = and its value"
        )
    if name == ombres.PAINT:
        if value.strip().lower() not in ("yes", "no", "true", "false"):
            raise argparse.ArgumentTypeError(f"{word}: {ombres.PAINT} is yes or no")
        return name, value.strip().lower() in ("yes", "true")
    try:
        return name, float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{word}: {value} is not a number") from None


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="daisy-convertor",
        description="Convert a DAISY or EPUB audio book pack into a Telmi story folder.",
    )
    parser.add_argument(
        "input", nargs="?", type=Path, help="path to a book or story pack (.zip, .epub, .pk or already extracted folder)"
    )
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        help="folder to create the story folder in; the story folder gets Telmi's "
        "`<category>_<age>_<title>_<uuid>` name unless this path already has it",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log every ffmpeg invocation")
    parser.add_argument("-f", "--force", action="store_true", help="write into the output folder even if it is not empty")
    parser.add_argument(
        "--cover",
        metavar="IMAGE",
        type=Path,
        help="draw every chapter card over this picture instead of the placeholder",
    )
    parser.add_argument(
        "--find-cover",
        action="store_true",
        help="ask Open Library, Google Books, Apple Books and the Open Library search, in that "
        "order, for the cover of the print book the pack names, and draw the cards over that "
        "instead of the placeholder",
    )
    parser.add_argument(
        "--cover-crop",
        choices=images.CROP_MODES,
        help="how the cover is cropped to fit the chosen player's screens: the middle "
        "(default), the top, or the bottom",
    )
    parser.add_argument(
        "--cover-zoom",
        type=float,
        default=1.0,
        metavar="FACTOR",
        help=f"scale the cover by FACTOR ({images.MIN_ZOOM} to {images.MAX_ZOOM}): 0 shows the whole "
        "cover with the frame's empty room filled by bands, 1 fills the frame, and more than 1 "
        "enlarges it past the frame so it can be moved sideways as well",
    )
    parser.add_argument(
        "--cover-focus",
        nargs=2,
        type=float,
        metavar=("X", "Y"),
        help="where the frame sits in the room the enlarged cover leaves around it, as two "
        "fractions of that room: 0.5 0.5 is the middle, 0 the left or top edge, 1 the right or "
        "bottom one; what the window's drag leaves, in place of --cover-crop",
    )
    parser.add_argument(
        "--cover-aspect",
        type=float,
        default=1.0,
        metavar="FACTOR",
        help=f"widen or narrow the picture against the frame by FACTOR ({images.MIN_ASPECT} to "
        f"{images.MAX_ASPECT}): 1 is the shape the fit chose, less than 1 leaves the frame's "
        "band at the sides, more than 1 pushes the picture past them. The window's Aspect "
        "ratio row steps it by one notch at a time",
    )
    parser.add_argument(
        "--ai-cover",
        action="store_true",
        help="redraw the cover with the shadow-and-light models before the cards are drawn: "
        "the cropped picture is what they are given, and the picture they answer with is what "
        "the cards are drawn over. Needs the cover tools, installed from the window's Options "
        "page, and --format lunii: the three tones on black are that export's own look",
    )
    parser.add_argument(
        "--cover-scenes",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="redraw every picture a story pack carries for its parts, not only its cover. "
        "Does nothing for a book converted from scratch: its cards all reuse the cover, which "
        "was just redrawn",
    )
    parser.add_argument(
        "--cover-original",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="keep the pictures a story pack carries as that pack carries them: no search "
        "for another picture, and nothing drawn over them. The crop, the zoom, the shape "
        "and the two greys still apply, to every picture of the pack. Only a story this "
        "tool wrote carries pictures of its own",
    )
    parser.add_argument(
        "--cover-audio-original",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="keep the sounds a story pack carries as it carries them: title.mp3 is the "
        "pack's own cover file copied, never re-spoken nor replaced by silence, and a "
        "chapter card the pack left unspeaking gets no sentence spoken for it",
    )
    parser.add_argument(
        "--cover-param",
        action="append",
        type=_cover_param,
        metavar="NAME=VALUE",
        help="one fine-tuning value of the cover models, as the window's Advanced page sets "
        "them; repeat it for each one. Names: %s, and %s=yes/no"
        % (", ".join(ombres.PARAMS), ombres.PAINT),
    )
    parser.add_argument(
        "--install-cover",
        action="store_true",
        help="instead of a pack, build the cover tools in the app's own folder - the pinned "
        "packages and the two models - and say which interpreter now holds them; the other "
        "options of this command are not used",
    )
    look = parser.add_argument_group("before converting")
    look.add_argument("--list", action="store_true", help="print the pack's chapters and stop")
    look.add_argument(
        "--cut",
        choices=CUT_LEVELS,
        help="where to cut the book: at its chapters (default), at every paragraph the pack "
        "marks, or at every sentence it synced",
    )
    look.add_argument(
        "--captions",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="give each part a picture of its own words, shown while its audio plays; "
        "needs --cut sentence, and a Telmi or a Flam screen (--no-captions for the card's "
        "own picture, as usual)",
    )
    look.add_argument(
        "--captions-uppercase",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="with --captions, letter those pictures in capitals: every word of the "
        "sentence in UPPERCASE (--no-captions-uppercase for the words as the book writes them)",
    )
    look.add_argument(
        "--preview",
        metavar="FOLDER",
        type=Path,
        help="write one MP3 per chapter into FOLDER and stop, so each chapter can be listened to",
    )
    look.add_argument(
        "--drop",
        metavar="CHAPTERS",
        help="leave these chapters out of the story, by the numbers --list prints: '2' or '2,4-6'",
    )

    speech = parser.add_argument_group("chapter card speech")
    speech.add_argument(
        "--announce",
        choices=ANNOUNCE_MODES,
        help="what each chapter card says: nothing, the number, the number and the total, "
        "the part's title (alone or with the number), 'chapter N', 'chapter N of M', the "
        "number and a prompt to continue, or 'snippet' to play the part's own opening instead",
    )
    speech.add_argument(
        "--card-seconds",
        type=float,
        default=None,
        help="how many seconds of the part a card plays: with --announce snippet, and with any --cut below chapter",
    )
    speech.add_argument(
        "--card-total",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="draw how many parts there are on each chapter card, as in '4/12' (--no-card-total for the number alone)",
    )
    speech.add_argument(
        "--card-word",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="write the word for the part beside its number on each chapter card, as in 'CHAPTER 4' "
        "(--no-card-word for the number alone)",
    )
    speech.add_argument(
        "--card-title",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="draw the part's own name on a second line of each chapter card, as in 'THE WOLF' "
        "(--no-card-title for the number alone)",
    )
    speech.add_argument(
        "--card-title-big",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="letter the part's name on a chapter card at twice the size of the card's opening words "
        "(--no-card-title-big for that size)",
    )
    speech.add_argument(
        "--card-osd",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="draw the on-screen lettering on the chapter cards at all "
        "(--no-card-osd for the plain cover, number included)",
    )
    speech.add_argument(
        "--card-number-at",
        choices=images.CARD_PLACES,
        default=None,
        help="where the card's number line is drawn: three bands down the card (top, centre, bottom) times "
        "three across it (left, centre, right)",
    )
    speech.add_argument(
        "--card-title-at",
        choices=images.CARD_PLACES,
        default=None,
        help="where the card's title line is drawn, in the same nine places",
    )
    speech.add_argument(
        "--card-negative",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="draw the black-and-white Lunii cards as a negative of the cover, light and dark swapped "
        "(--no-card-negative for the cover as it is)",
    )
    speech.add_argument(
        "--card-contrast",
        type=float,
        default=None,
        metavar="FACTOR",
        help="pull the cover's lights and shadows further apart on every card picture: 1 leaves them "
        "as they are, more than 1 separates them, less than 1 brings them together (0.5 to 2)",
    )
    speech.add_argument(
        "--card-luminosity",
        type=float,
        default=None,
        metavar="FACTOR",
        help="lift the whole cover up or bring it down on every card picture: 1 leaves it as it is, "
        "more than 1 brightens it, less than 1 darkens it (0.5 to 1.5)",
    )
    speech.add_argument(
        "--language",
        choices=sorted(LANGUAGES),
        help="language of the chapter cards and the voice that reads them; by default the book's own, "
        "read from the pack's metadata or from the words it carries",
    )
    speech.add_argument(
        "--autoplay",
        action="store_true",
        help="advance to the next part when the card's audio ends, instead of waiting for OK",
    )
    speech.add_argument(
        "--pause-after",
        choices=PAUSE_LEVELS,
        help="where an autoplaying story waits for OK: after each sentence, paragraph or chapter, "
        "or never for full autoplay; a story that does not autoplay waits at its chapters whatever "
        "is given here",
    )
    speech.add_argument(
        "--tts",
        choices=tts.ENGINES,
        help="speech engine for the cards: auto (the default) takes the lightest one found — "
        "Piper when it is installed and has a voice for the language, then espeak-ng, "
        "macOS say, Windows speech",
    )
    speech.add_argument(
        "--tts-voice",
        help="voice for the engine: a Piper voice name, a Coqui model, an espeak-ng or say voice",
    )
    speech.add_argument(
        "--tts-clip",
        help="a few seconds of someone speaking, for --tts chatterbox or --tts coqui to read with",
    )
    speech.add_argument(
        "--tts-speed",
        choices=tts.SPEEDS,
        help="how fast the cards are read; espeak-ng, Piper, say and Windows speech all take it",
    )
    speech.add_argument(
        "--tts-expression",
        choices=tts.EXPRESSIONS,
        help="how expressive Chatterbox is: natural keeps its own defaults, expressive reads with "
        "the tuning its README suggests for expressive speech",
    )
    speech.add_argument(
        "--read-tts",
        choices=tts.ENGINES,
        help="speech engine for the book's own text, where a pack carries none: a page of prose can be "
        "read by another engine than the one that says the card's few words",
    )
    speech.add_argument(
        "--read-voice",
        help="voice for the book's own text, where a pack carries none: a whole chapter is not read "
        "the way a card's few words are, so it often wants a different voice",
    )
    speech.add_argument(
        "--read-clip",
        help="reference clip the book's text is read with, for --tts chatterbox or --tts coqui",
    )
    speech.add_argument(
        "--read-device",
        choices=tts.DEVICES,
        help="what a neural engine runs on when it reads the book's own text",
    )
    speech.add_argument(
        "--read-speed",
        choices=tts.SPEEDS,
        help="how fast the book's own text is read",
    )
    speech.add_argument(
        "--read-expression",
        choices=tts.EXPRESSIONS,
        help="how expressive Chatterbox is when it reads the book's own text",
    )
    speech.add_argument(
        "--tts-python",
        help="interpreter the engine runs in, for a Python where its package was pip-installed",
    )
    speech.add_argument(
        "--tts-device",
        choices=tts.DEVICES,
        help="what a neural engine runs on: auto (default) takes the fastest device for "
        "Chatterbox and the CPU for Coqui, mps the Apple GPU, cuda an Nvidia one",
    )
    speech.add_argument(
        "--tts-command",
        help="command template for --tts command, using {text}, {out} and {lang}; "
        "for example 'my-tts {text} {out}' with any Chatterbox-style model behind it",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        help="which player the story is written for: Telmi (default), a Lunii, whose "
        "cards are redrawn in its sixteen greys, a commercial Lunii .pk, the same "
        "story in the layout the card itself keeps, a Flam, whose pictures are drawn "
        "at its screen sizes in the Telmi archive, a Flam .pk: the same story in the "
        ".plain.pk the Flam launcher reads off its own card, a Merlin story-teller "
        "(beta), whose card holds flat files and a playlist.bin, an mp3 playlist "
        "pack: one mp3 per chapter, a spoken chapter name before each, the book's "
        "text and four playlists, a DAISY 2.02 pack: ncc.html, one .smil and one "
        ".mp3 per chapter, or a DAISY 3 pack: a package document, an outline, the "
        "book's text as a DTBook, and one .smil and one .mp3 per chapter, for a "
        "DAISY player, or a Yoto export: the card's own JSON beside one mp3 per "
        "chapter, which is what --send-yoto puts on a Yoto card",
    )
    parser.add_argument(
        "--merlin-merge",
        metavar="PLAYLIST",
        type=Path,
        help="with --format merlin, add the story to this playlist.bin read off the card "
        "instead of writing one holding only the story",
    )
    parser.add_argument(
        "--send-yoto",
        metavar="CLIENT_ID",
        nargs="?",
        const="",
        help="with --format yoto, put the export on Yoto's servers instead of leaving it on "
        "disk: CLIENT_ID is the id of a Public client made at dashboard.yoto.dev, with the "
        "content scopes and offline_access on it. The first run prints a code to type into "
        "the browser, and the sign-in is kept in the data folder for the runs after it",
    )
    parser.add_argument(
        "--yoto-card",
        metavar="CARD_ID",
        help="with --send-yoto, write the story onto this card instead of making a new one",
    )
    parser.add_argument(
        "--install-flam",
        metavar="MOUNT",
        help="with --format flam-pk, write the story onto the Flam mounted at MOUNT, or at "
        "the card found (or mounted, on Linux) when MOUNT is `auto`: its folder goes in "
        "str/, its uuid joins etc/library/list and the firmware's usr/0/library.cache is "
        "dropped so the story shows in the menu",
    )
    parser.add_argument(
        "--backup-flam",
        metavar=("MOUNT", "DEST"),
        nargs=2,
        help="instead of a pack, copy every story on the Flam mounted at MOUNT (or found, "
        "or mounted, on Linux, when MOUNT is `auto`) into DEST, one .plain.pk each: the "
        "card's own keys open its scripts, and its `key` — the card's serial written out, "
        "the only thing tying a story to the machine it was written on — is left out, so "
        "any Flam can take the pack back",
    )
    parser.add_argument(
        "--dump-flam",
        metavar=("MOUNT", "DEST"),
        nargs=2,
        help="instead of a pack, copy every story on the Flam mounted at MOUNT (or found, "
        "or mounted, on Linux, when MOUNT is `auto`) into DEST, one .store.zip each: the "
        "story deciphered but left as the card holds it, so a story the store sold keeps "
        "its own main.lua and its script/*.lua, which --backup-flam replaces with a pack "
        "of ours. For looking at how a store story is built, not for putting it back",
    )
    parser.add_argument(
        "--install-lunii",
        metavar="MOUNT",
        help="with --format lunii-pk, write the story onto the Lunii mounted at MOUNT, or at "
        "the card found (or mounted, on Linux) when MOUNT is `auto`: its ciphered folder "
        "goes in .content/, its uuid joins .pi, and bt is cut from the ciphered ri with "
        "the key the card's .md carries, so the story shows in the menu",
    )
    parser.add_argument(
        "--backup-lunii",
        metavar=("MOUNT", "DEST"),
        nargs=2,
        help="instead of a pack, copy every story on the Lunii mounted at MOUNT (or found, "
        "or mounted, on Linux, when MOUNT is `auto`) into DEST, one .plain.pk each: each "
        "file is deciphered with the key every Lunii shares, and the card's own bt — cut "
        "with the key this card alone has — is left out, so any Lunii can take the pack back",
    )
    parser.add_argument(
        "--install-merlin",
        metavar="MOUNT",
        help="with --format merlin, write the story onto the Merlin card mounted at MOUNT, or at "
        "the card found (or mounted, on Linux) when MOUNT is `auto`: its files go at the card's "
        "root and its records join the card's own playlist.bin, under the card's own story, so "
        "the story shows in the menu",
    )
    parser.add_argument(
        "--jobs",
        metavar="FILE",
        type=Path,
        help="instead of a pack, run the jobs the window's Jobs list wrote to FILE, one after "
        "the other, each with the settings it was kept with; the other options of this "
        "command are not used",
    )
    parser.add_argument(
        "--flam-mounts",
        action="store_true",
        help="instead of a pack, list each folder this machine has a disk mounted under and say "
        "whether a Flam's .mdf sits at its root; the other options of this command are not used",
    )
    parser.add_argument(
        "--lunii-mounts",
        action="store_true",
        help="instead of a pack, list each folder this machine has a disk mounted under and say "
        "whether a Lunii's .md and story list sit at its root; the other options of this "
        "command are not used",
    )
    parser.add_argument(
        "--merlin-mounts",
        action="store_true",
        help="instead of a pack, list each folder this machine has a disk mounted under and say "
        "whether a Merlin card's playlist.bin sits at its root; the other options of this "
        "command are not used",
    )
    parser.add_argument("--version", action="version", version=f"daisy-convertor {__version__}")
    args = parser.parse_args(argv)
    named = [name for name in CARDS if getattr(args, f"install_{name}") is not None]
    if len(named) > 1:
        parser.error(
            " and ".join(f"--install-{name}" for name in named) + " name different cards: pass one"
        )
    backed = [name for name in CARDS if getattr(args, f"backup_{name}", None) is not None]
    if len(backed) > 1:
        parser.error(
            " and ".join(f"--backup-{name}" for name in backed) + " name different cards: pass one"
        )
    cards = args.flam_mounts or args.lunii_mounts or args.merlin_mounts
    standalone = (
        cards
        or args.install_cover
        or args.dump_flam is not None
        or any(getattr(args, f"backup_{name}", None) for name in CARDS)
    )
    if args.input is None and args.jobs is None and not standalone:
        parser.error(
            "name a pack to convert, a --jobs file to run, or ask for --flam-mounts, "
            "--lunii-mounts, --merlin-mounts, --backup-flam, --backup-lunii, --dump-flam "
            "or --install-cover"
        )
    if args.jobs is None and args.output is None and not (args.list or args.preview or standalone):
        parser.error(
            "an output folder is required unless --list, --preview, --install-cover, "
            "--flam-mounts, --lunii-mounts or --merlin-mounts is given"
        )
    return args


def announce_options(args: argparse.Namespace) -> Announce:
    """Saved settings, overridden by whatever was passed on the command line."""
    saved = settings.load()
    chosen = args.language or saved["speech_language"]
    osd = args.card_osd
    if osd is None:
        # A number stamped over a cover the run was asked to keep as the pack carries it
        # would undo the keeping, so keeping the cover switches the lettering off too.
        osd = False if cover_original(args) else saved["card_osd"]
    return Announce(
        mode=args.announce or saved["announce"],
        seconds=saved["card_seconds"] if args.card_seconds is None else args.card_seconds,
        language=chosen or saved["language"],
        auto_language=chosen is None,
        autoplay=bool(args.autoplay or saved["autoplay"]),
        pause_after=args.pause_after or saved["pause_after"],
        show_total=saved["card_total"] if args.card_total is None else args.card_total,
        show_word=saved["card_word"] if args.card_word is None else args.card_word,
        show_title=saved["card_title"] if args.card_title is None else args.card_title,
        title_big=saved["card_title_big"] if args.card_title_big is None else args.card_title_big,
        show_osd=osd,
        number_at=args.card_number_at or saved["card_number_at"],
        title_at=args.card_title_at or saved["card_title_at"],
        engine=args.tts or saved["tts"],
        voice=args.tts_voice or saved["voice"],
        command=args.tts_command or saved["command"],
        python=args.tts_python or saved["python"],
        clip=args.tts_clip or saved["clip"],
        device=args.tts_device or saved["device"],
        speed=args.tts_speed or saved["speed"],
        expression=args.tts_expression or saved["expression"],
        read_engine=args.read_tts or saved["read_tts"],
        read_voice=args.read_voice or saved["read_voice"],
        read_clip=args.read_clip or saved["read_clip"],
        read_device=args.read_device or saved["read_device"],
        read_speed=args.read_speed or saved["read_speed"],
        read_expression=args.read_expression or saved["read_expression"],
        contrast=saved["card_contrast"] if args.card_contrast is None else args.card_contrast,
        luminosity=saved["card_luminosity"] if args.card_luminosity is None else args.card_luminosity,
    )


def cut_level(args: argparse.Namespace) -> str:
    """Saved cut level, overridden by --cut."""
    return args.cut or settings.load()["cut"]


def captions(args: argparse.Namespace) -> bool:
    """Saved sentence-picture choice, overridden by --captions or --no-captions."""
    return settings.load()["captions"] if args.captions is None else args.captions


def captions_upper(args: argparse.Namespace) -> bool:
    """Saved capital-lettering choice, overridden by --captions-uppercase or its --no- form."""
    return settings.load()["captions_upper"] if args.captions_uppercase is None else args.captions_uppercase


def cover_crop(args: argparse.Namespace) -> str:
    """Saved crop choice, overridden by --cover-crop."""
    return args.cover_crop or settings.load()["cover_crop"]


def cover_scenes(args: argparse.Namespace) -> bool:
    """Saved redraw-every-picture choice, overridden by --cover-scenes or --no-cover-scenes."""
    return settings.load()["cover_scenes"] if args.cover_scenes is None else args.cover_scenes


def cover_original(args: argparse.Namespace) -> bool:
    """Saved keep-the-cover choice, overridden by --cover-original or --no-cover-original."""
    return settings.load()["cover_original"] if args.cover_original is None else args.cover_original


def cover_audio_original(args: argparse.Namespace) -> bool:
    """Saved keep-the-cover-sound choice, overridden by --cover-audio-original or its --no- form."""
    return (
        settings.load()["cover_audio_original"]
        if args.cover_audio_original is None
        else args.cover_audio_original
    )


def cover_params(args: argparse.Namespace) -> dict:
    """Saved cover values, with each --cover-param NAME=VALUE set over them."""
    values = dict(settings.load()["cover_params"])
    for name, value in args.cover_param or ():
        values[name] = value
    return values


def card_negative(args: argparse.Namespace) -> bool:
    """Saved negative choice, overridden by --card-negative."""
    return settings.load()["card_negative"] if args.card_negative is None else args.card_negative


def output_format(args: argparse.Namespace) -> str:
    """Saved player choice, overridden by --format."""
    return args.format or settings.load()["format"]


def inspect(
    input_path: Path,
    preview_dir: Path | None = None,
    drop: str | None = None,
    cut: str = "chapter",
) -> int:
    """Print what each cut level gives, then the parts at the chosen one."""
    try:
        with open_pack(input_path) as pack:
            log.info("pack root: %s", pack.root)
            if isinstance(pack, StoryPack):
                log.info("already a story: it was written for %s", PLAYER[story_reader.player_of(pack)])
            books = {level: extract(pack, level) for level in CUT_LEVELS}
            book = books[cut]
            if not book.chapters:
                log.error("no chapter with audio or text found in %s", input_path)
                return 2
            log.info("%s: %d part(s) at the %s level", book.title, len(book.chapters), cut)
            for row in chapters.describe_levels(books):
                log.info(
                    " %s %-9s %4d part(s), %s each%s",
                    "*" if row.level == cut else " ",
                    row.level,
                    row.parts,
                    chapters.format_seconds(row.each),
                    "" if row.labelled else "  (no synced text to label the cards)",
                )
            if drop:
                book = chapters.drop_chapters(book, chapters.parse_selection(drop))
            rows = chapters.describe(book)
            for row in rows:
                log.info(
                    "  %2d  %s  %s  %d clip(s)%s",
                    row.number,
                    chapters.format_seconds(row.seconds),
                    row.title,
                    row.clips,
                    f"  {row.text[:36]}" if row.text else "",
                )
            if preview_dir is None:
                log.info("to listen to one: --preview FOLDER")
            else:
                audio.require_ffmpeg()
                for row, chapter in zip(rows, book.chapters):
                    log.info("  %s", chapters.render_preview(row, chapter, preview_dir))
    except ChapterError as exc:
        log.error("%s", exc)
        return 2
    except (DaisyPackError, audio.AudioError) as exc:
        log.error("%s", exc)
        return 1
    return 0


def speech(announce: Announce | None) -> Announce | None:
    """The engine this run's cards get, falling back when it is not installed.

    The neural engines are packages the user's own Python installs, not parts of
    the app. A machine that does not have one keeps its own voice rather than
    losing the story over a card.
    """
    if announce is None or announce.engine not in tts.PACKAGES:
        return announce
    if tts.available(announce.engine, announce.python):
        return announce
    log.warning(
        "%s is not installed in %s: the machine's own voice will read the cards "
        "(pip install %s there, or pass --tts auto)",
        tts.LABELS[announce.engine],
        announce.python or "your Python",
        tts.PACKAGES[announce.engine],
    )
    return replace(announce, engine=tts.AUTO)


def _unfinished(target: Path | None) -> None:
    """What a failed run left in the output folder, before the next run refuses it."""
    if target is not None and target.is_dir():
        log.error(
            "%s: %s holds an unfinished story. Overwrite it to write the story again",
            OVERWRITE,
            target,
        )


def _quoted(word: object) -> str:
    """One word of a command line: quoted only when a space would cut it in two."""
    text = str(word)
    return f'"{text}"' if " " in text else text


def _factor(value: float) -> str:
    """A factor written as short as it reads: 1.2, not 1.2000000000000002."""
    return f"{round(value, 3):g}"


def command_line(
    input_path: Path,
    output_dir: Path,
    *,
    force: bool = False,
    announce: Announce | None = None,
    cover: Path | None = None,
    find_cover: bool = False,
    drop: str | None = None,
    cut: str = "chapter",
    fmt: str = "telmi",
    crop: str = "center",
    zoom: float = 1.0,
    focus: tuple[float, float] | None = None,
    aspect: float = 1.0,
    merge: Path | None = None,
    negative: bool = False,
    captions: bool = False,
    captions_upper: bool = False,
    install: Path | None = None,
    install_on: str = "flam",
    cover_scenes: bool = False,
    cover_original: bool = False,
    cover_audio_original: bool = False,
) -> list[str]:
    """The command line that runs this same conversion.

    Only what differs from the converter's own defaults is written out: the words stay
    short enough to read in the window's journal, and a run that changed nothing is the
    two paths and nothing else.
    """
    words = ["daisy-convertor", _quoted(input_path), _quoted(output_dir)]
    if force:
        words.append("--force")
    if cover is not None:
        words += ["--cover", _quoted(cover)]
    if find_cover:
        words.append("--find-cover")
    if crop != "center":
        words += ["--cover-crop", crop]
    if zoom != 1.0:
        words += ["--cover-zoom", _factor(zoom)]
    if focus is not None:
        words += ["--cover-focus", _factor(focus[0]), _factor(focus[1])]
    if aspect != 1.0:
        words += ["--cover-aspect", _factor(aspect)]
    if cut != "chapter":
        words += ["--cut", cut]
    if captions:
        words.append("--captions")
        if captions_upper:
            words.append("--captions-uppercase")
    if drop:
        words += ["--drop", drop]
    if negative:
        words.append("--card-negative")
    if cover_scenes:
        words.append("--cover-scenes")
    if cover_original:
        words.append("--cover-original")
    if cover_audio_original:
        words.append("--cover-audio-original")
    if merge is not None:
        words += ["--merlin-merge", _quoted(merge)]
    if fmt != "telmi":
        words += ["--format", fmt]
    if install is not None:
        words += [f"--install-{install_on}", _quoted(install)]
    if announce is not None:
        words += _announce_flags(announce)
    return words


def _announce_flags(got: Announce) -> list[str]:
    """The card and voice settings that are not what the converter would do anyway."""
    plain = Announce()
    words: list[str] = []
    if got.mode != plain.mode:
        words += ["--announce", got.mode]
    if got.seconds != plain.seconds:
        words += ["--card-seconds", _factor(got.seconds)]
    if not got.auto_language and got.language != plain.language:
        words += ["--language", got.language]
    if got.autoplay:
        words.append("--autoplay")
    if got.pause_after != plain.pause_after:
        words += ["--pause-after", got.pause_after]
    for flag, value, default in (
        ("card-total", got.show_total, plain.show_total),
        ("card-word", got.show_word, plain.show_word),
        ("card-title", got.show_title, plain.show_title),
        ("card-title-big", got.title_big, plain.title_big),
        ("card-osd", got.show_osd, plain.show_osd),
    ):
        if value != default:
            words.append(f"--{flag}" if value else f"--no-{flag}")
    if got.number_at != plain.number_at:
        words += ["--card-number-at", got.number_at]
    if got.title_at != plain.title_at:
        words += ["--card-title-at", got.title_at]
    if got.contrast != plain.contrast:
        words += ["--card-contrast", _factor(got.contrast)]
    if got.luminosity != plain.luminosity:
        words += ["--card-luminosity", _factor(got.luminosity)]
    if got.engine != plain.engine:
        words += ["--tts", got.engine]
    for flag, value, default in (
        ("--tts-voice", got.voice, None),
        ("--tts-clip", got.clip, None),
        ("--tts-python", got.python, None),
        ("--tts-command", got.command, None),
        ("--tts-speed", got.speed, plain.speed),
        ("--tts-expression", got.expression, plain.expression),
        ("--tts-device", got.device, plain.device),
        ("--read-tts", got.read_engine, None),
        ("--read-voice", got.read_voice, None),
        ("--read-clip", got.read_clip, None),
        ("--read-device", got.read_device, None),
        ("--read-speed", got.read_speed, None),
        ("--read-expression", got.read_expression, None),
    ):
        if value != default:
            words += [flag, _quoted(value)]
    return words


def convert(
    input_path: Path,
    output_dir: Path,
    force: bool = False,
    announce: Announce | None = None,
    cover: Path | None = None,
    drop: str | None = None,
    cut: str = "chapter",
    fmt: str = "telmi",
    crop: str = "center",
    find_cover: bool = False,
    zoom: float = 1.0,
    focus: tuple[float, float] | None = None,
    aspect: float = 1.0,
    merge: Path | None = None,
    send_yoto: str | None = None,
    yoto_card: str | None = None,
    negative: bool = False,
    captions: bool = False,
    captions_upper: bool = False,
    install: Path | None = None,
    install_on: str = "flam",
    ai_cover: bool = False,
    cover_params: dict | None = None,
    cover_scenes: bool = False,
    cover_original: bool = False,
    cover_audio_original: bool = False,
) -> int:
    """Convert one pack. Logs through this module's logger so a GUI can follow along."""
    announce = speech(announce)
    target: Path | None = None
    try:
        audio.require_ffmpeg()
        if cover is not None and not cover.is_file():
            log.error("no such cover image: %s", cover)
            return 2
        if cover_original and cover is not None:
            log.error(
                "--cover-original keeps the cover the pack carries; --cover names another "
                "one. Ask for one of them"
            )
            return 2
        if cover_original and ai_cover:
            log.error(
                "--cover-original keeps the cover as the pack carries it; --ai-cover redraws "
                "it. Ask for one of them"
            )
            return 2
        if cover_original and find_cover:
            log.error(
                "--cover-original keeps the cover the pack carries; --find-cover looks for "
                "another one. Ask for one of them"
            )
            return 2
        if cover_original and cover_scenes:
            log.error(
                "--cover-original keeps the pictures the pack carries; --cover-scenes redraws "
                "them. Ask for one of them"
            )
            return 2
        if ai_cover and fmt != "lunii":
            log.error(
                "the shadow-and-light cover is the grey Lunii card's own look: pass --ai-cover "
                "with --format lunii"
            )
            return 2
        if install is not None and fmt != CARD_PACKS[install_on]:
            log.error(
                "only the %s export is written onto the card itself: pass --format %s "
                "with --install-%s",
                CARDS[install_on],
                CARD_PACKS[install_on],
                install_on,
            )
            return 2
        if send_yoto is not None and fmt != "yoto":
            log.error(
                "--send-yoto sends the Yoto export to Yoto's servers: pass it with --format yoto"
            )
            return 2
        if captions and fmt not in CAPTION_FORMATS:
            log.error(
                "the sentence pictures are drawn for a Telmi or a Flam screen: a Lunii's is too "
                "small to read a sentence on and a Merlin card has none"
            )
            return 2
        if captions and cut != "sentence":
            # One picture per sentence is only worth drawing when each part is one sentence.
            log.info("the sentence pictures need one sentence per part: cutting at sentences instead")
            cut = "sentence"
        # The looked-up cover has to outlive the lookup: the cards are drawn below.
        with open_pack(input_path) as pack, tempfile.TemporaryDirectory(prefix="daisy-convertor-cover-") as scratch:
            log.info("pack root: %s", pack.root)
            if isinstance(pack, StoryPack):
                log.info("already a story: it was written for %s", PLAYER[story_reader.player_of(pack)])
            book = extract(pack, cut)
            if not book.chapters:
                log.error("no chapter with audio or text found in %s", input_path)
                return 2
            log.info(
                "found %d part(s) at the %s level: %s",
                len(book.chapters),
                cut,
                ", ".join(c.title for c in book.chapters),
            )
            code, source = card_language(announce, book)
            if announce is not None:
                announce = replace(announce, language=code)
            log.info("the cards will be written and spoken in %s: %s", language(code).name, source)
            story = pack if isinstance(pack, StoryPack) else None
            # A pack that ships the print book's cover as one of its own files needs
            # no lookup at all. A story pack is not one of those: its pictures are the
            # cards, and each part keeps the one its own card carries.
            shipped: Path | None = None
            if cover is None and story is None:
                shipped = cover = covers.in_pack(pack.root)
                if cover is not None:
                    log.info("cover: the pack's own %s", cover.name)
            if cover is None and find_cover:
                cover = covers.find(book, Path(scratch) / "cover.jpg")
            # Nothing was asked for in the user's place: the story's own cards were
            # drawn over its own pictures, so each part keeps the one it carries.
            carried = story is not None and cover is None
            # The cover the pack carries itself - a story's own, or the print cover it
            # ships among its files - fills the screen it is drawn onto. A cover named
            # in the user's place, or brought back by a search, keeps the frame's crop.
            own_front = carried or shipped is not None
            if carried:
                # The cover the story's own graph names outranks one a reader guessed from
                # the file names in its folder: it is the picture the story shows on screen.
                cover = book.cover or story.cover
                if cover is not None:
                    log.info("cover: the story's own %s", cover.name)
            if cover_original and cover is None:
                # A pack written before this tool drew covers, or one whose cover was never
                # drawn, has nothing to keep: the conversion goes on with a plain card.
                log.warning(
                    "--cover-original keeps the cover the pack carries: %s carries none of its "
                    "own, so the cover is drawn on a plain background",
                    input_path.name,
                )
            elif cover_original:
                log.info("cover: the picture the pack carries, filled onto this player's screen")
            if drop:
                book = chapters.drop_chapters(book, chapters.parse_selection(drop))
                log.info("dropped %s: converting %d chapter(s)", drop, len(book.chapters))
            for chapter in book.chapters:
                log.debug("  %s -> %s", chapter.title, [str(s.src.name) for s in chapter.segments])
            # A player shows the folder's name, so the packs without cards are named
            # after the book; the story formats keep Telmi's `<category>_<age>_<title>_<uuid>`.
            # A story folder already named after its story keeps that name, so re-converting
            # one lands where the player already lists it.
            story_id = story_uuid(book)
            # The pack's own folder, not the archive named after it: the zip this tool
            # writes carries a format tag that is not part of the book's name. An archive
            # holding its files at the root has no folder, so its name is all there is.
            own = pack.folder or input_path.stem
            name = (
                playlist.safe_name(book.title)
                if fmt in NO_CARDS
                else (own if own.endswith(story_id) else story_dir_name(book.title, story_id, fallback=own))
            )
            target = output_dir if output_dir.name == name else output_dir / name
            if target.exists() and any(target.iterdir()) and not force:
                log.error(
                    "%s: %s holds a story, so nothing was written. "
                    "Tick the overwrite box, or pass --force, to replace it.",
                    OVERWRITE,
                    target,
                )
                return 2
            target.mkdir(parents=True, exist_ok=True)
            view = images.crop_view(crop, zoom, focus, aspect)
            # The redrawn pictures are inputs to this run, not part of the story folder,
            # so they live in the same scratch folder the looked-up cover is kept in.
            work = Path(scratch)
            if ai_cover:
                if cover is None:
                    log.error("the cover models have nothing to redraw: pass --cover, or --find-cover")
                    return 2
                # The models are handed the cropped picture, never the whole cover: the
                # crop and the zoom are what the user chose, and nothing downstream redoes them.
                images.crop_picture(
                    cover,
                    work / "cropped.png",
                    ombres.source_size(),
                    crop,
                    zoom,
                    focus,
                    announce.contrast,
                    announce.luminosity,
                    aspect,
                )
                cover = ombres.make_cover(work / "cropped.png", ombres.drawn(cover), cover_params)
                log.info("cover: redrawn by the %s models as %s", ombres.LABEL, cover.name)
            if cover_scenes:
                book = ombres.restyle(book, work, cover_params)
            pictures = [chapter.image for chapter in book.chapters] if carried else []
            card_pictures = [chapter.card_image for chapter in book.chapters] if carried else []
            # The screen the story drew its own pictures for: one smaller than ours is
            # drawn here at the size the story drew it, not at the size its file happens to be.
            own_screen = images.SCREENS.get(story_reader.player_of(pack), (None, None))[0] if story is not None else None
            report = None
            if fmt == "mp3":
                # No cards, no story graph: the pack is the chapters themselves.
                written = playlist.export(book, announce, target, input_path, pack.root)
                archive = shutil.make_archive(
                    str(target.parent / f"{target.name}-mp3"), "zip", target.parent, base_dir=target.name
                )
                log.info("wrote %d file(s) to %s", len(written), target)
            elif fmt == "yoto":
                # No cards and no pictures either: a Yoto card is a link, and this is the
                # export its servers keep the story in.
                written = yoto_export.export(book, target, cover=cover, announce=announce)
                archive = shutil.make_archive(
                    str(target.parent / f"{target.name}-yoto"), "zip", target.parent, base_dir=target.name
                )
                log.info("wrote %d file(s) to %s", len(written), target)
            elif fmt in ("daisy2", "daisy3"):
                # No cards, no story graph either: the pack is the book itself, in the
                # layout a DAISY player reads off its own table of contents.
                write = daisy_writer.export3 if fmt == "daisy3" else daisy_writer.export
                written = write(book, target, announce)
                archive = shutil.make_archive(
                    str(target.parent / f"{target.name}-{fmt}"), "zip", target.parent, base_dir=target.name
                )
                log.info("wrote %d file(s) to %s", len(written), target)
            else:
                # The Merlin has no story graph to write: its card is made from the
                # Telmi story, so that one is built at Telmi's sizes first.
                player = "telmi" if fmt == "merlin" else fmt
                if fmt == "lunii":
                    # The greys cannot be recovered from the colour cards: their ground
                    # is dark and the Lunii wants the other way round. Draw a second
                    # set in a scratch folder and build the archive from those.
                    with tempfile.TemporaryDirectory(prefix="daisy-convertor-lunii-") as scratch:
                        grey = Path(scratch)
                        report = build_story(
                            book,
                            target,
                            announce,
                            cover,
                            cut,
                            crop,
                            grey,
                            player=fmt,
                            view=view,
                            negative=negative,
                            pictures=pictures,
                            card_pictures=card_pictures,
                            keep_cover_audio=cover_audio_original,
                            own_pictures=own_front,
                            own_screen=own_screen,
                        )
                        archive = write_studio_zip(target, image_dir=grey)
                else:
                    # The `.pk` is the commercial layout: its pictures keep their own
                    # sixteen colours, so they are drawn from the colour cards as they are.
                    report = build_story(
                        book,
                        target,
                        announce,
                        cover,
                        cut,
                        crop,
                        player=player,
                        view=view,
                        captions=captions,
                        captions_upper=captions_upper,
                        pictures=pictures,
                        card_pictures=card_pictures,
                        keep_cover_audio=cover_audio_original,
                        own_pictures=own_front,
                        own_screen=own_screen,
                    )
                    if fmt == "lunii-pk":
                        archive = write_pack(target)
                    elif fmt == "flam-pk":
                        archive = flam_pk.write_pack(target)
                    elif fmt == "merlin":
                        log.warning(
                            "the Merlin export is beta: its card format is undocumented, "
                            "so nothing here has been read back off a real device"
                        )
                        card = target.parent / f"{target.name}-merlin"
                        names = merlin.export(target, card, [part_title(c.title, announce.language) for c in book.chapters], merge)
                        archive = shutil.make_archive(str(card), "zip", card)
                        log.info("wrote %d card file(s) and a %s to %s", len(names), merlin.PLAYLIST, card)
                    else:
                        archive = write_story_zip(target, target.parent, fmt)
            if install is not None:
                if install_on == "lunii":
                    device = lunii_device.read_md(install / lunii_device.MD_FILE)
                    log.info(
                        "Lunii at %s: v%d, firmware %s, serial %s",
                        install,
                        device.version,
                        device.firmware,
                        device.snu,
                    )
                    written = lunii_device.install(archive, device, install)
                elif install_on == "flam":
                    device = flam_device.read_mdf(install / flam_device.MDF_FILE)
                    log.info("Flam at %s: firmware %s, serial %s", install, device.firmware, device.serial_text)
                    written = flam_device.install(archive, device, install)
                else:
                    device = merlin_device.read_card(install)
                    log.info("Merlin at %s: %d record(s) on the card", install, device.records)
                    written = merlin_device.install(archive, device, install)
                log.info("installed on the card: %s", written)
            if send_yoto is not None:
                card_id = yoto_api.send(target, client_id=send_yoto, card_id=yoto_card)
                log.info(
                    "on Yoto as %s: the Yoto app lists it, and its playlist's `Link to a "
                    "card` puts it on a MYO card",
                    card_id,
                )
    except ChapterError as exc:
        log.error("%s", exc)
        return 2
    except (
        DaisyPackError,
        StoryError,
        images.ImageError,
        audio.AudioError,
        MerlinError,
        YotoError,
        ombres.CoverError,
    ) as exc:
        log.error("%s", exc)
        _unfinished(target)
        return 1
    except LuniiError as exc:
        log.error("the Telmi story is written, but the Lunii one is not: %s", exc)
        return 1
    except FlamError as exc:
        log.error("the story folder is written, but the Flam .pk is not: %s", exc)
        return 1
    except (FlamDeviceError, LuniiDeviceError, MerlinDeviceError) as exc:
        log.error(
            "the %s archive is written, but nothing was written on the card: %s", CARDS[install_on], exc
        )
        return 1
    except YotoApiError as exc:
        log.error("the Yoto export is on disk, but it did not reach Yoto's servers: %s", exc)
        return 1
    except OSError as exc:
        # A file the machine would not give up — read-only, open in another program, a
        # full disk — is an overwrite that failed, and the log has to say that plainly.
        log.error("%s: %s", type(exc).__name__, exc)
        if target is not None and str(exc.filename or "").startswith(str(target)):
            log.error("nothing was written: %s could not be overwritten", target)
        _unfinished(target)
        return 1
    except Exception as exc:
        # A converter bug has to reach the log frame like any other failure: a
        # worker thread that dies quietly leaves the progress bar turning forever.
        log.error("%s: %s", type(exc).__name__, exc)
        _unfinished(target)
        return 1

    log.info("zipped for %s import: %s", PLAYER[fmt], archive)
    if report is None:
        return 0
    log.info("wrote %d scene(s) to %s", len(report.stages), report.out_dir)
    if fmt in LUNII:
        log.info("night mode: offered, as a converted audiobook has nothing to choose")
    log.info(
        "audio: %s",
        {
            "joined": "joined as the pack's own MP3s, which the player resamples",
            "mixed": f"some scenes joined, the rest written as {audio.SPEC}",
            "silent": "no scene audio: every part plays its card alone",
        }.get(report.audio_mode, f"written as {audio.SPEC}"),
    )
    log.info("title.mp3 source: %s", report.title_source)
    log.info("chapter cards: %d with audio, autoplay %s", report.cards, "on" if announce and announce.autoplay else "off")
    if captions:
        if report.captions == 0:
            log.info("no sentence picture: the built-in font cannot letter this book's words")
        else:
            log.info("sentence pictures: %d of %d parts, shown while its audio plays", report.captions, report.parts)
    return 0


def card_mount(raw: str, machine: str) -> Path:
    """The card `--install-<machine>` names: the folder given, or a real one for `auto`."""
    if raw.lower() != "auto":
        return Path(raw)
    module = CARD_MODULES[machine]
    found = module.find_mounts() or module.auto_mount()
    if not found:
        raise SystemExit(f"no {CARDS[machine]} is mounted, and none could be mounted")
    return found[0]


def report_mounts(machine: str) -> int:
    """Say what this machine can see of one card, so "none mounted" has a reason under it.

    A card mounted at all is named; one mounted without the files that carry its keys or
    its menu is named too, because that is the case where the window cannot tell the two apart.
    """
    name, marker, module = CARDS[machine], CARD_MARKERS[machine], CARD_MODULES[machine]
    seen = module.mount_report()
    if not seen:
        log.info("no disk is mounted on this machine")
        return 1
    for root, mounted in seen:
        log.info(
            "%s: %s",
            root,
            f"a {name}'s {marker} at its root" if mounted else f"no {marker} at its root",
        )
    found = sum(1 for _root, mounted in seen if mounted)
    log.info("%d %s mounted", found, name)
    if not found and sys.platform.startswith("linux"):
        log.info("ask the machine to mount the card with --install-%s auto", machine)
    return 0 if found else 1


def install_cover(python: str | None = None) -> int:
    """Build the cover tools, the way the window's Options page does, and say where they landed.

    The run's Python option is the base of every environment the app builds, so it is the
    base here too. One the app built for a speech engine is not one, and is dropped before
    the cover environment is made from it.
    """
    try:
        ombres.install(python or settings.load()["python"])
    except ombres.CoverError as exc:
        log.error("%s", exc)
        return 2
    return 0


def backup_card(machine: str, mount: Path, dest: Path) -> int:
    """Every story on a card, copied into `dest` as a pack any such card can take back.

    One story that cannot be opened is said so and the rest go on: a card holding a
    folder this tool did not write should not hold back the stories it can read.
    """
    module = CARD_MODULES[machine]
    try:
        stories = module.stories(mount)
    except (FlamDeviceError, lunii_device.LuniiDeviceError) as exc:
        log.error("%s", exc)
        return 1
    if not stories:
        log.error("%s holds no story to back up", mount)
        return 1
    log.info(
        "%s at %s: %d story(ies), %d byte(s) free",
        CARDS[machine],
        mount,
        len(stories),
        module.free_space(mount),
    )
    written = 0
    for story in stories:
        try:
            module.backup(mount, story.uuid, dest, story.title)
            written += 1
        except (FlamDeviceError, lunii_device.LuniiDeviceError, OSError) as exc:
            log.error("%s: %s", story.uuid, exc)
    if not written:
        return 1
    log.info("%d of %d story pack(s) written to %s", written, len(stories), dest)
    return 0


def dump_card(mount: Path, dest: Path) -> int:
    """Every story on a Flam, copied into `dest` deciphered and left as the card holds it.

    The point of this is a story the store sold: its own scripts survive here, where
    `--backup-flam` would have rewritten them into a pack of ours.
    """
    try:
        stories = flam_device.stories(mount)
    except FlamDeviceError as exc:
        log.error("%s", exc)
        return 1
    if not stories:
        log.error("%s holds no story to dump", mount)
        return 1
    log.info("Flam at %s: %d story(ies)", mount, len(stories))
    written = 0
    for story in stories:
        try:
            flam_device.dump(mount, story.uuid, dest, story.title)
            written += 1
        except (FlamDeviceError, OSError) as exc:
            log.error("%s: %s", story.uuid, exc)
    if not written:
        return 1
    log.info("%d of %d story dump(s) written to %s", written, len(stories), dest)
    return 0


def run_jobs(path: Path) -> int:
    """Run the jobs a file holds, in the order they stand, each with the settings it was kept with.

    A job that fails is said so and the batch goes on: a batch run overnight should not
    stop at the first pack whose folder is gone.
    """
    from . import jobs

    try:
        kept = jobs.load(path)
    except jobs.JobError as exc:
        log.error("%s", exc)
        return 2
    failed = []
    for job in kept:
        card: Path | None = None
        if job.install_on is not None:
            module = CARD_MODULES[job.install_on]
            found = module.find_mounts() or module.auto_mount()
            if not found:
                log.error(
                    "%s: no %s is mounted, and none could be mounted", job.pack.name, CARDS[job.install_on]
                )
                failed.append(job.pack.name)
                continue
            card = found[0]
        log.info("$ %s", " ".join(job.words(job.announce, card)))
        if convert(
            job.pack,
            job.out,
            force=job.force,
            announce=job.announce,
            cover=job.cover,
            drop=",".join(str(number) for number in job.drop) or None,
            cut=job.cut,
            fmt=job.fmt,
            crop=job.crop,
            find_cover=job.find_cover,
            zoom=job.zoom,
            focus=job.focus,
            aspect=job.aspect,
            negative=job.negative,
            captions=job.captions,
            captions_upper=job.captions_upper,
            cover_scenes=job.cover_scenes,
            cover_original=job.cover_original,
            cover_audio_original=job.cover_audio_original,
            install=card,
            install_on=job.install_on or "flam",
        ):
            failed.append(job.pack.name)
    if failed:
        log.error("%d job(s) of %d failed: %s", len(failed), len(kept), ", ".join(failed))
        return 1
    log.info("%d job(s) written", len(kept))
    return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Nothing but a verbosity flag: the window opens, and the flag decides how much
    # of the converter's log it writes. The window is the only place the app can
    # write on Windows, where its build carries no terminal of its own.
    if not argv or set(argv) <= {"-v", "--verbose"}:
        from .gui import run_gui

        return run_gui(verbose="-v" in argv or "--verbose" in argv)
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    for machine in CARDS:
        if getattr(args, f"{machine}_mounts"):
            return report_mounts(machine)
    if args.install_cover:
        return install_cover(args.tts_python)
    if args.dump_flam is not None:
        mount, dest = args.dump_flam
        return dump_card(card_mount(mount, "flam"), Path(dest))
    for machine in CARDS:
        asked = getattr(args, f"backup_{machine}", None)
        if asked is not None:
            mount, dest = asked
            return backup_card(machine, card_mount(mount, machine), Path(dest))
    if args.jobs is not None:
        return run_jobs(args.jobs)
    if args.list or args.preview:
        return inspect(args.input, args.preview, args.drop, cut_level(args))
    install_on = next((name for name in CARDS if getattr(args, f"install_{name}") is not None), None)
    on_card = card_mount(getattr(args, f"install_{install_on}"), install_on) if install_on else None
    return convert(
        args.input,
        args.output,
        args.force,
        announce_options(args),
        args.cover,
        args.drop,
        cut_level(args),
        output_format(args),
        cover_crop(args),
        args.find_cover,
        args.cover_zoom,
        focus=args.cover_focus,
        aspect=args.cover_aspect,
        merge=args.merlin_merge,
        send_yoto=args.send_yoto,
        yoto_card=args.yoto_card,
        negative=card_negative(args),
        captions=captions(args),
        captions_upper=captions_upper(args),
        install=on_card,
        install_on=install_on or "flam",
        ai_cover=args.ai_cover,
        cover_params=cover_params(args),
        cover_scenes=cover_scenes(args),
        cover_original=cover_original(args),
        cover_audio_original=cover_audio_original(args),
    )


if __name__ == "__main__":
    raise SystemExit(main())
