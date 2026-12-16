"""Tkinter front end: pick a DAISY pack and an output folder, watch the conversion log.

Drop a pack on the window when tkinterdnd2 is installed; otherwise use the browse
buttons. The conversion runs on a worker thread so the window stays responsive.

The Options window holds the language and the speech settings; both are read from
and written to `settings.py`, so the command line sees the same choices.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import weakref
import webbrowser
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tkinter import font as tkfont, messagebox, ttk
from urllib.parse import quote_plus

from . import (
    __version__,
    audio,
    chapters,
    covers,
    emulator,
    flam_device,
    images,
    jobs,
    lunii_device,
    merlin_device,
    ombres,
    settings,
    story_names,
    story_origin,
    story_reader,
    tts,
)
from .cli import (
    CAPTION_FORMATS,
    CARD_FORMATS,
    FORMATS,
    MACHINE_FORMATS,
    MACHINE_OF,
    MACHINES,
    NO_GRAPH,
    OVERWRITE,
    PLAYER,
    command_line,
    convert,
)
from .detector import DaisyPackError, StoryPack, open_pack
from .extractor import CUT_LEVELS, AudioSegment, extract
from .i18n import LANGUAGES, Language, text
from .proc import NO_WINDOW, system_env
from .telmi_builder import ANNOUNCE_MODES, PAUSE_LEVELS, Announce, card_language, part_title, slugify

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # drag and drop is a bonus, browsing works without it
    DND_FILES = None
    TkinterDnD = None

log = logging.getLogger("daisy2telmi")

ANNOUNCE_KEYS = {mode: f"announce_{mode}" for mode in ANNOUNCE_MODES}
# The three machines a story is written onto its own card, and the module that reads that card.
CARD_DEVICES = {"flam": flam_device, "lunii": lunii_device, "merlin": merlin_device}
# The two of them whose card holds stories this tool can read back off it.
CARD_STORIES = ("flam", "lunii")

# How short and how long a card playing its own part may play it for.
CARD_SECONDS_LIMITS = (0.5, 30.0)
# The four card letterings the combo offers, as the two settings they stand for.
SPEED_KEYS = {speed: f"speed_{speed}" for speed in tts.SPEEDS}
EXPRESSION_KEYS = {name: f"expression_{name}" for name in tts.EXPRESSIONS}
# Nothing chosen at the top of the window means the book's own language is read off the pack.
# Nothing chosen on the reading page means the book is read with the cards' setting.
READ_SPEED_KEYS = {**SPEED_KEYS, None: "speech_same_as_cards"}
READ_EXPRESSION_KEYS = {**EXPRESSION_KEYS, None: "speech_same_as_cards"}
READ_DEVICE_KEYS = {None: "speech_same_as_cards"}
READ_VOICE_KEYS = {None: "speech_same_as_cards"}
READ_ENGINE_KEYS = {None: "speech_same_as_cards"}


def engine_keys() -> list[str]:
    """Every engine the app can be told to read with: automatic first, silence last.

    The names, not `tts.engines()`: asking which of them is installed starts a
    Python per candidate interpreter, and the window's own engine list has no use
    for the answer.
    """
    return ["auto", *(n for n in tts.ENGINES if n not in (tts.AUTO, tts.OFF)), "off"]

# The crop frame is the chosen player's own screen, drawn at its own size: what sits
# inside it is what the card carries. A frame wider than any screen it previews made
# the window 1200 wide and pushed the log and the buttons off a small one, so the
# width is what the screen leaves over the rest of the window, and the web page draws
# its canvas at the same size.
CROP_WIDTH = 320
CROP_MIN = 200
CROP_ROOM = 420

# Tk has no theme of its own that looks the same on the three platforms, so the
# window brings its own: one flat set of colours, drawn by `clam` everywhere. The
# ground is a dark lavender, the same hue as the icon's magenta so the mark sits on
# it without changing colour; the two sunken frames go one step darker.
PAPER = "#3b3852"
SUNK = "#322f46"
INK = "#eeeaf6"
FIELD = "#484563"
LINE = "#5c5878"
ACCENT = "#d24fc9"
MUTED = "#b3aecb"
ALERT = "#ff8978"
# The colour of the work the app does on the user's behalf: the progress bar, the
# button that starts it, and whatever the window marks as picked. The icon's magenta
# stays on the mark.
NAVY = "#2a5ec7"

# The emulator's machine, drawn by hand: Tk's buttons are rectangles and the
# story-teller's keys are not. A key is one colour while the stage has it switched
# on, another while it is off, and the icon's magenta while it is doing its thing.
MACHINE = "#4a4160"
BEZEL = "#10131a"
DIAL = "#5b4a6e"
DIAL_EDGE = "#8a4f86"
DIAL_INK = "#f0b6e8"
OFF = "#3a3750"
OFF_EDGE = "#4c4866"
OFF_INK = "#6f6a86"
SLOT = "#2a2f3a"


# clam draws a scrollbar exactly as thick as its arrows, and its own arrows are 12 px:
# a 13 px bar is easy to miss on the edge of the window and hard to catch with the mouse.
SCROLLBAR_ARROW = 20


def theme(root: tk.Misc) -> None:
    """Recolour Tk's widgets once, so the window looks the same on Mac and Linux.

    `clam` is the only built-in theme whose widgets can all be recoloured; the
    plain `Text` and `Canvas` widgets sit outside the style system and are painted
    by hand. Tk draws the window's own frame, so its corners are the desktop's.
    """
    style = ttk.Style(root)
    if "clam" not in style.theme_names():
        return
    style.theme_use("clam")
    root.configure(background=PAPER)

    style.configure(".", background=PAPER, foreground=INK)
    for name in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton", "TLabelframe", "TNotebook"):
        style.configure(name, background=PAPER)
    style.configure("TLabelframe", bordercolor=LINE)
    style.configure("TLabelframe.Label", background=PAPER, foreground=MUTED)
    style.configure("TButton", padding=(10, 5), relief="flat", background=FIELD, bordercolor=LINE)
    style.map(
        "TButton",
        background=[("active", "#565274"), ("disabled", PAPER)],
        foreground=[("disabled", MUTED)],
        bordercolor=[("disabled", PAPER)],
    )
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, fieldbackground=FIELD, background=FIELD, bordercolor=LINE, padding=4, arrowcolor=INK)
        style.map(
            name,
            bordercolor=[("focus", ACCENT)],
            fieldbackground=[("readonly", FIELD), ("disabled", SUNK)],
            foreground=[("disabled", MUTED)],
        )
    # A readonly combo selects its text in the accent colour, which reads as a
    # button rather than a field; keep it the field's own colours.
    style.map(
        "TCombobox",
        selectbackground=[("readonly", FIELD)],
        selectforeground=[("readonly", INK)],
    )
    # The page marks are the only way to see which half of the speech page is open,
    # so the open one carries the same blue as the work button.
    style.configure("TNotebook", borderwidth=0)
    style.configure("TNotebook.Tab", background=FIELD, foreground=MUTED, padding=(12, 6), borderwidth=0)
    style.map(
        "TNotebook.Tab",
        background=[("selected", NAVY)],
        foreground=[("selected", "#ffffff")],
    )
    style.configure("Treeview", background=SUNK, fieldbackground=SUNK, bordercolor=LINE, rowheight=22)
    style.map("Treeview", background=[("selected", NAVY)], foreground=[("selected", "#ffffff")])
    style.configure("Treeview.Heading", background=FIELD, foreground=MUTED, relief="flat")
    style.configure(
        "TScrollbar",
        background=FIELD,
        troughcolor=PAPER,
        bordercolor=LINE,
        arrowsize=SCROLLBAR_ARROW,
        relief="flat",
    )
    style.configure("TProgressbar", background=NAVY, troughcolor=FIELD, bordercolor=LINE)
    # The button that starts the work is the one to find by eye, so it is the only one
    # in its row carrying the work's own blue. Its words are the same size as the words
    # beside it, only bolder: a row of buttons of three different sizes reads as three
    # different things.
    words = tkfont.nametofont("TkDefaultFont")
    style.configure(
        "Work.TButton",
        padding=(10, 5),
        background=NAVY,
        bordercolor=NAVY,
        foreground="#ffffff",
        font=(words.actual("family"), words.actual("size"), "bold"),
    )
    style.map(
        "Work.TButton",
        background=[("active", "#3a70dd"), ("disabled", FIELD)],
        foreground=[("disabled", MUTED)],
        bordercolor=[("disabled", FIELD)],
    )
    # The mark that opens a section is aimed at, so it is a bordered button of its own
    # at the title's end rather than a character written into the title.
    style.configure(
        "Fold.TButton",
        padding=(10, 4),
        relief="solid",
        borderwidth=1,
        background=FIELD,
        bordercolor=LINE,
        foreground=INK,
        font=("TkDefaultFont", 12, "bold"),
    )
    style.map(
        "Fold.TButton",
        background=[("active", "#dfe3ee")],
        bordercolor=[("active", ACCENT)],
    )
    style.configure("TSeparator", background=LINE)
    style.configure("TSizegrip", background=PAPER)
    style.configure("TLabelframe", background=PAPER, bordercolor=LINE)
    style.configure("TLabelframe.Label", background=PAPER, foreground=MUTED, font=("TkDefaultFont", 10, "bold"))
    # The window's own two lines of words: what it is for, under the mark, and the
    # name along the bottom.
    style.configure("Headline.TLabel", foreground=INK, font=("TkDefaultFont", 13, "bold"))
    style.configure("Brand.TLabel", foreground=MUTED)
    style.configure("Warn.TLabel", foreground=ALERT)


# The window's icon, drawn from assets/icon.svg by tools/make_icons.py. A frozen
# binary unpacks the PNG next to this module, which is the same place `__file__`
# points from, so one path covers the checkout, the wheel and the binary.
ICON = Path(__file__).resolve().parent / "assets" / "icon.png"
# The same drawing as an icon file, which is the only form that carries several
# sizes in one file.
ICO = Path(__file__).resolve().parent / "assets" / "icon.ico"


def _bar_icon(window: tk.Misc) -> None:
    """Hand the mark to the window's own bar.

    Windows draws it from the icon the window itself is given: `iconbitmap -default`
    only sets the class default, and the bar of a window Tk has reparented into its
    decorated frame reads neither that nor a photo image. Tk's `winfo id` is the inner
    window, so the mark goes to the frame that holds the bar.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    for name, argtypes in (
        ("GetParent", [wintypes.HWND]),
        ("LoadImageW", [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.UINT, ctypes.INT, ctypes.INT, ctypes.UINT]),
        ("SendMessageW", [wintypes.HWND, ctypes.UINT, ctypes.WPARAM, ctypes.LPARAM]),
    ):
        function = getattr(user32, name)
        function.argtypes = argtypes
        function.restype = ctypes.c_void_p
    inner = wintypes.HWND(window.winfo_id())
    outer = user32.GetParent(inner)
    IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
    WM_SETICON, ICON_SMALL, ICON_BIG = 0x003E, 0, 1
    for side, kind in ((16, ICON_SMALL), (32, ICON_BIG)):
        icon = user32.LoadImageW(None, str(ICO), IMAGE_ICON, side, side, LR_LOADFROMFILE)
        if not icon:
            continue
        for hwnd in (outer, inner):
            if hwnd:
                user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, kind, icon)


def set_icon(root: tk.Misc) -> None:
    """Give the window and its dialogs the app icon.

    macOS ignores `iconphoto` and takes the icon from the binary itself, which is
    what `--icon` sets there. The image has to stay referenced: Tkinter deletes the
    Tcl image when the Python object goes away.
    """
    if sys.platform == "win32" and ICO.is_file():
        # The .ico holds the 16 and 32 px marks the bar asks for. `-default` covers the
        # windows Tk draws later; the bar of this one needs the mark on itself, which it
        # can only be given once the window is on the desktop.
        root.iconbitmap(default=str(ICO))
        root.bind("<Map>", lambda _event: _bar_icon(root), add="+")
        return
    if not ICON.is_file():
        return
    # The image belongs to the interpreter that draws it: a second window made from
    # a second root cannot use one made for the first.
    root._icon = tk.PhotoImage(master=root, file=str(ICON))
    root.iconphoto(True, root._icon)


def system_bar_kept() -> bool:
    """Whether the window has to keep the system's own bar.

    Tk's only way to lose the title bar is `overrideredirect`, and that hands the window
    back to the app: the taskbar entry, the resize edges and the minimise go with it,
    and so does the window manager that places the window, sizes it and repaints what
    it uncovers. macOS is the one system where Tk can hide the bar and leave the window
    managed, so it is the one system that gets a frameless window.
    """
    return sys.platform != "darwin"


# The programs each system opens a web address with, in the order they are asked.
# `gio` is not an opener on its own: it is the GNOME tool, and the address is opened by
# its `open` command, so the words it needs are written with it.
OPENDERS = {"linux": (("xdg-open",), ("gio", "open")), "darwin": (("open",),)}


def open_url(url: str) -> bool:
    """Hand a link to the machine's own browser, and answer whether anything took it.

    The desktop's opener is asked first: `webbrowser` searches a fixed list of program
    names and answers only True or False, so a button that opens nothing says nothing.
    The opener is waited for and what it said on its way out is put in the log: an
    `xdg-open` that starts and then finds no browser on the machine is a failure the
    window has to say, not a link that worked.
    """
    for words in OPENDERS.get(sys.platform, ()):
        try:
            started = subprocess.run(
                [*words, url], capture_output=True, timeout=15, creationflags=NO_WINDOW, env=system_env()
            )
        except FileNotFoundError:
            continue
        except subprocess.TimeoutExpired:
            return True  # an opener still attached a quarter-minute on has handed the link over
        except OSError as exc:
            log.error("%s: %s", words[0], exc)
            continue
        if started.returncode == 0:
            return True
        said = started.stderr.decode("utf-8", "replace").strip()
        log.error("%s: %s", words[0], said or f"nothing took the link (exit {started.returncode})")
    if webbrowser.open(url):
        return True
    log.error("no browser on this machine took the link: %s", url)
    return False


def is_link(text: str) -> bool:
    """Whether the Image box was given a web address rather than a file.

    One box takes both, so every reader of it has to tell them apart before treating
    the text as a path: Path("https://…") is a perfectly good path to nothing.
    """
    return text.startswith(("http://", "https://"))


# The window's own title block: the mark, the app's name with its version, and what
# the window is for, on the line under the name. Tk cannot round the corners of a
# window it does not draw, so the block draws a rounded card of its own, and sets the
# three controls that stand in for a system bar's at its right end - only when there
# is no system bar to stand in for.
BAR_WIDTH = 500
# How far the card can be squeezed on a small screen before its own mark and its three
# controls no longer fit beside the words: 10 + 12 + 64 + 14 in, 3 * (26 + 6) of controls.
BAR_MIN_WIDTH = 240
BAR_INSET = 10
BAR_RADIUS = 12
BAR_MARK = 64
# The card has to hold both the mark it carries and the two lines of words beside it:
# 96 - 2 * 10 = 76 against a 64 mark, a 25-pixel name and a description that wraps to
# two 19-pixel lines in the longest of the ten languages.
BAR_HEIGHT = 96
BAR_NAME_FONT = 15
BAR_VERSION_FONT = 12
BAR_HEADLINE_FONT = 11
# How far below the card's top edge the name's first line starts: the name and the
# description together are 50 pixels, the card's inside is 76, so 14 leaves 14 above
# and 12 below - the two lines sit level with the 64-pixel mark beside them.
BAR_TITLE_DROP = 14
BAR_BUTTON = 26
BAR_BUTTON_RADIUS = 8
BAR_GAP = 6
BAR_HOVER = "#565274"
BAR_CLOSE_HOVER = "#8f3b34"
# How far the pointer has to travel over the bar before the press is a window being
# pulled rather than a bar being clicked.
BAR_DRAG = 4
# The whole bar is a link: the version it shows beside the name came from this page.
RELEASE_URL = "https://github.com/berthy456/daisy-convertor/releases/latest"

# The mark the pick button carries, at each size the window may ask for, and the wheel
# beside the button that starts the work: bigger than the one that says a cover is being
# looked up, because it is the one that says the book is being converted.
PICK_MARK_SIZES = (18, 22, 26)
PICK_MARKS = ("book", "up", "newfolder")
WORK_WHEEL = 34

# The window opens at a size of its own: Tk asks each widget how big it wants to be,
# hands the total to the window manager and lets it decide. The manager's answer is
# asked for again while the window settles, and not after. The floor is the size the
# window needs to show its bar and the two columns of work under it.
MIN_WIDTH = 900
MIN_HEIGHT = 560
WINDOW_MARGIN = 40
# How far one notch of the mouse wheel moves the sections.
WHEEL_NOTCH = 48
# Widgets Tk already moves with the wheel: a notch on one of them is spent there, and
# the window does not move as well.
WHEEL_OWN_WIDGETS = (tk.Text, tk.Listbox, ttk.Treeview, ttk.Scale)
# The padding the top line carries on its own two sides.
HEAD_PADDING = 24
REFIT_WAIT = 50
REFIT_SETTLE = 600

# Every box the window asks the user to fill in is the same width, so the fields read
# as one column instead of a pile of rows of their own.
FIELD_WIDTH = 34

# The box on the line that has to fit a small screen holds short names, not paths, so
# it is as wide as its longest answer and no wider.
LANGUAGE_WIDTH = 22

# The short report is the only words on the buttons' line beside the buttons themselves,
# so it is wrapped here: a log line about a pack three folders deep never pushes the line
# wider than the window was given.
REPORT_WIDTH = 420

# How many characters the line under the buttons shows: each picked path gets half of
# it, so the line never asks the window for more room than it was given. It is the one
# line with the whole width of the window to itself, so it is read wide.
PATH_READ = 76


class TitleBar(tk.Canvas):
    """The window's own title block: the mark, its name, what it is for, and the
    controls it needs.

    The controls call Tk's own window commands, so they work whether or not the system
    bar is there. They are only drawn when the block has to stand in for that bar: with
    the system bar in place the window already has its buttons, and this one is the
    mark, the name and the description.

    The name, and the version beside it, are a link to the release they came from.
    """

    def __init__(self, app: App, parent: tk.Widget) -> None:
        super().__init__(
            parent,
            width=BAR_WIDTH,
            height=BAR_HEIGHT,
            background=PAPER,
            highlightthickness=0,
            borderwidth=0,
        )
        self.app = app
        self.mark = app._mark_photo(BAR_MARK)
        # The version is drawn in its own font so its baseline can be read: the two words
        # are one line, and a smaller word anchored at the same top sits above the other's.
        self.name_font = tkfont.Font(family="TkDefaultFont", size=BAR_NAME_FONT, weight="bold")
        self.version_font = tkfont.Font(family="TkDefaultFont", size=BAR_VERSION_FONT)
        self.headline = app._label(
            self,
            "app_headline",
            background=SUNK,
            foreground=MUTED,
            font=("TkDefaultFont", BAR_HEADLINE_FONT),
        )
        self.headline.place_forget()
        self.frameless = app.frameless
        self._boxes: dict[str, int] = {}
        self._words: dict[str, int] = {}
        self._title_y = 0
        self._version_y = 0
        self._press: tuple[int, int] | None = None
        self._press_at: tuple[int, int] | None = None
        self._dragged = False
        # A canvas item has no cursor of its own, so the bar asks the card for one: the
        # whole bar is the link to the release, its own buttons the only part that is not.
        self.tag_bind("link", "<ButtonRelease-1>", self._open_release)
        self.bind("<Enter>", self._bar_cursor)
        self.bind("<Motion>", self._bar_cursor)
        self.bind("<Leave>", lambda _event: self.configure(cursor=""))
        self.headline.bind("<ButtonRelease-1>", self._open_release)
        self.bind("<Configure>", lambda _event: self.redraw())
        self.redraw()

    def redraw(self) -> None:
        width = self.winfo_width()
        if width <= 1:
            width = int(self.cget("width"))
        height = self.winfo_height()
        if width <= 2 * (BAR_INSET + BAR_RADIUS):
            return
        self.delete("all")
        self._boxes.clear()
        self._words.clear()
        card = self._rounded(
            BAR_INSET, BAR_INSET, width - BAR_INSET, height - BAR_INSET, BAR_RADIUS, SUNK, "link"
        )
        if self.mark:
            self.create_image(BAR_INSET + BAR_RADIUS, height // 2, image=self.mark, anchor="w", tags="link")
        left = BAR_INSET + BAR_RADIUS + BAR_MARK + 14
        # The words stop where the controls start, so a description long in its own
        # language wraps inside the card instead of running under its buttons.
        room = width - left - BAR_INSET - BAR_RADIUS - len(self.app.bar_controls()) * (
            BAR_BUTTON + BAR_GAP
        )
        self._title_y = BAR_INSET + BAR_TITLE_DROP
        self._words["title"] = self.create_text(
            left,
            self._title_y,
            anchor="nw",
            text=self.app.t("app_title"),
            fill=INK,
            font=self.name_font,
            tags="link",
        )
        title = self.bbox(self._words["title"])
        self._version_y = self._title_y + self.name_font.metrics("ascent") - self.version_font.metrics("ascent")
        self._words["version"] = self.create_text(
            title[2] + 10,
            self._version_y,
            anchor="nw",
            text=__version__,
            fill=MUTED,
            font=self.version_font,
            tags="link",
        )
        # The description is the block's second line, and the only part of it that can
        # need one: it wraps at the room the words have, so a language with long words
        # takes a second line rather than running under the controls.
        self.headline.configure(wraplength=room)
        self.headline.place(x=left, y=title[3] + 2, anchor="nw")
        self._controls(width, height)
        if self.frameless:
            # With no system bar to pull on, the block's own card and words move the window.
            for item in (card, *self._words.values()):
                self.tag_bind(item, "<ButtonPress-1>", self._press_bar)
                self.tag_bind(item, "<B1-Motion>", self._drag_bar)

    def relabel(self) -> None:
        self.itemconfigure(self._words["title"], text=self.app.t("app_title"))
        title = self.bbox(self._words["title"])
        if title:
            self.coords(self._words["version"], title[2] + 10, self._version_y)

    def _controls(self, width: int, height: int) -> None:
        keys = self.app.bar_controls()
        right = width - BAR_INSET - BAR_RADIUS
        middle = height // 2
        for index, key in enumerate(reversed(keys)):
            x = right - BAR_BUTTON - index * (BAR_BUTTON + BAR_GAP)
            tag = f"bar-{key}"
            self._boxes[key] = self._rounded(
                x,
                middle - BAR_BUTTON // 2,
                x + BAR_BUTTON,
                middle + BAR_BUTTON // 2,
                BAR_BUTTON_RADIUS,
                FIELD,
                tag,
            )
            self._glyph(key, x, middle, tag)
            self.tag_bind(tag, "<Button-1>", lambda _event, name=key: self.app.bar_action(name))
            # The card under these buttons is the release link: a button's own release
            # stops there, or closing the window would open the release with it.
            self.tag_bind(tag, "<ButtonRelease-1>", lambda _event: "break")
            self.tag_bind(tag, "<Enter>", lambda _event, name=key: self._hover(name, True))
            self.tag_bind(tag, "<Leave>", lambda _event, name=key: self._hover(name, False))

    def _glyph(self, key: str, x: int, middle: int, tag: str) -> None:
        left, right = x + 9, x + BAR_BUTTON - 9
        top, bottom = middle - 7, middle + 7
        if key == "hide":
            self.create_line(left, bottom, right, bottom, fill=INK, width=2, tags=tag)
        elif key == "zoom":
            self.create_rectangle(left, top, right, bottom, outline=INK, width=2, tags=tag)
        else:
            self.create_line(left, top, right, bottom, fill=INK, width=2, tags=tag)
            self.create_line(right, top, left, bottom, fill=INK, width=2, tags=tag)

    def _hover(self, key: str, on: bool) -> None:
        if not self.winfo_exists():
            return
        colour = (BAR_CLOSE_HOVER if key == "close" else BAR_HOVER) if on else FIELD
        self.itemconfigure(self._boxes[key], fill=colour)

    def _press_bar(self, event: tk.Event) -> None:
        root = self.app.root
        self._press = (event.x_root - root.winfo_rootx(), event.y_root - root.winfo_rooty())
        self._press_at = (event.x_root, event.y_root)
        self._dragged = False

    def _drag_bar(self, event: tk.Event) -> None:
        if self._press is None:
            return
        # A press that travelled a pixel or two is a hand that shook, not a window being
        # pulled: the bar is a link too, and swallowing the click on a tremor loses it.
        if abs(event.x_root - self._press_at[0]) > BAR_DRAG or abs(event.y_root - self._press_at[1]) > BAR_DRAG:
            self._dragged = True
        x = max(0, event.x_root - self._press[0])
        y = max(0, event.y_root - self._press[1])
        self.app.root.geometry(f"+{x}+{y}")

    def _bar_cursor(self, _event: tk.Event) -> None:
        """The bar's own buttons want the arrow back; everywhere else it is a link."""
        top = self.find_withtag("current")
        button = bool(top) and any(tag.startswith("bar-") for tag in self.gettags(top[0]))
        want = "" if button else "hand2"
        if self.cget("cursor") != want:
            self.configure(cursor=want)

    def _open_release(self, _event: tk.Event) -> None:
        # The same press that could start a link also starts a window drag where there is
        # no system bar to drag by: only a press that never moved is a click.
        if self._dragged:
            self._dragged = False
            return
        # An opener that finds no browser takes a moment to say so, and the window does
        # not stand still while it does.
        threading.Thread(target=open_url, args=(RELEASE_URL,), daemon=True).start()

    def _rounded(
        self, x0: int, y0: int, x1: int, y1: int, radius: int, fill: str, tag: str = ""
    ) -> int:
        return self.create_polygon(
            x0 + radius,
            y0,
            x1 - radius,
            y0,
            x1,
            y0 + radius,
            x1,
            y1 - radius,
            x1 - radius,
            y1,
            x0 + radius,
            y1,
            x0,
            y1 - radius,
            x0,
            y0 + radius,
            smooth=True,
            fill=fill,
            outline="",
            tags=tag,
        )


class Wheel(tk.Canvas):
    """A wheel that turns while the app works, and stops when it is done.

    A bar says nothing here: a conversion has no measurable end to measure against,
    and an indeterminate bar filling up over and over reads like progress that goes
    nowhere. A turning wheel only says what is actually known - that something is
    happening.
    """

    SIZE = 22
    SPOKES = 8
    STEP = 45

    def __init__(self, parent: tk.Widget, size: int = SIZE) -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            background=PAPER,
            highlightthickness=0,
            borderwidth=0,
        )
        self.size = size
        self._turn = 0
        self._job: str | None = None
        self.turning = False
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        if not self.turning:
            return  # a wheel that is not turning is a half-drawn arc standing still
        middle = self.size / 2
        reach = middle - 2
        self.create_arc(
            middle - reach,
            middle - reach,
            middle + reach,
            middle + reach,
            start=self._turn * self.STEP,
            extent=270,
            style="arc",
            outline=NAVY,
            width=max(3, self.size // 10),
        )

    def start(self, interval: int = 90) -> None:
        if self.turning:
            return
        self.turning = True
        self._spin(interval)

    def _spin(self, interval: int) -> None:
        self._turn = (self._turn + 1) % self.SPOKES
        self.redraw()
        self._job = self.after(interval, self._spin, interval)

    def stop(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        if self.turning:
            self.turning = False
            self.redraw()


class Card(ttk.Labelframe):
    """A section of the window that folds away under its own title.

    The button at the title's right end shows or hides everything under it. A folded
    card keeps the same border with nothing inside, so the line between two sections and
    the line around one are the same line. Opening one costs the window height it needs:
    nothing else is folded away to make room, and a window taller than the screen is
    dragged up and down instead.
    """

    MARK = {"open": "−", "shut": "+"}
    MARK_COLUMN = 8

    def __init__(
        self,
        app: App,
        parent: tk.Widget,
        key: str,
        on_open: Callable[[], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, padding=(10, 8))
        self.app = app
        self.key = key
        self.open = False
        self.on_open = on_open
        self.on_close = on_close
        self.head = ttk.Frame(self)
        self.head.pack(anchor="w", fill="x")
        self.head.columnconfigure(self.MARK_COLUMN - 1, weight=1)
        self.body = ttk.Frame(self)
        # A card whose fold belongs to a pair of cards is opened by its owner instead.
        self.fold: Callable[[], None] | None = None
        self.mark = ttk.Button(self.head, style="Fold.TButton", width=3, command=self._press)
        self.mark.grid(row=0, column=self.MARK_COLUMN, sticky="ne")
        self.bind("<Button-1>", self._band_click)
        self.relabel()

    def _press(self) -> None:
        (self.fold or self.toggle)()

    def _band_click(self, event: tk.Event) -> None:
        """The card's own border and its title open it; a field inside it does not."""
        if event.widget is self:
            self._press()

    def relabel(self) -> None:
        self.configure(text=self.app.t(self.key))
        self.mark.configure(text=self.MARK["open" if self.open else "shut"])

    def toggle(self) -> None:
        if self.open:
            self.close()
        else:
            self.open_body()
            if not self.app._maximised:
                self.app._fit_window()

    def open_body(self) -> None:
        self.open = True
        self.body.pack(anchor="w", fill="x", pady=(6, 0))
        self.relabel()
        if self.on_open is not None:
            self.on_open()

    def close(self) -> None:
        self.open = False
        if self.on_close is not None:
            self.on_close()
        self.body.pack_forget()
        self.relabel()


class _QueueHandler(logging.Handler):
    """Ship log records to the Tk thread; widgets are only touched from the main thread."""

    def __init__(self, sink: queue.Queue, level: int = logging.INFO) -> None:
        super().__init__(level)
        self.sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self.sink.put_nowait(self.format(record))


LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def _tag(line: str) -> tuple[str, ...]:
    """Which of the log's emphases a line gets, however the report indents it."""
    if line.startswith("$ "):
        return ("detail",)
    head = line.strip().split(":", 1)[0]
    if head in ("ERROR", "CRITICAL"):
        return ("error",)
    if head == "DEBUG":
        return ("detail",)
    return ("report",) if head == "REPORT" else ()


def _file_size(size: int) -> str:
    """A size the eye can read, the same way a file manager writes one."""
    for unit, scale in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}"
    return f"{size} B"


class Browser:
    """The file list the app draws itself.

    Tk's dialog is the system's own: its height, its single column of rows and the
    folder it opens in are the system's business and none of them can be changed.
    The app wants a window twice as tall, three columns, and the folder the last
    one ended in.
    """

    WIDTH = 1100
    HEIGHT = 680

    def __init__(self, app: App, *, title: str, folder: Path, pick: str, name: str = "") -> None:
        """`pick` says which of the three the window hands back: a file, a folder, or the
        name typed under `name` joined onto the folder it is standing in."""
        self.app = app
        self.pick = pick
        self.current = folder
        self.chosen: str | None = None
        self.sort_column = "name"
        self.descending = False

        self.top = tk.Toplevel(app.root)
        self.top.title(title)
        self.top.configure(background=PAPER)
        self.top.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.top.minsize(640, 360)
        self.top.transient(app.root)
        self.top.columnconfigure(0, weight=1)
        self.top.rowconfigure(1, weight=1)
        set_icon(self.top)

        nav = ttk.Frame(self.top, padding=(12, 10, 12, 0))
        nav.grid(row=0, column=0, sticky="ew")
        nav.columnconfigure(2, weight=1)
        self.nav = nav
        self.prompt: ttk.Frame | None = None
        self.prompt_entry: ttk.Entry | None = None
        self._nav_button(nav, "browser_up", self._up, "up").grid(row=0, column=0)
        self._nav_button(nav, "browser_new_folder", self._new_folder, "newfolder").grid(
            row=0, column=1, padx=(6, 0)
        )
        self.path = ttk.Entry(nav)
        self.path.grid(row=0, column=2, sticky="ew", padx=8)
        self.path.bind("<Return>", lambda _event: self._enter(self.path.get().strip()))
        self.filter_var = tk.StringVar()
        ttk.Label(nav, text=app.t("browser_filter")).grid(row=0, column=3)
        box = ttk.Entry(nav, textvariable=self.filter_var, width=16)
        box.grid(row=0, column=4, padx=(6, 0))
        box.bind("<KeyRelease>", lambda _event: self._list())

        style = ttk.Style(self.top)
        style.configure("Browser.Treeview", rowheight=26, font=("TkDefaultFont", 11))
        style.configure("Browser.Treeview.Heading", font=("TkDefaultFont", 11, "bold"))
        listing = ttk.Frame(self.top)
        listing.grid(row=1, column=0, sticky="nsew", padx=12, pady=8)
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            listing,
            columns=("name", "kind", "size"),
            show="headings",
            style="Browser.Treeview",
            selectmode="browse",
        )
        for column, key, width in (("name", "browser_name", 620), ("kind", "browser_kind", 130), ("size", "browser_size", 110)):
            self.tree.heading(column, text=app.t(key), command=lambda chosen=column: self._sort(chosen))
            self.tree.column(column, width=width, minwidth=70, stretch=column == "name", anchor="w" if column == "name" else "e")
        bar = ttk.Scrollbar(listing, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Double-1>", lambda _event: self._pick_selected())
        self.tree.bind("<Return>", lambda _event: self._pick_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self.choose.state(["!disabled"]))

        foot = ttk.Frame(self.top, padding=(12, 0, 12, 12))
        foot.grid(row=2, column=0, sticky="ew")
        foot.columnconfigure(0, weight=1)
        row = 0
        self.name_entry: ttk.Entry | None = None
        if pick == "save":
            # The pack being read off a card has a name already; it is handed back typed
            # out, so it can be kept or changed before anything is written.
            named = ttk.Frame(foot)
            named.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 8))
            named.columnconfigure(1, weight=1)
            ttk.Label(named, text=app.t("browser_save_name")).grid(row=0, column=0, sticky="w")
            self.name_entry = ttk.Entry(named)
            self.name_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0))
            self.name_entry.insert(0, name)
            self.name_entry.select_range(0, "end")
            self.name_entry.bind("<Return>", lambda _event: self._accept())
            row = 1
        self.status = ttk.Label(foot, foreground=ALERT)
        self.status.grid(row=row, column=0, sticky="w")
        self.choose = ttk.Button(
            foot,
            text=app.t({"file": "browser_open", "folder": "browser_pick_folder", "save": "browser_save"}[pick]),
            command=self._accept,
        )
        self.choose.grid(row=row, column=1, padx=(8, 0))
        if pick == "file":
            self.choose.state(["disabled"])
        else:
            self.choose.state(["!disabled"])
        ttk.Button(foot, text=app.t("browser_cancel"), command=self.top.destroy).grid(
            row=row, column=2, padx=(6, 0)
        )

        self.top.bind("<Escape>", lambda _event: self.top.destroy())
        self._show(folder)

    def run(self) -> str:
        """Wait for the window the way Tk's own dialogs do, and give the choice back."""
        self.top.wait_window(self.top)
        return self.chosen or ""

    def _show(self, folder: Path) -> None:
        self.current = folder
        self.path.delete(0, "end")
        self.path.insert(0, str(folder))
        self.status.configure(text="")
        self._list()

    def _enter(self, typed: str) -> None:
        folder = Path(typed).expanduser()
        if not folder.is_dir():
            self.status.configure(text=str(folder))
            return
        self._show(folder)

    def _nav_button(self, nav: ttk.Frame, key: str, command, glyph: str) -> ttk.Button:
        widget = ttk.Button(nav, text=self.app.t(key), command=command, compound="left")
        mark = self.app._pick_marks.get(glyph)
        if mark:
            widget.configure(image=mark)
        return widget

    def _up(self) -> None:
        self._show(self.current.parent)

    def _new_folder(self) -> None:
        """The export folder is often one that does not exist yet, and the list has no
        way to make one: the name is typed here, in the window's own words."""
        if self.prompt is not None:
            self.prompt_entry.focus_set()
            return
        self.prompt = ttk.Frame(self.nav)
        self.prompt.grid(row=1, column=0, columnspan=5, sticky="w", pady=(8, 0))
        self.prompt_entry = ttk.Entry(self.prompt, width=32)
        self.prompt_entry.grid(row=0, column=0)
        self.prompt_entry.insert(0, self.app.t("browser_new_folder"))
        self.prompt_entry.select_range(0, "end")
        self.prompt_entry.bind("<Return>", lambda _event: self._create_folder())
        self.prompt_entry.bind("<Escape>", lambda _event: self._close_prompt())
        self.prompt_entry.focus_set()
        ttk.Button(self.prompt, text=self.app.t("browser_create"), command=self._create_folder).grid(
            row=0, column=1, padx=(6, 0)
        )
        ttk.Button(self.prompt, text=self.app.t("browser_cancel"), command=self._close_prompt).grid(
            row=0, column=2, padx=(6, 0)
        )

    def _close_prompt(self) -> None:
        if self.prompt is not None:
            self.prompt.destroy()
            self.prompt = self.prompt_entry = None

    def _create_folder(self) -> None:
        name = self.prompt_entry.get().strip()
        if not name:
            self._close_prompt()
            return
        folder = self.current / name
        try:
            folder.mkdir()
        except OSError as exc:
            self.status.configure(text=str(exc))
            return
        self._close_prompt()
        self._show(folder)

    def _sort(self, column: str) -> None:
        if self.sort_column == column:
            self.descending = not self.descending
        else:
            # The first click on the sizes asks for the biggest first; the other
            # two columns read top to bottom the other way.
            self.sort_column = column
            self.descending = column == "size"
        self._list()

    def _list(self) -> None:
        self.tree.delete(*self.tree.get_children())
        needle = self.filter_var.get().strip().lower()
        try:
            scanned = list(os.scandir(self.current))
        except OSError as exc:
            self.status.configure(text=str(exc))
            return
        rows: list[tuple[str, bool, int]] = []
        for entry in scanned:
            if entry.name.startswith(".") and not needle:
                continue
            if needle and needle not in entry.name.lower():
                continue
            is_dir = entry.is_dir()
            try:
                size = 0 if is_dir else entry.stat().st_size
            except OSError:
                size = 0
            rows.append((entry.name, is_dir, size))
        keys = {
            "name": lambda row: row[0].lower(),
            "kind": lambda row: (not row[1], row[0].lower()),
            "size": lambda row: (not row[1], -row[2], row[0].lower()),
        }
        rows.sort(key=keys[self.sort_column], reverse=self.descending)
        for name, is_dir, size in rows:
            self.tree.insert(
                "",
                "end",
                values=(name, self.app.t("kind_folder" if is_dir else "kind_file"), "" if is_dir else _file_size(size)),
            )

    def _selected(self) -> Path | None:
        chosen = self.tree.selection()
        if not chosen:
            return None
        return self.current / self.tree.item(chosen[0], "values")[0]

    def _pick_selected(self) -> None:
        """A folder is walked into; a file ends the window when the app asked for one, and
        only lends its name when the app asked for a name."""
        path = self._selected()
        if path is None:
            return
        if path.is_dir():
            self._show(path)
        elif self.pick == "file":
            self.chosen = str(path)
            self.top.destroy()
        else:
            self.name_entry.delete(0, "end")
            self.name_entry.insert(0, path.name)

    def _accept(self) -> None:
        if self.pick == "folder":
            self.chosen = str(self.current)
            self.top.destroy()
            return
        if self.pick == "save":
            typed = self.name_entry.get().strip()
            if not typed:
                self.status.configure(text=self.app.t("browser_name_needed"))
                return
            self.chosen = str(self.current / typed)
            self.top.destroy()
            return
        path = self._selected()
        if path is not None:
            self.chosen = str(path)
            self.top.destroy()


class App:
    DRAGGED = (tk.Frame, ttk.Frame, tk.Label, ttk.Label)
    DRAG_KEEP = 40

    def __init__(self, root: tk.Misc, options: dict | None = None) -> None:
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.options = dict(settings.DEFAULTS, **(options or settings.load()))
        self.windowingsystem = root.tk.call("tk", "windowingsystem")
        self.frameless = bool(self.options.get("frameless")) and not system_bar_kept()
        self._maximised = False
        self._restore_geometry = ""
        self._placed = False
        self._head_wrapped = False
        # The window is being sized from the moment its first widget is built, so nothing
        # built along the way may decide the window's own shape yet.
        self._settling = True
        self._drag: tuple[int, int] | None = None
        self.pack_var = tk.StringVar()
        self.out_var = tk.StringVar(value=self.options.get("output_dir") or "")
        # What the last pack's lookup filled in. A cover, an author and a title the
        # services gave belong to the pack they were found for; only what the user
        # typed or picked is a setting that carries to the next pack.
        self._auto_cover = ""
        self._auto_author = ""
        self._auto_title = ""
        # The covers this crop has already been asked for, by the try that drew them:
        # the models answer one picture the same way every time, so a second cover
        # comes from a different set of values, and each answer is kept to choose from.
        self._covers: dict[int, str] = {}
        self._variant = 0
        self._cover_from: Path | None = None
        # The picture the pack itself carries, when that is what the Image box was
        # filled with: a story's own cover, or the cover file a DAISY pack ships. It
        # is not a picture chosen in the user's place, so the run asks for none and
        # the converter finds it in the pack again.
        self._own_cover: Path | None = None
        # Where this pack's own pictures were copied, so the browse button can open on
        # them: the folder an archive was unpacked into is gone by the time it is asked.
        self._picture_dir: Path | None = None
        # Whether the pack carries a picture for its parts and not only one for its
        # cover. Only a story pack read back in does, and only for one of those is the
        # cover models' work on every picture worth offering.
        self._own_scenes = False
        # Whether the pack is already a story: a card picture and a sound for every one
        # of its parts. Such a pack is opened to be changed of format, so it keeps what
        # it carries unless it is asked not to.
        self._own_built = False
        # Whether the cover is kept as the pack carries it. The conversion is told from
        # here rather than from the tick, because the reading thread has no business
        # asking a window for anything.
        self._keeping_cover = bool(self.options["cover_original"])
        # Whether the pack carries a cover of its own at all, whatever the Image box
        # ended up showing: only such a pack has an original to keep.
        self._own_pack_cover: Path | None = None
        self._picture_count = 0
        # A picture the user picked with the browse button. It is named to the converter
        # as it is, even when it stands in the folder the lookups write into.
        self._picked_cover: Path | None = None
        # Whether the cover models are drawing right now. A run loads 180 MB of model,
        # so a second press while one is at work is refused, not queued.
        self._ai_running = False
        theme(root)
        set_icon(root)
        self.pack_var.trace_add("write", self._follow_pack)
        self.out_var.trace_add("write", lambda *_: self._show_paths())
        self.cover_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.title_var = tk.StringVar()
        # A looked-up cover has to stay on disk while the cards are drawn, so the
        # session keeps one folder for them and each lookup replaces the last.
        self._cover_dir: Path | None = None
        self._cover_job = 0
        # Which ask the newest cover answer answers: the pack's own metadata, the
        # words the user typed, or a link they pasted.
        self._cover_asked = "pack"
        # The run asked for while the Image box still held a link, kept until the
        # picture lands: one press of the button does the fetch and the conversion.
        self._cover_then = None
        self._spinning = False
        self._pack_title: str | None = None
        # What the pack's own reading gave the preview: how many parts it has at
        # chapter level, the first one's name, and the language its cards are lettered in.
        self._part_count: int | None = None
        self._part_title = ""
        self._part_code = ""
        self.story_language_keys: list[str | None] = [None, *LANGUAGES]
        self.crop_var = tk.StringVar(value=self.options["cover_crop"])
        self.cover_original_var = tk.BooleanVar(value=bool(self.options["cover_original"]))
        self.cover_audio_original_var = tk.BooleanVar(value=bool(self.options["cover_audio_original"]))
        self.format_var = tk.StringVar(value=self.options["format"])
        # The cover drawn at the frame's ratio: the file it came from, the player it
        # was drawn for, the zoom it was drawn at, the shape it was drawn to, whether the
        # pack's own picture is the one being kept, how it was filled, then the picture
        # and its size.
        self._crop_cover: (
            tuple[str, str, float, bool, float, float, float, bool, str, tuple[bytes, tuple[int, int]]] | None
        ) = None
        self._crop_photo: tk.PhotoImage | None = None
        # The card's lettering over that picture: everything it was drawn from, kept so
        # moving the frame does not redraw the same words.
        self._crop_osd: tuple[str, str, str, str, tuple[int, int], str, bool, bool] | None = None
        self._osd_photo: tk.PhotoImage | None = None
        self._crop_zoom_value = 1.0
        self._crop_aspect_value = 1.0
        self._crop_focus: tuple[float, float] | None = None
        self._crop_drag: tuple[int, int, tuple[float, float]] | None = None
        self._crop_redraw = None
        self.force_var = tk.BooleanVar(value=False)
        self.language_var = tk.StringVar(value=self.options["language"])
        self.cut = self.options["cut"]
        self.dropped: set[int] = set()
        self.dropped_source: Path | None = None
        self._pack_path: Path | None = None
        # The chapters window lists the parts at its own cut, so it has to follow a
        # cut the main window changes under it.
        self.chapter_list: ChapterList | None = None
        # A test run writes the story into a folder the app made and keeps it, so the
        # Save button can write that same pack without running the converter again.
        self._test_folder: Path | None = None
        self._test_key: tuple | None = None
        # The player a card test started, so the next test can silence it.
        self._card_player: subprocess.Popen | None = None
        # The runs the window was asked to keep for later, the window that lists them,
        # and the batch now running - which is what a Save press must not interrupt.
        self.jobs: list[jobs.Job] = []
        self.jobs_window: JobList | None = None
        # Where the one job being edited stood: the run added back goes into that place
        # rather than onto the end of the list.
        self._editing: int | None = None
        # Whether the list changed since it was last written to a file. Only a file keeps
        # a job, so an unsaved list is lost when the window closes.
        self._jobs_dirty = False
        # The window listing the stories a mounted card holds, and the machine it was
        # opened for: a different machine is a different card, so a different window.
        self.stories_windows: dict[str, CardStories] = {}
        self.stories_pick: StoryPick | None = None
        self._batch: list[jobs.Job] | None = None
        # The engine answer one batch asks for once, instead of once per job.
        self._batch_speech: tuple[str, bool] | None = None
        self._on_done = None
        self._labels: dict[str, tk.Widget] = {}
        # Every foldable section of the window, in the order they stand: the window
        # folds the others away when the one being opened will not fit the screen.
        self.cards: list[Card] = []
        # Which levels the opened pack's own outline can cut at, once it has been read.
        self.cut_levels: list[str] = []
        self._pick_mark_size = self._mark_size()
        self._pick_marks = {name: self._mark_photo(self._pick_mark_size, f"pick-{name}") for name in PICK_MARKS}
        # The button that opens a story teller's stories is the app opening a machine, not
        # picking a file, so it carries the app's own mark.
        self._pick_marks["teller"] = self._mark_photo(self._pick_mark_size)
        self._crop_width = self._crop_room()
        # Which archive box the second box is asked to show, read while the two boxes are
        # still being filled in, so it has to exist before the window is built.
        self._send_to: str | None = None
        self._build()
        self._show_paths()
        self._size_window()
        if self.frameless:
            self._take_system_bar()
        # Tk's own close button, Cmd-Q and the window manager all come through here, so
        # nothing closes the window without the work it holds being said first.
        root.protocol("WM_DELETE_WINDOW", self._quit)
        root.after(100, self._drain)
        # A card's stories are named by the lists the stores publish, and a machine that
        # has never run this app has none of them: they are fetched once, off the
        # window's thread, and kept afterwards.
        self._fetch_story_names()

    def t(self, key: str) -> str:
        return text(self.language_var.get(), key)

    def _label(self, parent: tk.Widget, key: str, **kwargs) -> ttk.Label:
        widget = ttk.Label(parent, text=self.t(key), **kwargs)
        self._labels[key] = widget
        return widget

    def _mark_photo(self, side: int, name: str = "icon") -> tk.PhotoImage | None:
        """The mark at the size a frame asks for. Tk cannot scale a photo image, so
        tools/make_icons.py writes one PNG for each mark and size the window draws."""
        path = ICON.parent / f"{name}-{side}.png"
        return tk.PhotoImage(master=self.root, file=str(path)) if path.is_file() else None

    def _mark_size(self) -> int:
        """A mark stands beside words, so it is taken at the size nearest the height of a
        line of them. Tk draws words from points, which a Retina screen doubles, and never
        scales a photo image, so one fixed mark reads small and optically high there."""
        linespace = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        return min(PICK_MARK_SIZES, key=lambda side: (abs(side - linespace), side))

    def _button(self, parent: tk.Widget, key: str, command, **kwargs) -> ttk.Button:
        widget = ttk.Button(parent, text=self.t(key), command=command, **kwargs)
        self._labels[key] = widget
        return widget

    def _check(self, parent: tk.Widget, key: str, variable, command=None, **kwargs) -> ttk.Checkbutton:
        widget = ttk.Checkbutton(parent, text=self.t(key), variable=variable, command=command, **kwargs)
        self._labels[key] = widget
        return widget

    def _pick_button(self, parent: tk.Widget, key: str, command, glyph: str) -> ttk.Button:
        """A button that opens something, drawn with the mark of the thing it picks:
        the book, a folder of them, the folder a story is written into, the machine
        that plays it."""
        widget = self._button(parent, key, command, compound="left")
        mark = self._pick_marks.get(glyph)
        if mark:
            widget.configure(image=mark)
        return widget

    def _card(
        self,
        parent: tk.Widget,
        key: str,
        row: int = 0,
        column: int = 0,
        sticky: str = "nsew",
        on_open: Callable[[], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> Card:
        card = Card(self, parent, key, on_open, on_close)
        card.grid(row=row, column=column, sticky=sticky, pady=(0, 8))
        self.cards.append(card)
        return card

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.root.bind("<ButtonPress-1>", self._press_drag, add="+")
        self.root.bind("<B1-Motion>", self._move_drag, add="+")
        self.root.bind("<ButtonRelease-1>", self._release_drag, add="+")

        # Everything the window carries - its top line, the three sections and the last
        # line - stands on one canvas with a bar at its edge. Opened together they are
        # taller than a laptop screen, and Tk cuts whatever hangs past the bottom of the
        # window. On one canvas the whole of it moves together, so a window shorter than
        # what it carries still reaches its last line.
        body = ttk.Frame(self.root)
        body.grid(row=0, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self._cards_canvas = tk.Canvas(body, highlightthickness=0, borderwidth=0, background=PAPER)
        self._cards_bar = ttk.Scrollbar(body, orient="vertical", command=self._cards_canvas.yview)
        self._cards_canvas.configure(yscrollcommand=self._cards_bar.set, yscrollincrement=1)
        self._cards_canvas.grid(row=0, column=0, sticky="nsew")
        grid = ttk.Frame(self._cards_canvas, padding=(12, 4))
        self._cards = grid
        self._cards_window = self._cards_canvas.create_window((0, 0), window=grid, anchor="nw")
        grid.bind("<Configure>", self._cards_fitted)
        self._cards_canvas.bind("<Configure>", self._canvas_fitted)
        # The wheel is asked for on the window, not on the canvas: a notch lands on
        # whichever widget is under the pointer, and Tk hands it to the window only after
        # the widget itself has had its turn. Bound on the canvas alone, a notch over a
        # card - which is most of the window - reached nothing.
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind(event, self._wheel_window, add="+")
        grid.columnconfigure(0, weight=1)

        # The window's own title block stands at the top left - the mark, the name with
        # its version, and what the window is for on the line under it. At the top right
        # stand the button that picks the book and the language the book is read in. The
        # two folders - where the packs are and where a story is written - are app
        # settings, so they are set with the others. The line under them has the whole
        # width of the window to be read in - a path is the one thing here that is never
        # short. Nothing is typed: a pack is dropped on the window or picked from a list.
        head = ttk.Frame(grid)
        head.grid(row=0, column=0, sticky="ew")
        self._head = head
        # The title card keeps its own width and the empty column between it and the
        # buttons is what grows; a window narrower than the two together gives the
        # buttons a line of their own under the card. `_fit_head` does that.
        head.columnconfigure(1, weight=1)
        self.bar = TitleBar(self, head)
        self.bar.grid(row=0, column=0, sticky="w")
        picks = ttk.Frame(head)
        picks.grid(row=0, column=2, sticky="e")
        self._picks = picks
        # Two lines, one under the other: the book to open, then the machine the story is
        # made for. Each column of the second line stands under the same column of the
        # first, so the two boxes share one left edge.
        self.pack_button = self._pick_button(picks, "browse_zip", self._pick_pack_file, "book")
        self.pack_button.grid(row=0, column=0, sticky="w")
        self._label(picks, "opt_story_language").grid(row=0, column=1, sticky="e", padx=(12, 6))
        self.story_language_box = ttk.Combobox(
            picks, values=self._story_language_labels(), state="readonly", width=LANGUAGE_WIDTH
        )
        self.story_language_box.grid(row=0, column=2, sticky="w")
        self.story_language_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_story_language())
        self._show_story_language()
        # The log has a window of its own, so its button stands at the top of the screen
        # rather than on the line that writes the story - that line is already as wide as
        # the window, and a small screen has nothing left to give it.
        self.log_button = self._button(picks, "log", self._show_log)
        self.log_button.grid(row=0, column=4, padx=(12, 0))
        self._label(picks, "format_label").grid(row=1, column=1, sticky="e", pady=(6, 0), padx=(12, 6))
        # The machine first, then the archive that machine reads: the two Lunii and the
        # two Flam exports hold the same story, so asking for the machine and then, only
        # where there is a choice, which of its archives to write.
        self.format_box = ttk.Combobox(picks, values=self.machine_names(), state="readonly")
        self.format_box.grid(row=1, column=2, sticky="w", pady=(6, 0))
        self.format_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_machine())
        self.archive_box = ttk.Combobox(picks, values=[], state="readonly")
        self.archive_box.grid(row=1, column=3, sticky="w", pady=(6, 0), padx=(8, 0))
        self.archive_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_archive())
        # The two things this window opens are the pack and the story teller, so their
        # buttons stand one under the other at the left edge of the head.
        self.stories_button = self._pick_button(picks, "stories_list", self._open_stories, "teller")
        self.stories_button.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self._show_formats()
        self._paths_line = ttk.Label(head, text="", style="Brand.TLabel")
        self._paths_line.grid(row=1, column=0, sticky="w", pady=(6, 0))

        # Three sections, each folding away under its own title: what the cards say out
        # loud, what the screen shows, and which parts of the book the story is made of.
        # The log is in none of them - it opens from its own button, in a window of its
        # own, as wide as a log line needs to be.
        # What a card says out loud stays in sight with the card shut: it is the answer
        # this window is mostly there to take.
        audio = self._card(grid, "page_audio", row=1)
        self.audio_card = audio
        self._label(audio.head, "opt_announce").grid(row=0, column=0, sticky="w")
        self.announce_keys = list(ANNOUNCE_MODES)
        self.announce_box = ttk.Combobox(audio.head, values=self.announce_names(), state="readonly", width=FIELD_WIDTH)
        self.announce_box.grid(row=1, column=0, sticky="w")
        self.announce_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_announce())
        self.announce_try_button = self._button(audio.head, "announce_try", self._try_announce)
        self.announce_try_button.grid(row=1, column=1, sticky="w", padx=(8, 0))
        # How long the opening is belongs inside the sentence that says a card plays one:
        # the box is the number the sentence asks for, and the sentence is put away whole
        # for every card that plays no opening.
        self.seconds_line = ttk.Frame(audio.head)
        self.seconds_line.grid(row=1, column=2, sticky="w", padx=(10, 0))
        self._label(self.seconds_line, "card_extract_first").pack(side="left")
        self.seconds_box = ttk.Entry(self.seconds_line, width=5)
        self.seconds_box.insert(0, f"{self.options['card_seconds']:.2f}")
        self.seconds_box.pack(side="left", padx=(6, 6))
        self._label(self.seconds_line, "card_extract_of").pack(side="left")
        for event in ("<Return>", "<FocusOut>"):
            self.seconds_box.bind(event, lambda _e: self._type_seconds())

        # A voice belongs to a language, and the box that picks one sits under Advanced;
        # what the cards would be read with instead is the answer the card is there to
        # take, so it is said on the open part of it, with the card shut.
        self.voice_warning = ttk.Label(audio.head, text="", style="Warn.TLabel")
        self.voice_warning.grid(row=2, column=0, sticky="w", pady=(6, 0))

        # A chapter that keeps its own recording leaves the card nothing to say before it,
        # so the tick that decides this stands with the box it empties.
        self.cover_audio_original_box = ttk.Checkbutton(
            audio.head,
            text=self.t("cover_audio_original"),
            variable=self.cover_audio_original_var,
            command=self._pick_cover_audio_original,
        )
        self.cover_audio_original_box.grid(row=3, column=0, sticky="w", pady=(6, 0))
        self._labels["cover_audio_original"] = self.cover_audio_original_box

        self._show_announce()

        # Everything else about the audio is two columns folded inside this card - what the
        # chapter cards are read with, and what the book is read with - rather than a
        # window that covers the screen it was opened from. The engine the cards speak
        # with, and the voice it reads with, are the first two rows of the column that
        # uses them, so the card keeps in sight only what a card says out loud.
        audio.body.columnconfigure(0, weight=1)
        self.speech_frame = ttk.Frame(audio.body)
        self.speech_frame.grid(row=0, column=0, sticky="ew")
        # Without a weighted column of its own the frame is only as wide as what it holds,
        # and the two cards inside it would sit at their own widths instead of sharing the
        # card's width with each other.
        self.speech_frame.columnconfigure(0, weight=1)
        self.speech = Speech(self, self.speech_frame)

        # The cover, its frame and the words drawn on it. The picture and the two things
        # a drag cannot do stay in sight with the card shut; the cover itself and the
        # card's lettering fold under it, as the two halves of the same answer.
        display = self._card(grid, "page_display", row=2)
        self.display_card = display
        display.body.columnconfigure(0, weight=1)

        # The picture and the words under it are one column: the advice is read against
        # the frame it describes, so it follows the frame's own bottom rather than the
        # tallest thing in the row.
        preview = ttk.Frame(display.head)
        preview.grid(row=0, column=0, sticky="n")
        self.crop_preview = preview

        # The frame the chosen player shows, drawn from the cover: drag it to move,
        # the wheel or the arrow keys to enlarge. What is inside here is what the story
        # carries, so the choice is made on the picture instead of described to it.
        self.crop_frame = tk.Canvas(
            preview, highlightthickness=0, cursor="fleur", takefocus=1, background=SUNK
        )
        self.crop_frame.pack(anchor="n")
        self._crop_item = self.crop_frame.create_image(0, 0, anchor="nw")
        # The card's own lettering, laid over the picture it will be drawn on.
        self._osd_item = self.crop_frame.create_image(0, 0, anchor="nw")
        self.crop_frame.bind("<ButtonPress-1>", self._grab_crop)
        self.crop_frame.bind("<B1-Motion>", self._drag_crop)
        self.crop_frame.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_crop_drag", None))
        # The wheel on the picture is the picture's own: it zooms and stops there, so the
        # same gesture does not also move the sections the picture stands in.
        self.crop_frame.bind("<MouseWheel>", self._wheel_crop)
        self.crop_frame.bind("<Button-4>", lambda event: self._wheel_crop(event, 1.25))
        self.crop_frame.bind("<Button-5>", lambda event: self._wheel_crop(event, 0.8))
        for key, step in (
            ("<KeyPress-Left>", (1, 0)),
            ("<KeyPress-Right>", (-1, 0)),
            ("<KeyPress-Up>", (0, 1)),
            ("<KeyPress-Down>", (0, -1)),
        ):
            self.crop_frame.bind(key, lambda event, move=step: self._step_crop(*move))
        self.crop_frame.bind("<KeyPress-plus>", lambda _e: self._zoom_crop(1.2))
        self.crop_frame.bind("<KeyPress-equal>", lambda _e: self._zoom_crop(1.2))
        self.crop_frame.bind("<KeyPress-minus>", lambda _e: self._zoom_crop(1 / 1.2))

        # Everything that changes what the frame shows stands beside it. Where the frame
        # lands on a tall cover is answered on the picture itself, by dragging it, so
        # this column carries the three things a drag cannot do: how far in, how wide,
        # and how far apart the lights and shadows are - and the two words a cover search needs.
        side = ttk.Frame(display.head)
        side.grid(row=0, column=1, sticky="n", padx=(12, 0))
        self.crop_side = side
        # A story pack carries its own cover, and a sound of its own for it. Asked to
        # keep them, the run takes both as the pack carries them. The frame's knobs stay
        # live under that tick: the picture the pack carries was drawn for another
        # player's screen, and moving, enlarging and reshaping it onto this one is
        # exactly what the tick cannot do for you.
        self.original_frame = ttk.Frame(side)
        self.cover_original_box = ttk.Checkbutton(
            self.original_frame,
            text=self.t("cover_original"),
            variable=self.cover_original_var,
            command=self._pick_cover_original,
        )
        self.cover_original_box.pack(anchor="w")
        self._labels["cover_original"] = self.cover_original_box
        self._label(side, "cover_crop_label").pack(anchor="w", pady=(10, 0))

        # The two knobs a drag cannot do: how far in, and how wide against the frame.
        # They share one grid, so the buttons of both rows stand on the same columns
        # whatever the two words are in the language the window is drawn in.
        knobs = ttk.Frame(side)
        knobs.pack(anchor="w", pady=(8, 0))

        # How far in the cover is taken: the two buttons step it the way the wheel does,
        # and the number between them is only what they reached, so it is written the
        # same way the row below writes its own.
        self._label(knobs, "crop_zoom").grid(row=0, column=0, sticky="w")
        self.crop_zoom_out = ttk.Button(knobs, text="−", width=3, command=lambda: self._zoom_crop(1 / 1.2))
        self.crop_zoom_out.grid(row=0, column=1, padx=(6, 0))
        self.crop_zoom_var = tk.StringVar()
        self.crop_zoom_label = ttk.Label(knobs, textvariable=self.crop_zoom_var, width=5, anchor="center")
        self.crop_zoom_label.grid(row=0, column=2, padx=2)
        self.crop_zoom_in = ttk.Button(knobs, text="+", width=3, command=lambda: self._zoom_crop(1.2))
        self.crop_zoom_in.grid(row=0, column=3)
        self._show_crop_zoom()

        # How wide the picture stands against the frame: a cover drawn for one player's
        # screen is reshaped a notch at a time to fit another's, so this row is the two
        # buttons and the number they reach, with nothing to type in it.
        self._label(knobs, "crop_aspect").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.crop_aspect_out = ttk.Button(knobs, text="−", width=3, command=lambda: self._step_crop_aspect(-1))
        self.crop_aspect_out.grid(row=1, column=1, padx=(6, 0))
        self.crop_aspect_var = tk.StringVar()
        self.crop_aspect_label = ttk.Label(knobs, textvariable=self.crop_aspect_var, width=5, anchor="center")
        self.crop_aspect_label.grid(row=1, column=2, padx=2)
        self.crop_aspect_in = ttk.Button(knobs, text="+", width=3, command=lambda: self._step_crop_aspect(1))
        self.crop_aspect_in.grid(row=1, column=3)
        self._show_crop_aspect()

        # Whether the card carries its on-screen lettering at all: switched off, the
        # card and the frame showing it are the plain cover. It stands with the knobs
        # that change what the frame shows, on the line that never folds away, so the
        # answer is reached with the picture in sight and redrawn on it at once.
        self.osd_var = tk.BooleanVar(value=bool(self.options["card_osd"]))
        self.osd_box = ttk.Checkbutton(
            side, text=self.t("card_osd"), variable=self.osd_var, command=self._pick_card_osd
        )
        self._labels["card_osd"] = self.osd_box
        self.osd_box.pack(anchor="w", pady=(10, 0))

        # How far apart the picture's lights and shadows are pulled, and how high the
        # whole picture sits. The player's screen is small and its greys are not a
        # monitor's, so a cover that reads on this one can be mud on that one. The two
        # are read together - one spreads the greys, the other moves them all up or
        # down - so they stand side by side rather than one under the other.
        levels = ttk.Frame(side)
        levels.pack(anchor="w", pady=(10, 0))

        contrast = ttk.Frame(levels)
        contrast.pack(side="left", padx=(0, 14))
        self._label(contrast, "contrast").pack(anchor="w")
        self.contrast_var = tk.IntVar(value=int(round(100 * float(self.options["card_contrast"]))))
        self.contrast_box = ttk.Scale(
            contrast,
            from_=50,
            to=150,
            orient="horizontal",
            length=150,
            variable=self.contrast_var,
            command=lambda _value: self._pick_contrast(),
        )
        self.contrast_box.pack(anchor="w", pady=(2, 0))

        luminosity = ttk.Frame(levels)
        luminosity.pack(side="left")
        self._label(luminosity, "luminosity").pack(anchor="w")
        self.luminosity_var = tk.IntVar(value=int(round(100 * float(self.options["card_luminosity"]))))
        self.luminosity_box = ttk.Scale(
            luminosity,
            from_=50,
            to=150,
            orient="horizontal",
            length=150,
            variable=self.luminosity_var,
            command=lambda _value: self._pick_luminosity(),
        )
        self.luminosity_box.pack(anchor="w", pady=(2, 0))
        self.cover_var.trace_add("write", lambda *_: self._cover_changed())

        # When none of the catalogues has the book, the two words the user types are the
        # search, so the boxes and the button that reads them stay in sight with the card
        # shut. The two engines that only open a browser are a second line rather than a
        # wider one: a row this wide would push the log off the window.
        words = ttk.Frame(side)
        words.pack(anchor="w", pady=(10, 0))
        self._label(words, "cover_author").pack(side="left")
        ttk.Entry(words, textvariable=self.author_var, width=12).pack(side="left", padx=(6, 12))
        self._label(words, "cover_book_title").pack(side="left")
        ttk.Entry(words, textvariable=self.title_var, width=16).pack(side="left", padx=(6, 12))
        self.cover_search_button = self._button(words, "cover_search_app", self._search_words)
        self.cover_search_button.pack(side="left")

        # Turning the picture inside out is a thing a grey screen does, so the box is
        # only put out next to the format that has one. It stands with the knobs that
        # change the picture rather than in the card that only says where a card's
        # words go: the inversion changes what the frame shows, and the frame is never
        # folded away.
        self.negative_var = tk.BooleanVar(value=bool(self.options["card_negative"]))
        self.negative_box = ttk.Checkbutton(
            side, text=self.t("card_negative"), variable=self.negative_var, command=self._pick_negative
        )
        self._labels["card_negative"] = self.negative_box
        self.negative_hint = self._label(side, "card_negative_hint", wraplength=360)

        # A Lunii card is three tones on a black ground, which a photograph is not. The
        # models redraw the picture the frame kept - the crop and the zoom are already
        # the user's - and the Advanced page holds the knobs of that redrawing.
        tools = ttk.Frame(side)
        self.ai_cover_frame = tools
        self.ai_cover_button = self._button(tools, "cover_auto", self._ai_cover)
        self.ai_cover_button.pack(side="left")
        self.cover_back_button = self._button(tools, "cover_back", lambda: self._cover_step(-1))
        self.cover_back_button.pack(side="left", padx=(6, 0))
        self.cover_next_button = self._button(tools, "cover_next", lambda: self._cover_step(1))
        self.cover_next_button.pack(side="left", padx=(6, 0))
        self.ai_advanced_button = self._button(tools, "cover_advanced", self._ai_advanced)
        self.ai_advanced_button.pack(side="left", padx=(6, 0))
        self.ai_cover_hint = self._label(side, "cover_auto_hint", wraplength=360)
        self._show_negative()
        self._show_cover_tools()
        self._show_original_tools()

        # The words that explain the knobs read after the picture they describe, so they
        # sit under it, as wide as it is, rather than beside it.
        self._label(preview, "crop_hint", wraplength=self._crop_width - 24, justify="center").pack(
            anchor="center", pady=(8, 0)
        )

        # Which picture the cards are drawn from.
        cover = self._card(display.body, "cover_section", sticky="ew")
        self.cover_card = cover
        cover.body.columnconfigure(1, weight=1)
        self._label(cover.body, "cover_label").grid(row=0, column=0, sticky="w")
        self.cover_entry_box = ttk.Entry(cover.body, textvariable=self.cover_var, width=FIELD_WIDTH)
        self.cover_entry_box.grid(row=1, column=0, sticky="w")
        self.cover_entry_box.bind("<Return>", self._cover_typed)
        self.cover_entry_box.bind("<FocusOut>", self._cover_typed)
        self._button(cover.body, "browse_cover", self._pick_cover).grid(row=1, column=1, sticky="w", padx=(6, 0))
        # A lookup takes a second or two on its own thread, and four services are
        # asked before the answer says there is nothing: the window has to say it is
        # waiting, and let the user call it off. It gets the line under the box -
        # the wheel, its sentence and the Stop button are wider than the box is.
        cover_wait = ttk.Frame(cover.body)
        cover_wait.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.cover_spin = Wheel(cover_wait)
        self.cover_note = self._label(cover_wait, "cover_searching")
        self.cover_stop = self._button(cover_wait, "cover_stop", self._stop_cover)
        engines = ttk.Frame(cover.body)
        engines.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._label(engines, "cover_search_on").pack(side="left")
        self._button(engines, "cover_search_ddg", lambda: self._search_cover("ddg")).pack(side="left", padx=(6, 0))
        self._button(engines, "cover_search_google", lambda: self._search_cover("google")).pack(
            side="left", padx=(4, 0)
        )
        # What the card is lettered with, read as the card will read: the line first,
        # then the line under it.
        osd = self._card(display.body, "card_text_section", row=1, sticky="ew")
        self.osd_card = osd
        self._label(osd.body, "card_text_label").grid(row=0, column=0, sticky="w")
        self._label(osd.body, "card_at_label").grid(row=0, column=1, sticky="w", padx=(14, 0))
        self.card_text_box = ttk.Combobox(osd.body, state="readonly", width=22)
        self.card_text_box.grid(row=1, column=0, sticky="w")
        self.card_text_box.bind("<<ComboboxSelected>>", lambda _e: self._choose_card_text())
        self.card_number_at_box = ttk.Combobox(osd.body, state="readonly", width=18)
        self.card_number_at_box.grid(row=1, column=1, sticky="w", padx=(14, 0))
        self.card_number_at_box.bind("<<ComboboxSelected>>", lambda _e: self._choose_card_at("card_number_at"))
        self._label(osd.body, "card_text_next").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.card_title_box = ttk.Combobox(osd.body, state="readonly", width=22)
        self.card_title_box.grid(row=3, column=0, sticky="w")
        self.card_title_box.bind("<<ComboboxSelected>>", lambda _e: self._choose_card_title())
        self.card_title_at_box = ttk.Combobox(osd.body, state="readonly", width=18)
        self.card_title_at_box.grid(row=3, column=1, sticky="w", padx=(14, 0))
        self.card_title_at_box.bind("<<ComboboxSelected>>", lambda _e: self._choose_card_at("card_title_at"))
        # The tick that doubles the name's lettering stands under the box that chooses
        # the name, so it reads as a second setting of that same line.
        self.card_title_big_var = tk.BooleanVar(value=bool(self.options["card_title_big"]))
        self.card_title_big_box = ttk.Checkbutton(
            osd.body,
            text=self.t("card_title_big"),
            variable=self.card_title_big_var,
            command=self._pick_card_title_big,
        )
        self._labels["card_title_big"] = self.card_title_big_box
        self.card_title_big_box.grid(row=4, column=0, sticky="w", pady=(6, 0))
        self._show_card_text()
        # A part's own words on screen is a thing a big screen does, so this box is
        # only live next to the two formats whose screen can hold a sentence.
        self.captions_var = tk.BooleanVar(value=bool(self.options["captions"]))
        self.captions_box = ttk.Checkbutton(
            osd.body, text=self.t("captions"), variable=self.captions_var, command=self._pick_captions
        )
        self._labels["captions"] = self.captions_box
        self.captions_box.grid(row=5, column=0, sticky="w", pady=(10, 0))
        # The capital tick stands under the tick that asks for the sentence picture, so
        # it reads as a second setting of that same picture.
        self.captions_upper_var = tk.BooleanVar(value=bool(self.options["captions_upper"]))
        self.captions_upper_box = ttk.Checkbutton(
            osd.body,
            text=self.t("captions_upper"),
            variable=self.captions_upper_var,
            command=self._pick_captions_upper,
        )
        self._labels["captions_upper"] = self.captions_upper_box
        self.captions_upper_box.grid(row=6, column=0, sticky="w")
        self._label(osd.body, "captions_warning", style="Warn.TLabel", wraplength=440).grid(
            row=7, column=0, sticky="w", pady=(2, 0)
        )

        # Which parts of the book the story is made of. The level the book is cut at
        # stays in sight with the card shut: it decides how many parts there are, and the
        # preview's card is numbered for them.
        parts = self._card(
            grid, "chapters", row=3, on_open=self._open_chapters, on_close=self._close_chapters
        )
        self.chapters_card = parts
        self._label(parts.head, "cut_level").grid(row=0, column=0, sticky="w")
        self.cut_keys = list(CUT_LEVELS)
        self.cut_box = ttk.Combobox(parts.head, values=self._cut_labels(), state="readonly", width=14)
        self.cut_box.grid(row=1, column=0, sticky="w")
        self.cut_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_cut(self._cut_chosen()))
        self._show_cut()

        # Where the story waits for OK, on the line that never folds: both answers are
        # about how the parts play one after the other, which is what this card decides.
        # Without autoplay there is nothing to choose: such a story waits at its
        # chapters, however it was cut.
        self.autoplay_var = tk.BooleanVar(value=bool(self.options["autoplay"]))
        self.autoplay_box = ttk.Checkbutton(
            parts.head, text=self.t("opt_autoplay"), variable=self.autoplay_var, command=self._choose_autoplay
        )
        self.autoplay_box.grid(row=1, column=1, sticky="w", padx=(12, 0))
        self._labels["opt_autoplay"] = self.autoplay_box
        self.pause_keys = list(PAUSE_LEVELS)
        self._label(parts.head, "opt_pause").grid(row=0, column=2, sticky="w", padx=(12, 0))
        self.pause_box = ttk.Combobox(parts.head, values=self.pause_names(), state="readonly", width=12)
        self.pause_box.grid(row=1, column=2, sticky="w", padx=(12, 0))
        self.pause_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_pause())
        self._show_pause()

        self.cut_counts = ttk.Label(parts.body, text=self.t("cut_hint"))
        self.cut_counts.grid(row=0, column=0, sticky="w")
        # The parts are drawn here, not in a window of their own: the level, how many
        # parts it gives and the parts themselves read as one answer, top to bottom.
        self.chapters_table = ttk.Frame(parts.body)
        self.chapters_table.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        parts.body.columnconfigure(0, weight=1)
        self._label(parts.body, "chapters_hint").grid(row=2, column=0, sticky="w", pady=(4, 0))

        # The last line, in the order the work is asked for: which machine the story is
        # for, a look at it before it is written, the settings, whether an old story may
        # be replaced, then the button that writes it. The wheel that says the work is
        # running stands at the line's right end, as tall as the button it answers.
        controls = ttk.Frame(grid)
        controls.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self._controls = controls
        # This line is the widest thing in the window, and a small screen is narrower
        # than it asks to be. Grid gives ground only to the columns it weights, so the
        # empty column before the wheel is the one that gives way: the buttons and the
        # wheel keep the size they ask for, and the gap between them is the first thing
        # to go on a narrow one.
        controls.columnconfigure(5, weight=1)
        # The three that start work are one row of choices, so they are one width: a
        # uniform group of columns gives each of them the width of the widest request.
        # The button that writes the story is told apart by its colour, not by standing
        # bigger. The two job buttons are a pair matched to each other rather than to
        # the three, so keeping a run costs the line two buttons, not five.
        for column in (0, 1, 2):
            controls.columnconfigure(column, uniform="work")
        for column in (3, 4):
            controls.columnconfigure(column, uniform="jobs")
        self.test_button = self._button(controls, "test_story", self._test_story)
        self.test_button.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.options_button = self._button(controls, "options", self._open_options)
        self.options_button.grid(row=0, column=1, sticky="ew", padx=(0, 12))
        self.save_button = self._button(controls, "save", self._start, style="Work.TButton")
        self.save_button.grid(row=0, column=2, sticky="ew", padx=(0, 12))
        self.jobs_add_button = self._button(controls, "jobs_add", self._add_job)
        self.jobs_add_button.grid(row=0, column=3, sticky="ew", padx=(0, 12))
        self.jobs_list_button = self._button(controls, "jobs_list", self._open_jobs)
        self.jobs_list_button.grid(row=0, column=4, sticky="ew", padx=(0, 12))
        # The wheel is read as the button's own state, so it stands as tall as it is.
        self.progress = Wheel(controls, max(WORK_WHEEL, self.save_button.winfo_reqheight()))
        self.progress.grid(row=0, column=6, padx=(12, 0))
        # Whether an old story may be replaced is the one field on this line whose words
        # are long enough to make the whole line wider than a small screen, so it reads
        # on a line of its own under the buttons instead of being crushed to nothing.
        self.force_box = ttk.Checkbutton(
            controls, text=self.t("overwrite"), variable=self.force_var
        )
        self._labels["overwrite"] = self.force_box
        self.force_box.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self._card_mount: Path | None = None
        self._send_hint = ""
        self._running = False
        # How the last round ended, at the bottom right of the window, on the same line as
        # the box that answers an overwrite. The errors themselves are written out again
        # in the log window; this line only says what to do next.
        self._report_line = ttk.Label(
            controls, text="", justify="right", anchor="se", wraplength=REPORT_WIDTH
        )
        self._report_line.grid(row=1, column=3, columnspan=4, sticky="e", pady=(6, 0))
        self._show_save()

        # Every control the format decides between now exists.
        self._show_cover()
        self._show_crop()
        self._show_negative()
        self._show_cover_tools()
        self._show_captions()

        # The log keeps a window of its own: a conversion says one line per part, and a
        # line broken into three reads as three things that went wrong. It is shut until
        # its button is pressed, and closing it only hides it - what it wrote stays.
        self.log_window = tk.Toplevel(self.root)
        self.log_window.title(self.t("log"))
        self.log_window.protocol("WM_DELETE_WINDOW", self.log_window.withdraw)
        set_icon(self.log_window)
        self.log_window.columnconfigure(0, weight=1)
        self.log_window.rowconfigure(0, weight=1)
        self.log_view = tk.Text(
            self.log_window,
            height=18,
            width=96,
            state="disabled",
            wrap="word",
            background=SUNK,
            foreground=INK,
            selectbackground=NAVY,
            selectforeground="#ffffff",
            relief="flat",
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=ACCENT,
            padx=8,
            pady=6,
        )
        self.log_view.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(self.log_window, command=self.log_view.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_view.configure(yscrollcommand=scroll.set)
        # An error has to be picked out of a page of progress lines, in the frame
        # itself and again in the report that closes each round.
        bold = tkfont.Font(font=self.log_view.cget("font") or "TkFixedFont")
        bold.configure(weight="bold")
        self.log_view.tag_configure("error", foreground=ALERT, font=bold)
        self.log_view.tag_configure("report", foreground=INK, font=bold)
        # The detailed log is fine print: ffmpeg's command lines are long, and they
        # should not read like the progress lines they sit under.
        self.log_view.tag_configure("detail", foreground=MUTED)
        self.log_window.withdraw()
        self._errors: list[str] = []
        self._last_report: tuple[int, int, str] | None = None

        # The name of the app along the bottom edge, where it is read last instead of
        # crowding the work above it; the window's own band sits at its right end.
        hint = self.t("drop_hint") if DND_FILES else self.t("drop_unavailable")
        self._append(hint)

        if DND_FILES:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)

    def _relabel(self) -> None:
        self.root.title(f"{self.t('app_title')} {__version__}")
        self.log_window.title(self.t("log"))
        for key, widget in self._labels.items():
            widget.configure(text=self.t(key))
        self.bar.relabel()
        self._show_story_language()
        for card in self.cards:
            card.relabel()
        self._show_formats()
        self._show_save()
        self._show_announce()
        self._show_pause()
        self._show_cut()
        self._show_card_text()
        self._show_crop()
        self._show_report()
        if self.jobs_window is not None:
            self.jobs_window.relabel()
        for page in self.stories_windows.values():
            page.relabel()
        if self.stories_pick is not None:
            self.stories_pick.relabel()
        self._rebuild_speech()
        if not DND_FILES:
            self._append(self.t("drop_unavailable"))

    def bar_controls(self) -> list[str]:
        """The buttons the window's own band has to draw.

        With the system bar there the window has its buttons already, so the band is
        the mark, the name and what the window is for. Only a frameless window needs
        buttons of its own, and only macOS gets a frameless window: the bar can be
        hidden there without handing the window back to the app.
        """
        if not self.frameless:
            return []
        return ["hide", "zoom", "close"]

    def bar_action(self, key: str) -> None:
        {"hide": self._hide_window, "zoom": self._zoom_window, "close": self._close_window}[key]()

    def _hide_window(self) -> None:
        try:
            self.root.state("iconic")
        except tk.TclError:
            self.root.withdraw()

    def _zoom_window(self) -> None:
        """Maximise, or put back the size the window had before it was maximised.

        Tk has no one way to do it. Windows and macOS have a `zoomed` state; X11 takes
        a `-zoomed` attribute but no window manager is bound to honour it, so there the
        window is sized to the screen by hand.
        """
        if self._maximised:
            self._maximised = False
            for undo in (
                lambda: self.root.state("normal"),
                lambda: self.root.attributes("-zoomed", False),
            ):
                with contextlib.suppress(tk.TclError):
                    undo()
            self.root.geometry(self._restore_geometry)
            return
        self._restore_geometry = self.root.geometry()
        self._maximised = True
        if self.windowingsystem == "x11":
            self.root.geometry(
                f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0"
            )
            return
        try:
            self.root.state("zoomed")
        except tk.TclError:
            with contextlib.suppress(tk.TclError):
                self.root.attributes("-zoomed", True)

    def _close_window(self) -> None:
        chapters.stop_preview(self._card_player)
        self.speech._close()
        self.root.destroy()

    def set_frameless(self, on: bool) -> None:
        if system_bar_kept():
            on = False
        if on == self.frameless:
            return
        self.frameless = on
        if on:
            self._take_system_bar()
        else:
            self._give_system_bar()
        # A window manager decides what decorations a window gets when it maps it, so
        # the change only shows once the window has been mapped again.
        self.root.withdraw()
        self.root.update()
        self.root.deiconify()
        self.bar.frameless = on
        self.bar.redraw()

    def _crop_room(self) -> int:
        """How wide the crop frame may be on this screen.

        The frame is the one part of the window that grows on its own. Kept inside the
        height the screen gives, it never pushes the buttons below the fold of the
        sections it stands in.
        """
        return max(CROP_MIN, min(CROP_WIDTH, self.root.winfo_screenheight() - CROP_ROOM))

    def _size_window(self) -> None:
        """Open the window at a size of its own, in the middle of the screen.

        Tk hands the window manager the size its widgets asked for and lets it decide
        what to do with it. Left untold the AppImage's window came up a small square;
        told once, before the window is on screen, the manager still answers with a size
        of its own — its bar, a panel along the edge of the screen — and Tk lays the
        widgets out in the room the window was given, which is where the column on the
        right gets cut. So the size is asked for again after every resize the window is
        given while it settles, and never after: from then on the user's own size stands.
        """
        self.root.update_idletasks()
        self._fit_window()
        self.root.bind("<Configure>", self._refit, add="+")
        self.root.bind("<Configure>", self._refit_bar, add="+")
        self.root.after(REFIT_SETTLE, self._settled)

    def _settled(self) -> None:
        """The window has the size it asked for: from here the user's own size stands, and
        the canvas answers for every change they make to it."""
        self._settling = False
        self._fit_canvas()

    def _refit(self, _event: tk.Event) -> None:
        """Ask again for the room the widgets want, while the window is still settling."""
        if not self._settling or self._maximised:
            return
        self.root.after(REFIT_WAIT, self._fit_window)

    def _fit_head(self, room: int) -> None:
        """Lay the top line out in the width the window has.

        The card keeps its width and the buttons keep theirs. A window narrower than the
        two together gives the buttons a line of their own under the card: the card is
        sized for the room its words need, and squeezing it under that spills them out of
        the card itself, which is the one thing on this line the user only reads.
        """
        wrapped = self.bar.winfo_reqwidth() + self._picks.winfo_reqwidth() > room
        if wrapped != self._head_wrapped:
            self._head_wrapped = wrapped
            row = 1 if wrapped else 0
            for widget in (self._picks, self._paths_line):
                widget.grid_forget()
            self._picks.grid(
                row=row,
                column=0 if wrapped else 2,
                columnspan=3 if wrapped else 1,
                sticky="e",
                pady=(6, 0) if wrapped else 0,
            )
            self._paths_line.grid(row=row + 1, column=0, sticky="w", pady=(6, 0))
        width = max(BAR_MIN_WIDTH, min(BAR_WIDTH, room))
        if int(self.bar.cget("width")) != width:
            self.bar.configure(width=width)

    def _canvas_fitted(self, _event: tk.Event) -> None:
        self._fit_canvas()

    def _fit_canvas(self, width: int | None = None) -> None:
        """Lay the body out in the width the canvas has, and the top line in the same.

        The window keeps the size the user gave it; only what stands inside it is laid out
        again, so a window dragged narrow never spills the card's words out of the card.

        While the window is still settling it is being resized to fit, and the widths it is
        on its way through are not the one it will keep: a top line laid out for one of
        them is a top line taken back a moment later. _fit_window then hands the width it
        is asking the window to be, bar strip already taken off it.
        """
        if width is None:
            if self._settling:
                return
            width = self._cards_canvas.winfo_width()
        self._cards_canvas.itemconfigure(self._cards_window, width=width)
        if width > HEAD_PADDING:
            self._fit_head(width - HEAD_PADDING)

    def _cards_fitted(self, _event: tk.Event) -> None:
        """What the canvas can reach is whatever its content asks for, however it changed."""
        self._cards_canvas.configure(scrollregion=self._cards_canvas.bbox("all"))
        self._show_bar_for(self.root.winfo_height())

    def _refit_bar(self, _event: tk.Event) -> None:
        """A window the user made shorter than what it carries has to reach the rest of it.

        The size the user gave the window stands; only the bar is decided again, so a
        window opened tall and then dragged short is not left with content no part of it
        can be got at.
        """
        self._show_bar_for(self.root.winfo_height())

    def _show_bar_for(self, height: int) -> None:
        """Whether the content is taller than the window holding it, right now.

        While the window is still settling it is being resized to fit, so a bar asked for
        between two of those sizes is a bar that would be taken back a moment later.
        """
        if self._settling or not self.root.winfo_ismapped():
            return
        self._show_cards_bar(self._cards.winfo_reqheight() > height)

    def _show_cards_bar(self, needed: bool) -> None:
        """The bar stands only when there is something to reach: a bar that never moves is
        a strip of the window doing nothing."""
        if needed and self._cards_bar.winfo_manager() != "grid":
            self._cards_bar.grid(row=0, column=1, sticky="ns")
        elif not needed and self._cards_bar.winfo_manager() == "grid":
            self._cards_bar.grid_forget()

    def _wheel_window(self, event: tk.Event) -> None:
        """A notch anywhere on the window moves it, unless it landed on something the
        wheel already moves: a list, the log, a slider, or the cover under the pointer."""
        if isinstance(event.widget, WHEEL_OWN_WIDGETS):
            return
        self._wheel_cards(event)

    def _wheel_cards(self, event: tk.Event) -> None:
        """The wheel moves the sections, wherever on them it lands. macOS reports a notch
        as 1 unit and Windows as 120; X11 sends buttons 4 and 5."""
        if event.delta:
            notches = -event.delta / (1 if sys.platform == "darwin" else 120)
        else:
            notches = -1 if event.num == 4 else 1
        self._cards_canvas.yview_scroll(int(notches) * WHEEL_NOTCH, "units")

    def _asked_width(self) -> int:
        """What the body asks to be wide.

        A canvas answers with its own size, which is nothing at all until it is drawn on,
        so the width is read off what stands on it: the widest of them, and the top line
        kept whole on one line.
        """
        # The bar's own strip is asked for too: it appears the moment the window is
        # shorter than what it carries, and the top line must not be pushed onto a second
        # line just because it did.
        return (
            max(self._cards.winfo_reqwidth(), BAR_WIDTH + self._picks.winfo_reqwidth() + HEAD_PADDING)
            + self._cards_bar.winfo_reqwidth()
        )

    def _fit_window(self) -> None:
        self.root.update_idletasks()
        screen = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        room = (screen[0] - 2 * WINDOW_MARGIN, screen[1] - 2 * WINDOW_MARGIN)
        # The width the window ends up with decides whether the top line stands on one line
        # or two, and the shape the line takes changes what the body asks to be wide. Asked
        # once the two answers disagree: the window is made one width and its top line laid
        # out for another. Each pass lays the line out for the width just chosen and asks
        # again, until the width asked for is the width given.
        width = 0
        for _ in range(4):
            asked = min(max(self._asked_width(), min(MIN_WIDTH, room[0])), room[0])
            if asked == width:
                break
            width = asked
            self._fit_head(width - HEAD_PADDING)
            self.root.update_idletasks()
        # The window asks for the height its whole content asks for, but never past the
        # screen: on Windows 10 a window taller than the screen cannot be dragged far
        # enough up to show what hangs above it. What does not fit is scrolled instead of
        # cut away.
        need = self._cards.winfo_reqheight()
        height = min(max(need, min(MIN_HEIGHT, room[1])), room[1])
        bar = need > height
        self._show_cards_bar(bar)
        # The body and the top line are laid out in what the window has left once the bar
        # took its strip. While the window is settling nothing else does it: the sizes it is
        # on its way through are not the one it will keep.
        self._fit_canvas(width - (self._cards_bar.winfo_reqwidth() if bar else 0))
        if (width, height) == (self.root.winfo_width(), self.root.winfo_height()):
            return
        self.root.minsize(min(MIN_WIDTH, width), min(MIN_HEIGHT, height))
        if self._placed:
            spec = f"{width}x{height}+{self.root.winfo_x()}+{self.root.winfo_y()}"
        else:
            self._placed = True
            x = max(0, (screen[0] - width) // 2)
            y = max(0, (screen[1] - height) // 2)
            spec = f"{width}x{height}+{x}+{y}"
        self.root.geometry(spec)
        # Tk maps a window at the size its widgets asked for, whatever size was asked
        # for before the map: on a screen narrower than the window wants, that size is
        # the wider one, and the window snaps back to it. Asked again once the map has
        # been done, the size holds.
        self.root.update_idletasks()
        if (self.root.winfo_width(), self.root.winfo_height()) != (width, height):
            self.root.geometry(spec)

    def _take_system_bar(self) -> None:
        """Take the system bar away, where Tk can do it and leave the window managed.

        `system_bar_kept` keeps the bar everywhere else: Tk's other way is
        `overrideredirect`, which unmanages the window — no iconify, no resize borders,
        and on X11 no place in the taskbar either.
        """
        if sys.platform == "darwin":
            try:
                self.root.attributes("-titlebar", False)
                return
            except tk.TclError:
                pass
        self.root.overrideredirect(True)

    def _give_system_bar(self) -> None:
        if sys.platform == "darwin":
            with contextlib.suppress(tk.TclError):
                self.root.attributes("-titlebar", True)
        self.root.overrideredirect(False)

    def _open_options(self) -> None:
        Options(self)

    def _open_chapters(self) -> None:
        """Draw the parts the chosen level gives, in the card the user just opened."""
        if self.chapter_list is not None:
            return
        source = self._typed_path(self.pack_var)
        if source is None or not source.exists():
            # The card stays open: a card that folds back under the user's own click is
            # the behaviour this window was asked to stop.
            self._append("ERROR: choose a DAISY pack first")
            return
        ChapterList(self, source, self.chapters_table)

    def _close_chapters(self) -> None:
        """Shutting the card gives up the pack it was reading and the part it was playing."""
        if self.chapter_list is not None:
            self.chapter_list._close()

    def _cut_labels(self) -> list[str]:
        """The levels this window's language names, in the order this book can be cut at them."""
        return [self.t(f"cut_{level}") for level in self.cut_keys]

    def _cut_chosen(self) -> str:
        labels = self._cut_labels()
        try:
            return self.cut_keys[labels.index(self.cut_box.get())]
        except ValueError:
            return self.cut

    def _show_cut(self) -> None:
        """The levels the opened pack can actually cut at. Until its outline is in hand
        there is nothing to answer with, so the box stays shut rather than offering a
        level this book may not have."""
        self.cut_box.configure(values=self._cut_labels())
        self.cut_box.set(self.t(f"cut_{self.cut}"))
        self.cut_box.state(["!disabled"] if self.cut_levels else ["disabled"])

    def _offer_levels(self, rows: list[chapters.LevelInfo]) -> None:
        """Open the levels the pack's own outline can cut at, and drop the rest.

        A level that gives no more parts than the one above it only repeats that level,
        so the pack has nothing to cut at there. The audio is never asked.
        """
        available: list[str] = []
        parts = 0
        for row in rows:
            if row.parts > parts:
                available.append(row.level)
                parts = row.parts
        self.cut_levels = available
        if self.cut not in available:
            # A level the pack cannot cut at falls back to the coarser one beside it. A
            # book whose outline has no paragraph layer should open at chapters, not at
            # the sentence level nobody asked for.
            coarser = [level for level in available if CUT_LEVELS.index(level) < CUT_LEVELS.index(self.cut)]
            self.cut = coarser[-1] if coarser else available[0]
            self.options["cut"] = self.cut
            settings.save(self.options)
        self.cut_keys = available
        self._show_cut()
        self.cut_counts.configure(
            text="   ".join(
                f"{self.t(f'cut_{row.level}')} {row.parts} ({chapters.format_seconds(row.each)})"
                for row in rows
            )
        )

    def _choose_cut(self, level: str) -> None:
        """A different level is a different book: the old part numbers mean nothing."""
        if level == self.cut:
            return
        self.cut = level
        self.options["cut"] = level
        settings.save(self.options)
        self.dropped = set()
        if level != "chapter":
            # A book cut below its chapters is cut that finely to be read through: its
            # parts run on their own and the story stops at the end of a chapter.
            self.options["autoplay"] = True
            self.autoplay_var.set(True)
            self._show_pause()
        self._show_cut()
        self._show_crop()
        if self.chapter_list is not None:
            self.chapter_list._recut(level)

    def _press_drag(self, event: tk.Event) -> None:
        """Take hold of the window where nothing is being used.

        A window that can be taller than the screen is only readable if it can be moved:
        the space around the fields, the line under the buttons and a card's own padding
        are the handle. A field, a button or a picture is being aimed at, so it is left
        alone.
        """
        if isinstance(event.widget, ttk.Labelframe) or not isinstance(event.widget, self.DRAGGED):
            return
        self._drag = (event.x_root - self.root.winfo_rootx(), event.y_root - self.root.winfo_rooty())

    def _move_drag(self, event: tk.Event) -> None:
        if self._drag is None:
            return
        x = max(0, event.x_root - self._drag[0])
        # The top edge is allowed past the top of the screen, where the screen's own bar
        # is: a window taller than the screen is read by dragging it up and down, and the
        # part that hangs above is the part that would otherwise never be reachable. A
        # strip stays on the screen so the window can be taken hold of again.
        y = max(self.DRAG_KEEP - self.root.winfo_height(), event.y_root - self._drag[1])
        self.root.geometry(f"+{x}+{y}")

    def _release_drag(self, _event: tk.Event) -> None:
        self._drag = None

    def _settings_key(self) -> tuple:
        """Everything a run reads from the window. Two runs with the same key write
        the same story, so the second one is not worth waiting for."""
        announce = self.announce()
        return (
            str(self._typed_path(self.pack_var) or ""),
            str(self._typed_path(self.cover_var) or ""),
            self.cut,
            self.format_var.get(),
            self.crop_var.get() or "center",
            self._crop_zoom_value,
            self._crop_focus,
            self._crop_aspect_value,
            self.negative_var.get(),
            self.captions_wanted(),
            self.captions_upper_wanted(),
            ",".join(str(number) for number in sorted(self.dropped)),
            announce.mode,
            announce.seconds,
            announce.language,
            announce.autoplay,
            announce.show_total,
            announce.engine,
            announce.voice,
            announce.command,
            announce.python,
            announce.clip,
            announce.device,
            announce.speed,
            announce.show_title,
            announce.number_at,
            announce.title_at,
            announce.title_big,
            float(self.options["card_contrast"]),
            float(self.options["card_luminosity"]),
            bool(self.options["cover_scenes"]),
            self.cover_original_var.get(),
            self.cover_audio_original_var.get(),
        )

    def _test_story(self) -> None:
        """Convert into a folder the app made, play it there, and keep it for Save.

        Nothing of the user's is touched: the output folder stays as it is until the
        Save button is pressed.
        """
        if self._batch is not None:
            return
        if self._cover_pending(self._test_story):
            return
        picked = self._sources()
        if picked is None:
            return
        source, cover = picked

        # A test played since the last change needs no converter: the pack the player
        # just showed is still the story this window would write, and re-building it to
        # play it again is the whole wait.
        if (
            self._test_key is not None
            and self._test_key == self._settings_key()
            and self._test_folder is not None
            and self._test_folder.is_dir()
        ):
            self._tested(0, self._test_folder)
            return

        if self._test_folder is not None:
            shutil.rmtree(self._test_folder, ignore_errors=True)
        self._test_folder = Path(tempfile.mkdtemp(prefix="daisy2telmi-test-"))
        self._test_key = None
        self._on_done = lambda code, folder=self._test_folder: self._tested(code, folder)
        self._convert(source, self._test_folder, cover, True)

    def _tested(self, code: int, folder: Path | None) -> None:
        """Open the player on the story a test just wrote, and remember its settings."""
        if code != 0 or folder is None or not folder.is_dir():
            return
        story = emulator.find_story(folder)
        if story is None:
            self._append("ERROR: the test wrote no story to play")
            return
        self._test_key = self._settings_key()
        self.emulator = Emulator(self, story)

    def _copy_tested(self, out_dir: Path) -> bool:
        """Write the pack the player just showed into the output folder as it stands."""
        try:
            for entry in sorted(self._test_folder.iterdir()):
                target = out_dir / entry.name
                if entry.is_dir():
                    if target.is_dir() and any(target.iterdir()) and not self.force_var.get():
                        self._append(
                            f"ERROR: {OVERWRITE}: {target} holds a story. "
                            "Tick the overwrite box to replace it"
                        )
                        return False
                    shutil.copytree(entry, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(entry, target)
        except OSError as exc:
            self._append(f"ERROR: {exc.filename or out_dir} could not be overwritten: {exc.strerror or exc}")
            return False
        return True

    def speech_language(self) -> str:
        """What the cards fall back to: the language picked on the speech page, else the window's own."""
        return self.options["speech_language"] or self.options["language"]

    def story_code(self) -> str:
        """The language this book's cards are written and spoken in: the one pinned on the
        story language box, else the one its own pack was read as, else the window's own."""
        return self.options["speech_language"] or self._part_code or self.options["language"]

    def _story_language_label(self, code: str | None) -> str:
        """One line of the story language box. Auto names the language the opened
        pack was read as, so the box says what it is about to do rather than leaving
        it to be guessed."""
        if code is not None:
            return f"{code} - {LANGUAGES[code].name}"
        if self._part_code in LANGUAGES:
            return f"{self.t('speech_auto')} — {LANGUAGES[self._part_code].name}"
        return self.t("speech_auto")

    def _story_language_labels(self) -> list[str]:
        return [self._story_language_label(code) for code in self.story_language_keys]

    def _show_story_language(self) -> None:
        self.story_language_box.configure(values=self._story_language_labels())
        self.story_language_box.set(self._story_language_label(self.options["speech_language"]))

    def _show_book_language(self) -> None:
        """Redraw everything the book's own language decides: the words offered for the
        card's first line, and the voices offered to read the card out loud.

        Both are drawn from the last answer, so a new book has to be written over them
        whether its pack has been read yet or not.
        """
        self._show_card_text()
        self.speech._show_language()

    def _choose_story_language(self) -> None:
        """Pin the book's language, or leave it to the pack.

        The cards, the words drawn on them and the voice that reads them all follow
        this one answer: a French book on an English machine needs a French card."""
        labels = self._story_language_labels()
        try:
            chosen = self.story_language_keys[labels.index(self.story_language_box.get())]
        except ValueError:
            chosen = None
        self.options["speech_language"] = chosen
        settings.save(self.options)
        self._show_story_language()
        self._show_book_language()
        self._show_crop()

    def announce(self) -> Announce:
        number_at, title_at = self._card_at()
        return Announce(
            mode=self.options["announce"],
            seconds=self.options["card_seconds"],
            language=self.speech_language(),
            auto_language=self.options["speech_language"] is None,
            autoplay=self.options["autoplay"],
            pause_after=self.options["pause_after"],
            show_total=self.options["card_total"],
            show_word=self.options["card_word"],
            show_title=self.options["card_title"],
            show_osd=bool(self.options["card_osd"]) and not self._keeping_cover,
            number_at=number_at,
            title_at=title_at,
            title_big=self._card_title_big(),
            contrast=float(self.options["card_contrast"]),
            luminosity=float(self.options["card_luminosity"]),
            engine=self.options["tts"],
            voice=self.options["voice"],
            command=self.options["command"],
            python=self.options["python"],
            clip=self.options["clip"],
            device=self.options["device"],
            speed=self.options["speed"],
            expression=self.options["expression"],
            read_engine=self.options["read_tts"],
            read_voice=self.options["read_voice"],
            read_clip=self.options["read_clip"],
            read_device=self.options["read_device"],
            read_speed=self.options["read_speed"],
            read_expression=self.options["read_expression"],
        )

    def _follow_pack(self, *_: object) -> None:
        """A new book is a new book: the part numbers the last one's dropped parts
        point at mean nothing here, the same as a different cut level.

        The Chapters card is not shut by opening another pack, so its rows are the
        one place the window still shows the book it no longer holds.
        """
        pack = self._typed_path(self.pack_var)
        if pack != self._pack_path:
            self.dropped.clear()
            self.dropped_source = pack
            self._pack_path = pack
            if self.chapter_list is not None:
                self.chapter_list._repack(pack)
        self._show_paths()

    def _show_paths(self) -> None:
        """What the three buttons picked, read under them.

        The paths are not typed anywhere, so this line is the only place the window
        says which book it holds and where its story will be written.
        """
        # A path is read from its end, so a long one loses its front rather than the
        # part that says where things are.
        room = (PATH_READ - 3) // 2
        picked = [str(self._typed_path(self.pack_var) or ""), str(self._out_dir())]
        parts = [part if len(part) <= room else "…" + part[-room:] for part in picked if part]
        self._paths_line.configure(text=" → ".join(parts))

    def _start_dir(self, current: str = "", at: Path | None = None) -> str:
        """Where a file list opens: the folder the pack's own pictures were copied to, then
        the folder the field already names, then the folder the last list ended in, then the
        one named in the options, then home.

        The folder named in the options is where the first list of a fresh install opens.
        Once the user has been somewhere, that is where the next one opens: a list that
        keeps returning to a folder the user left is a list that ignores where they work.
        """
        if at is not None and at.is_dir():
            return str(at)
        typed = current.strip()
        if typed:
            named = Path(typed).expanduser()
            folder = named if named.is_dir() else named.parent
            if folder.is_dir():
                return str(folder)
        for remembered in (self.options.get("last_dir"), self.options.get("input_dir")):
            if remembered and Path(remembered).is_dir():
                return str(remembered)
        return str(Path.home())

    def _browse(
        self, key: str, current: str, pick: str, at: Path | None = None, name: str = "", option: str = ""
    ) -> str:
        """Open the app's own file list and wait for it, as Tk's dialogs do.

        The folder it was last showing is kept, whether or not something was
        chosen: the next one opens where the user was looking.

        `option` names which folder box this list was answering for. Given, the folder
        the list was left in joins the list that box offers again, so a folder worked
        in from a file list is picked out of a box next time instead of retyped.
        """
        window = Browser(self, title=self.t(key), folder=Path(self._start_dir(current, at)), pick=pick, name=name)
        chosen = window.run()
        self._remember_dir(window.current, option)
        return chosen

    def _remember_dir(self, folder: Path, option: str = "") -> None:
        if folder.is_dir():
            self.options["last_dir"] = str(folder)
            if option:
                settings.remember_folder(self.options, option, folder)
            settings.save(self.options)

    def _pick_pack_file(self) -> None:
        path = self._browse("browse_zip", self.pack_var.get(), "file", option="input_dir")
        if path:
            self._open_pack(Path(path))

    def _open_pack(self, pack: Path) -> None:
        """The pack the window opens is asked for first: a second one takes the place of
        the one it holds, and of everything set up for it. Choosing the same file again is
        the same pack, so it is not asked for twice."""
        opened = self._opened_pack()
        if opened is not None and opened.resolve() != pack.resolve() and not self._may_replace("browse_zip"):
            return
        self.pack_var.set(str(pack))
        self._find_cover()

    def _opened_pack(self) -> Path | None:
        """The pack the window holds, or nothing when it holds none that is there."""
        opened = self._typed_path(self.pack_var)
        return opened if opened is not None and opened.exists() else None

    def _may_replace(self, title_key: str) -> bool:
        """Whether the window may drop the pack it holds - for another pack, or for the
        settings a job was kept with. The cover picked for that pack, the parts left out
        of it and the level its book was cut at all go with it, and nothing keeps them."""
        opened = self._opened_pack()
        if opened is None:
            return True
        return messagebox.askokcancel(self.t(title_key), self.t("pack_replace").format(pack=opened.name))

    def _quit(self) -> None:
        """Closing the window drops what only ever existed for the pack it has open, and
        the jobs kept since the list was last written to a file. The pack on the disk and
        every saved option stay where they are; only the window's own work goes, so it is
        said before the window closes."""
        lost = [line for line in (self._pack_work(), self._jobs_work()) if line]
        if lost and not messagebox.askokcancel(self.t("quit_title"), "\n".join(lost)):
            return
        self.root.destroy()

    def _pack_work(self) -> str:
        """What the window set up for the pack it holds, or nothing when it holds none.
        The framing counts only when it was moved: a picture left where the fit put it
        costs nothing to lose."""
        opened = self._opened_pack()
        if opened is None:
            return ""
        moved = (
            self.dropped
            or self._editing is not None
            or self._typed_path(self.cover_var) is not None
            or self._crop_zoom_value != 1.0
            or self._crop_focus is not None
            or self._crop_aspect_value != 1.0
        )
        return self.t("quit_pack").format(pack=opened.name) if moved else ""

    def _jobs_work(self) -> str:
        """The kept jobs, when no file holds them. Saving is the only way a job outlives
        the window, so an untouched list is not a loss worth asking about."""
        if not self._jobs_dirty or not self.jobs:
            return ""
        return self.t("quit_jobs").format(count=len(self.jobs))

    def _find_cover(self) -> None:
        """Read the pack, and offer the cover of the print book it was read from.

        A 2.02 audio pack carries no picture, but its metadata names the book's
        ISBN, and four services hold the cover for it between them. The answer
        arrives on its own thread: a lookup that takes a second should not stop
        the window from drawing. A cover the user already typed is never
        replaced, and the cover the last pack's lookup found is dropped before
        this one asks. The pack is read on that thread whatever the Image box
        holds, because the card the preview draws is drawn from the pack.
        """
        pack = self._typed_path(self.pack_var)
        self._cover_job += 1
        self._pack_title = None
        self._part_count, self._part_title, self._part_code = None, "", ""
        # A new book has its own outline: the levels the last one could cut at are not
        # offered again until this one has been read, and neither is the language a
        # language box was set to for the last book.
        self.cut_levels, self.cut_keys = [], list(CUT_LEVELS)
        if self.options["speech_language"] is not None:
            self.options["speech_language"] = None
            settings.save(self.options)
        self.cut_counts.configure(text=self.t("cut_hint"))
        self._show_cut()
        self._show_story_language()
        self._show_book_language()
        self._spin_off()
        self._drop_lookup()
        if pack is None or not pack.exists():
            return
        typed = bool(self.cover_var.get().strip())
        self._cover_asked = "pack"
        if not typed:
            self._spin_on()
        # A pack is read whole before the window can letter its card, and a big one takes
        # long enough that the window looked like it had stopped answering.
        self.progress.start(12)
        threading.Thread(
            target=self._cover_lookup,
            args=(pack, self._cover_job, self._cover_dest(self._cover_job), typed),
            daemon=True,
        ).start()
        self._show_crop()

    def _drop_lookup(self) -> None:
        """Clear what the previous pack's lookup filled in.

        A cover, an author and a title the services gave were found for one book.
        The next pack gets its own. A box the user typed into or pointed at holds
        their own choice, and is left where they put it.
        """
        # The keep-original tick writes the pack's own picture into the Image box itself,
        # so that picture is not the box's "auto" value and would survive into the next
        # pack: it has to be named here too, or a new pack opens on the last one's cover.
        kept = str(self._own_pack_cover) if self._own_pack_cover is not None else ""
        self._own_cover = None
        self._picked_cover = None
        self._picture_dir = None
        self._own_scenes = False
        self._own_built = False
        self._own_pack_cover = None
        # The two frame knobs were set against the picture that pack went with, so the next
        # pack is offered the frame's own shape at no zoom rather than the last book's framing.
        self._crop_zoom_value = 1.0
        self._crop_aspect_value = 1.0
        self._show_crop_zoom()
        self._show_crop_aspect()
        if self.cover_var.get() in (self._auto_cover, kept):
            self._auto_cover = ""
            self.cover_var.set("")
        for box, name in ((self.author_var, "_auto_author"), (self.title_var, "_auto_title")):
            if box.get() == getattr(self, name):
                setattr(self, name, "")
                box.set("")

    def _spin_on(self) -> None:
        """Show the wheel, the word about it and the way to call it off."""
        if self._spinning:
            return
        self._spinning = True
        self.cover_spin.pack(side="left", padx=(6, 0))
        self.cover_note.pack(side="left", padx=(6, 0))
        self.cover_stop.pack(side="left", padx=(6, 0))
        self.cover_spin.start()

    def _spin_off(self) -> None:
        if not self._spinning:
            return
        self._spinning = False
        self.cover_spin.stop()
        self.cover_spin.pack_forget()
        self.cover_note.pack_forget()
        self.cover_stop.pack_forget()

    def _stop_cover(self) -> None:
        """Call the lookup off.

        The thread is already asked and cannot be recalled, so the lookup is
        stopped by number: the answer it posts carries the number it started with,
        and raising the current number makes that answer an old one.
        """
        self._cover_job += 1
        self._spin_off()
        self._append(self.t("cover_stopped"))

    def _cover_lookup(self, pack: Path, job: int, dest: Path, typed: bool) -> None:
        """Read the pack's own metadata off the worker thread, then post the picture back.

        The pack is read once and answers three questions: what the book is called, which
        the cover services search for; how many parts it has and what the first one is
        named, which is what the preview's card is lettered with; and how many parts each
        cut level gives, which is what the window offers to cut at.
        """
        book = None
        own_cover: Path | None = None
        own_grey = False
        shipped: Path | None = None
        try:
            with open_pack(pack) as opened:
                books = {}
                for level in CUT_LEVELS:
                    try:
                        books[level] = extract(opened, level)
                    except Exception as exc:  # a level that reads badly must not hide the ones that read
                        log.warning("%s gives nothing cut at %s: %s", pack.name, level, exc)
                book = books[min(books, key=CUT_LEVELS.index)] if books else None
                # The pack's own pictures are something extra the book comes with: a copy
                # that cannot be made leaves the window with the book and no cover, rather
                # than with nothing at all.
                try:
                    if isinstance(opened, StoryPack):
                        player = story_reader.player_of(opened)
                        own_grey = player == "lunii"
                        log.info("already a story: it was written for %s", PLAYER[player])
                        own_cover = self._pack_pictures(
                            opened.root,
                            dest.parent,
                            (book.cover if book else None) or opened.cover,
                        )
                        self._own_scenes = self._picture_count > 1
                        # A story's silent stages - the screens that only offer a choice -
                        # carry no sound of their own by design. The pack is already a
                        # story when it carries a picture per part and sounds for the
                        # parts that speak, not for every one of its stages.
                        self._own_built = bool(
                            self._own_scenes
                            and book is not None
                            and book.chapters
                            and any(chapter.segments for chapter in book.chapters)
                        )
                    else:
                        shipped = self._pack_pictures(opened.root, dest.parent)
                except Exception as exc:  # noqa: BLE001 - any picture failure leaves the book standing
                    log.warning("%s gave no picture of its own: %s", pack.name, exc)
        except Exception as exc:
            log.warning("nothing read from %s: %s", pack.name, exc)
        # Whatever the search ends up showing, this is the picture the pack carries, and
        # the one the two "keep the original" boxes are offered for.
        self._own_pack_cover = own_cover if own_cover is not None else shipped
        if book is not None:
            code = card_language(self.announce(), book)[0]
            self.events.put(
                (
                    "pack",
                    job,
                    len(book.chapters),
                    part_title(book.chapters[0].title, code) if book.chapters else "",
                    code,
                )
            )
            self.events.put(("levels", job, chapters.describe_levels(books)))
        try:
            # A story already carries the picture its cards were drawn over, and each
            # part keeps the one on the card it is read from, so that pack is asked for
            # no cover at all. The Lunii draws its pictures in greys, which read badly
            # on a colour screen: for one of those the print cover is looked for first,
            # and the pack's own answers only when the search found nothing. A pack that
            # ships the print book's cover among its own files is asked for none either:
            # its folder is nearer than any service, and holds the book's own picture.
            carried = own_cover if own_cover is not None and not own_grey else None
            own = carried if carried is not None else shipped
            search = None if own is not None or typed or book is None else covers.find(book, dest)
            found = own if own is not None else (search if search is not None else own_cover)
        except Exception as exc:  # a suggestion is worth nothing here: it must never break the window
            log.warning("no cover lookup for %s: %s", pack.name, exc)
            found = None
        title, author = (book.title, book.author or "") if book is not None else ("", "")
        self.events.put(
            (
                "cover",
                job,
                "" if found is None else str(found),
                title,
                author,
                found is not None and found in (own_cover, shipped),
            )
        )

    def _pack_pictures(self, root: Path, at: Path, named: Path | None = None) -> Path | None:
        """Copy the pictures a pack's own folder holds into a folder that outlives it, and
        answer with the cover among them.

        The folder an archive was unpacked into - and the one a `.lif` cover was redrawn
        into - are deleted once the pack has been read, so a picture taken from either has
        to land where the Image box can keep pointing at it and the browse button can open
        on the rest. `named` is the cover to answer with when the caller already knows which
        picture that is; otherwise it is whichever of the pack's files calls itself a cover.

        A Flam story's cards are `.lif`, which nothing but the launcher's own format can
        open, so each is redrawn as a PNG on the way in: the preview, the crop frame and
        ffmpeg all read the PNG and none of them reads the `.lif`.
        """
        folder = at / "pack"
        shutil.rmtree(folder, ignore_errors=True)
        copies: dict[Path, Path] = {}
        for entry in covers.pictures(root) + covers.lif_pictures(root):
            target = folder / entry.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            if entry.suffix.lower() == ".lif":
                try:
                    target = images.lif_png(entry, target.parent, target.stem)
                except images.ImageError as exc:
                    log.warning("%s", exc)
                    continue
            else:
                shutil.copyfile(entry, target)
            copies[entry.resolve()] = target
        cover: Path | None = None
        if named is not None and named.is_file():
            # The cover a story names is one of its own pictures, which the scan above has
            # usually already copied. Copying it again would count it twice, and a story
            # carrying a single cover would then look like one carrying a card per part.
            # A `.lif` that the redraw above refused is no cover at all.
            cover = copies.get(named.resolve())
            if cover is None and named.suffix.lower() != ".lif":
                cover = folder / named.name
                shutil.copyfile(named, cover)
                copies[named.resolve()] = cover
        if not folder.is_dir():
            return None
        self._picture_dir = folder
        self._picture_count = len(copies)
        if cover is not None:
            return cover
        found = covers.in_pack(folder)
        if found is not None:
            log.info("cover: the pack's own %s", found.name)
        return found

    def _search_words(self) -> None:
        """Ask the catalogues for the two words the boxes hold, and take their answer
        back into the Image box.

        The services answer for the book the words name, not for the pack, so a
        title the pack got wrong - a folder name, a producer's truncation - is
        corrected by typing the real one and asking again here.
        """
        title = self.title_var.get().strip()
        if not title:
            return
        self._cover_job += 1
        job = self._cover_job
        self._cover_asked = "words"
        dest = self._cover_dest(job)
        self._spin_on()
        words = covers.Words(title, self.author_var.get().strip())
        threading.Thread(target=self._words_lookup, args=(words, job, dest), daemon=True).start()

    def _cover_dest(self, job: int) -> Path:
        """One name per lookup, so two lookups run in a row cannot write over each other."""
        if self._cover_dir is None:
            self._cover_dir = Path(tempfile.mkdtemp(prefix="daisy2telmi-cover-"))
        return self._cover_dir / f"cover-{job}.jpg"

    def _words_lookup(self, words: covers.Words, job: int, dest: Path) -> None:
        try:
            found = covers.find(words, dest)
        except Exception as exc:
            log.warning("no cover for %r: %s", words.title, exc)
            found = None
        self.events.put(("cover", job, "" if found is None else str(found), words.title, words.author))

    def _cover_typed(self, _event: object = None) -> None:
        """Fetch the link the Image box was just given.

        The box takes a file or a web address, so a pasted link has to become a
        picture before the frame, the cards or the story can use it.
        """
        if is_link(self.cover_var.get().strip()):
            self._use_cover_link()

    def _cover_pending(self, then) -> bool:
        """True when the Image box holds a link rather than a file.

        A link is fetched like any other cover - on a worker thread, with the wheel
        turning - so the run asked for here waits for the answer instead of running
        without a picture. One press of the button then does both.
        """
        if not is_link(self.cover_var.get().strip()):
            return False
        self._cover_then = then
        self._use_cover_link()
        return True

    def _use_cover_link(self) -> None:
        """Fetch the picture a pasted link points at, on the same thread a lookup runs on."""
        url = self.cover_var.get().strip()
        if not is_link(url):
            return
        self._cover_job += 1
        job = self._cover_job
        self._cover_asked = "link"
        dest = self._cover_dest(job)
        self._spin_on()
        threading.Thread(target=self._link_lookup, args=(url, job, dest), daemon=True).start()

    def _link_lookup(self, url: str, job: int, dest: Path) -> None:
        try:
            found = covers.link(url, dest)
        except Exception as exc:
            log.warning("no picture at %s: %s", url, exc)
            found = None
        self.events.put(("cover", job, "" if found is None else str(found), "", ""))

    def _search_cover(self, engine: str) -> None:
        """Open an image search on the two words the boxes hold: the book's author
        and its title. Neither engine gives a picture back to the app, so the user
        saves one and points the Image box at it."""
        words = " ".join(part for part in (self.author_var.get(), self.title_var.get()) if part.strip())
        if not words:
            pack = self._typed_path(self.pack_var)
            words = self._pack_title or (pack.stem if pack is not None else "")
        if not words.strip():
            return
        query = quote_plus(words.strip())
        url = (
            f"https://duckduckgo.com/?q={query}&iax=images&ia=images"
            if engine == "ddg"
            else f"https://www.google.com/search?tbm=isch&q={query}"
        )
        # The link is written whatever the machine did with it: a search that opens
        # nothing still leaves a link to open by hand.
        log.info("image search: %s", url)
        if not open_url(url):
            log.warning("no browser opened: copy the link above into one")

    def _out_dir(self) -> Path:
        """Where a story is written: the folder the Output button picked, or the home folder
        when nothing was picked. Nothing picked is not an error worth stopping a run for."""
        return self._typed_path(self.out_var) or Path.home()

    def _pick_cover(self) -> None:
        path = self._browse("browse_cover", self.cover_var.get(), "file", self._picture_dir)
        if path:
            self._own_cover = None
            self._picked_cover = Path(path)
            self.cover_var.set(path)

    def card_text_names(self) -> list[str]:
        """The card's first line, written the way a card writes it: the word for the
        part or no word, the total or no total."""
        card = self.card_word().upper()
        return [f"{card} 1", f"{card} 1/20", "1", "1/20"]

    def card_word(self) -> str:
        """The story's own word for a part of it: the language the pack was read as,
        or the one the user pinned over it."""
        return LANGUAGES.get(self.story_code(), LANGUAGES["en"]).card

    def card_title_names(self) -> list[str]:
        """What the line under the number holds."""
        return [self.t("card_text_none"), self.t("card_text_title")]

    def _show_card_text(self) -> None:
        names = self.card_text_names()
        self.card_text_box.configure(values=names)
        self.card_text_box.set(names[self._card_text_index()])
        titles = self.card_title_names()
        self.card_title_box.configure(values=titles)
        self.card_title_box.set(titles[1 if self.options["card_title"] else 0])
        lettered = self.cards_lettered() and self.osd_var.get()
        for box in (self.card_text_box, self.card_title_box):
            box.configure(state="readonly" if lettered else "disabled")
        for key in ("card_text_label", "card_text_next"):
            self._labels[key].configure(foreground=INK if lettered else MUTED)
        self._show_card_at()

    def card_at_names(self, apart_from: str | None = None) -> list[str]:
        """The nine places a card's lettering can sit, in this window's language.

        A line is never offered the place the other line holds: two lines at one
        place draw on top of each other.
        """
        return [self.t(f"card_at_{place}") for place in self._card_places(apart_from)]

    def _card_places(self, apart_from: str | None = None) -> list[str]:
        return [place for place in images.CARD_PLACES if place != apart_from]

    def _card_at(self) -> tuple[str, str]:
        """The two places the boxes show and the cards are lettered at."""
        return images.card_places(self._saved_at("card_number_at"), self._saved_at("card_title_at"))

    def _saved_at(self, key: str) -> str:
        saved = self.options[key]
        if saved in images.CARD_PLACES:
            return saved
        return images.CARD_NUMBER_PLACE if key == "card_number_at" else images.CARD_TITLE_PLACE

    def _show_card_at(self) -> None:
        number, title = self._card_at()
        lettered = self.cards_lettered() and self.osd_var.get()
        self.card_number_at_box.configure(values=self.card_at_names())
        self.card_number_at_box.set(self.t(f"card_at_{number}"))
        self.card_title_at_box.configure(values=self.card_at_names(number))
        self.card_title_at_box.set(self.t(f"card_at_{title}"))
        self.card_number_at_box.configure(state="readonly" if lettered else "disabled")
        self._labels["card_at_label"].configure(foreground=INK if lettered else MUTED)
        # A card lettering no title has no title to place, nor to make bigger.
        named = lettered and self.options["card_title"]
        self.card_title_at_box.state(["!disabled"] if named else ["disabled"])
        self.card_title_big_box.state(["!disabled"] if named else ["disabled"])

    def _choose_card_at(self, key: str) -> None:
        box = self.card_number_at_box if key == "card_number_at" else self.card_title_at_box
        other = "card_title_at" if key == "card_number_at" else "card_number_at"
        self.options["card_number_at"], self.options["card_title_at"] = self._card_at()
        places = self._card_places() if key == "card_number_at" else self._card_places(self.options["card_number_at"])
        place = places[[self.t(f"card_at_{one}") for one in places].index(box.get())]
        if place == self.options[other]:
            # The two lines trade places rather than draw over each other.
            self.options[other] = self.options[key]
        self.options[key] = place
        settings.save(self.options)
        self._show_card_text()
        self._show_crop()

    def _card_text_index(self) -> int:
        """Which of the four shapes the saved word and total make."""
        word, total = bool(self.options["card_word"]), bool(self.options["card_total"])
        return (0 if word else 2) + (1 if total else 0)

    def _choose_card_text(self) -> None:
        index = self.card_text_names().index(self.card_text_box.get())
        self.options["card_word"] = index < 2
        self.options["card_total"] = index in (1, 3)
        settings.save(self.options)
        self._show_crop()

    def _choose_card_title(self) -> None:
        self.options["card_title"] = self.card_title_names().index(self.card_title_box.get()) == 1
        settings.save(self.options)
        self._show_card_at()
        self._show_crop()

    def _pick_card_title_big(self) -> None:
        self.options["card_title_big"] = self.card_title_big_var.get()
        settings.save(self.options)
        self._show_crop()

    def announce_names(self) -> list[str]:
        """Every thing a card can say, by the name this window's language gives it."""
        return [self.t(ANNOUNCE_KEYS[mode]) for mode in self.announce_keys]

    def _show_announce(self) -> None:
        """Refill the box in this language, and put the extract length away for every
        pattern that plays no extract."""
        names = self.announce_names()
        self.announce_box.configure(values=names)
        chosen = self.options["announce"]
        self.announce_box.set(names[self.announce_keys.index(chosen) if chosen in self.announce_keys else 0])
        # A playlist's interlude is always spoken: it has no card to play an opening on.
        # A chapter that keeps its own recording leaves the card nothing to say either.
        keeping = self.cover_audio_original_var.get()
        plays = chosen == "snippet" and self.format_var.get() in CARD_FORMATS and not keeping
        if plays:
            self.seconds_line.grid()
        else:
            self.seconds_line.grid_remove()
        self.announce_box.configure(state="disabled" if keeping else "readonly")
        self._labels["opt_announce"].configure(foreground=INK if not keeping else MUTED)
        # A silent card has nothing to hear.
        self.announce_try_button.state(["disabled"] if chosen == "off" or keeping else ["!disabled"])

    def _choose_announce(self) -> None:
        self.options["announce"] = self.announce_keys[self.announce_names().index(self.announce_box.get())]
        settings.save(self.options)
        self._show_announce()
        # A card that says nothing has no missing voice to report.
        self._show_voice_warning()

    def pause_names(self) -> list[str]:
        """Where a story can stop for OK, by the name this window's language gives it."""
        return [self.t(f"pause_{mode}") for mode in self.pause_keys]

    def _show_pause(self) -> None:
        """Refill the box in this language, and grey it out where it asks nothing."""
        names = self.pause_names()
        self.pause_box.configure(values=names)
        chosen = self.options["pause_after"]
        self.pause_box.set(names[self.pause_keys.index(chosen) if chosen in self.pause_keys else 0])
        asked = bool(self.options["autoplay"])
        self.pause_box.configure(state="readonly" if asked else "disabled")
        self._labels["opt_pause"].configure(foreground=INK if asked else MUTED)

    def _choose_autoplay(self) -> None:
        self.options["autoplay"] = bool(self.autoplay_var.get())
        settings.save(self.options)
        self._show_pause()

    def _choose_pause(self) -> None:
        self.options["pause_after"] = self.pause_keys[self.pause_names().index(self.pause_box.get())]
        settings.save(self.options)

    def _card_seconds(self) -> float:
        try:
            value = float(self.seconds_box.get().strip().replace(",", "."))
        except ValueError:
            return float(settings.DEFAULTS["card_seconds"])
        low, high = CARD_SECONDS_LIMITS
        return min(max(value, low), high)

    def _type_seconds(self) -> None:
        self.options["card_seconds"] = self._card_seconds()
        self.seconds_box.delete(0, "end")
        self.seconds_box.insert(0, f"{self.options['card_seconds']:.2f}")
        settings.save(self.options)

    def _try_announce(self) -> None:
        """Hear one card of this book, made the way the story will make it.

        The part is picked at random: a book's first part is usually front matter,
        and a test that always played it would never be heard.
        """
        source = self._typed_path(self.pack_var)
        if source is None or not source.exists():
            self._append("ERROR: choose a DAISY pack first")
            return
        self.announce_try_button.state(["disabled"])
        threading.Thread(target=self._card_try, args=(source,), daemon=True).start()

    def _card_try(self, source: Path) -> None:
        announce = self.announce()
        try:
            with open_pack(source) as pack:
                book = extract(pack, self.cut)
                kept = [
                    (number, chapter)
                    for number, chapter in enumerate(book.chapters, start=1)
                    if number not in self.dropped
                ]
                if not kept:
                    raise chapters.ChapterError("this pack has no chapter left to listen to")
                number, chapter = random.choice(kept)
                announce = replace(announce, language=card_language(announce, book)[0])
                dest = Path(tempfile.mkdtemp(prefix="daisy2telmi-card-")) / "card.mp3"
                if chapter.card_audio is not None and announce.mode != "off":
                    # A pack whose own cards speak carries that sound, and the card keeps
                    # it: the test plays what the machine would play, not a new sentence.
                    log.info("card %d: the pack's own %s", number, chapter.card_audio.name)
                    audio.render((AudioSegment(chapter.card_audio),), dest)
                elif announce.mode == "snippet":
                    audio.render(chapter.segments, dest, limit=announce.seconds)
                else:
                    phrase = announce.phrase(number, len(book.chapters), chapter.title)
                    if phrase is None:
                        raise chapters.ChapterError("this card says nothing to hear")
                    tts.synthesize(
                        phrase,
                        announce.language,
                        dest,
                        engine=announce.engine,
                        voice=announce.voice,
                        command=announce.command,
                        python=announce.python,
                        clip=announce.clip,
                        device=announce.device,
                        speed=announce.speed,
                        expression=announce.expression,
                    )
            self.events.put(("card", dest))
        except Exception as exc:  # a pack that will not open, or a voice that will not speak
            log.error("%s", exc)
            self.events.put(("card", None))

    def _announced(self, path: Path | None) -> None:
        self.announce_try_button.state(["!disabled"])
        if path is None:
            return
        chapters.stop_preview(self._card_player)
        self._card_player = chapters.open_preview(path)

    def _pick_contrast(self) -> None:
        self.options["card_contrast"] = self.contrast_var.get() / 100
        settings.save(self.options)
        self._crop_cover = None
        self._show_crop()

    def _pick_luminosity(self) -> None:
        self.options["card_luminosity"] = self.luminosity_var.get() / 100
        settings.save(self.options)
        self._crop_cover = None
        self._show_crop()

    def machine_names(self) -> list[str]:
        """The machines a story can be made for, by the name this language gives them."""
        return [self.t(f"machine_{machine}") for machine in MACHINES]

    def archive_names(self, machine: str) -> list[str]:
        """The archives this machine reads, by the name this language gives them.

        A card machine is offered a name that is not an archive: the run that writes
        the story onto the device instead of into a file the user then has to copy.
        """
        names = [self.t(f"fmt_{fmt.replace('-', '_')}") for fmt in MACHINE_FORMATS[machine]]
        if machine in CARD_DEVICES:
            names.append(self.t(f"fmt_send_{machine}"))
        return names

    def _show_formats(self) -> None:
        """Refill both boxes in this language, and put them back on the chosen archive.

        Each box is as wide as the longest name it holds and no wider: they stand on the
        top line, where the room they take is room the buttons do not get.
        """
        names = self.machine_names()
        self.format_box.configure(values=names, width=max(len(name) for name in names))
        self.format_box.set(names[MACHINES.index(self.machine())])
        self._show_archives()
        self._show_stories()

    def _show_stories(self) -> None:
        """The button always stands where it stands, and is always pressed.

        Greyed rather than put away: taking it away moved it out of the place the user had
        learned it was in, and brought it back when another machine was chosen. It is never
        greyed now: the archive box says which file the window would write, which says
        nothing about which story teller is plugged in - and at startup nothing has been
        plugged in as far as the window knows, which is exactly when the button is asked for.
        """
        self.stories_button.grid()
        self.stories_button.state(["!disabled"])

    def _open_stories(self) -> None:
        """The stories a story teller holds: the one plugged in, or a choice when the
        window cannot tell which one was meant.

        A teller plugged in after the window opened is found by this button and by nothing
        else, so it is looked for here rather than taken from the chosen archive. The
        archive wins only when its own teller is really there: someone who chose Flam and
        has a Flam plugged in gets the Flam, with a Lunii sitting beside it.
        """
        cards = {machine: self._card_for(machine) for machine in CARD_STORIES}
        chosen = self.machine()
        if cards.get(chosen) is not None:
            self._show_stories_for(chosen)
            return
        found = [machine for machine, card in cards.items() if card is not None]
        if len(found) == 1:
            self._show_stories_for(found[0])
            return
        StoryPick(self, cards)

    def _show_stories_for(self, machine: str) -> None:
        """The stories one story teller holds, in a window of its own."""
        page = self.stories_windows.get(machine)
        if page is None:
            self.stories_windows[machine] = CardStories(self, machine)
        else:
            page.window.deiconify()
            page.refresh()

    def machine(self) -> str:
        """The machine the chosen archive belongs to."""
        return MACHINE_OF.get(self.format_var.get(), "telmi")

    def _show_archives(self) -> None:
        """The second box only where the machine has more than one archive to be given."""
        machine = self.machine()
        names = self.archive_names(machine)
        if len(names) < 2:
            self.archive_box.grid_remove()
            return
        self.archive_box.configure(values=names, width=max(len(name) for name in names))
        archives = MACHINE_FORMATS[machine]
        chosen = len(names) - 1 if self._send_to else archives.index(self.format_var.get())
        self.archive_box.set(names[chosen])
        self.archive_box.grid()

    def _choose_machine(self) -> None:
        """A machine asked for by name takes the archive it is most often given."""
        names = self.machine_names()
        machine = MACHINES[names.index(self.format_box.get())]
        self._send_to = None
        self.format_var.set(MACHINE_FORMATS[machine][0])
        self._choose_format()

    def _choose_archive(self) -> None:
        machine = self.machine()
        archives = MACHINE_FORMATS[machine]
        chosen = self.archive_names(machine).index(self.archive_box.get())
        self._send_to = machine if chosen == len(archives) else None
        self.format_var.set(archives[min(chosen, len(archives) - 1)])
        self._choose_format()

    def _card_for(self, machine: str) -> Path | None:
        """The card of one machine this machine can write to, or nothing.

        A card plugged in but not mounted is mounted here, as the command line does; a
        machine that mounts its disks somewhere the app cannot walk is given the folder
        once, in Options, and that folder is taken only when it carries the files that
        hold that card's keys.
        """
        device = CARD_DEVICES[machine]
        mounts = device.find_mounts() or device.auto_mount()
        if not mounts:
            named = device.named_mount(self.options.get(f"{machine}_mount"))
            mounts = [named] if named is not None else []
        return mounts[0] if mounts else None

    def _show_save(self) -> None:
        """What the button that starts a run is called, and where it writes.

        Only the last name of a card machine sends: the archives before it are files,
        and a file written beside a mounted card is not the story on the device - the
        device never opens one. So the button keeps the name of the archive chosen,
        and takes the name of the sending only when sending was asked for. With
        nothing mounted the button still says Send, because the run it would start
        is refused, and the line beside it says why.
        """
        machine = self._send_to
        self._card_mount = self._card_for(machine) if machine else None
        self.save_button.configure(text=self.t(f"fmt_send_{machine}") if machine else self.t("save"))
        hint = "" if not machine or self._card_mount else self.t(f"{machine}_not_mounted")
        if self._report_line.cget("text") in ("", self._send_hint):
            self._report_line.configure(text=hint, foreground=ALERT if hint else INK)
        self._send_hint = hint

    def _choose_format(self) -> None:
        """Everything an archive decides, after either box changed it."""
        self._show_archives()
        self._show_cover()
        self._show_announce()
        self._show_negative()
        self._show_cover_tools()
        self._show_captions()
        self._show_card_text()
        self._show_save()
        self._pick_format()

    def _show_cover(self) -> None:
        """An mp3 pack carries no pictures, so the frame and its knobs have nothing
        to show for it, there is no cover to place, no card to letter, and no story
        graph for the emulator to play."""
        cards = self.format_var.get() in CARD_FORMATS
        for frame in (self.crop_preview, self.cover_card, self.osd_card):
            if cards:
                frame.grid()
            else:
                frame.grid_remove()
        if cards:
            self.display_card.grid()
        else:
            self.display_card.grid_remove()
        # A Merlin run draws its pictures and keeps its cover, but its export holds no
        # graph for the drawn player to walk, so the button is put away for it alone.
        self.test_button.configure(state="normal" if self.format_var.get() not in NO_GRAPH else "disabled")

    def _show_negative(self) -> None:
        """Only a grey screen can be turned inside out; the colour ones have no such choice.

        The tick is put away rather than greyed, so a colour output does not show a box
        that would do nothing. Its saved answer is kept: going back to a Lunii finds the
        tick where the user left it.
        """
        for widget in (self.negative_box, self.negative_hint):
            widget.pack_forget()
        if self.format_var.get() == "lunii":
            self.negative_box.pack(anchor="w", pady=(10, 0))
            self.negative_hint.pack(anchor="w", pady=(2, 0))

    def cards_lettered(self) -> bool:
        """Whether the chosen output writes words on its cards at all.

        A Lunii card carries the part's number alone, so every choice about the words
        beside it is an answer with nothing to answer for.
        """
        return self.format_var.get() != "lunii"

    def _pick_negative(self) -> None:
        self.options["card_negative"] = self.negative_var.get()
        settings.save(self.options)
        # The preview is the card's own picture, so turning the card inside out
        # changes it too.
        self._crop_cover = None
        self._show_crop()

    def _one_cover_ask(self) -> None:
        """Keeping the pictures the pack carries and redrawing them are one choice, not two.

        The run is given one ask: `--cover-original` and `--cover-scenes` together is a
        contradiction it refuses, so whichever tick was last moved wins the other away.
        """
        if self.cover_original_var.get():
            self.options["cover_scenes"] = False
        elif self.options["cover_scenes"]:
            self.cover_original_var.set(False)
        self.options["cover_original"] = self.cover_original_var.get()

    def _pick_cover_original(self) -> None:
        self._one_cover_ask()
        settings.save(self.options)
        if self.cover_original_var.get() and self._own_pack_cover is not None:
            # The box has to show the picture the run will use, so a cover the services
            # found for the book makes way for the one the pack carries.
            self._own_cover = self._own_pack_cover
            self.cover_var.set(str(self._own_pack_cover))
        self._show_crop_knobs()
        self._show_card_text()
        # The picture under the frame changed, and with it the way it lands on this
        # player's screen: the one the pack carries fills it, whatever shape either has.
        self._show_crop()

    def _pick_cover_audio_original(self) -> None:
        self.options["cover_audio_original"] = self.cover_audio_original_var.get()
        settings.save(self.options)
        self._show_announce()
        # Nothing is left to speak, so nothing is left to need a voice.
        self._show_voice_warning()

    def _show_captions(self) -> None:
        """Only a Telmi or a Flam screen is big enough to read a sentence on."""
        room = self.format_var.get() in CAPTION_FORMATS
        self.captions_box.configure(state="normal" if room else "disabled")
        # The capitals letter a sentence picture: with no sentence picture there is
        # nothing here to letter in capitals.
        self.captions_upper_box.configure(
            state="normal" if room and self.captions_var.get() else "disabled"
        )

    def captions_wanted(self) -> bool:
        """The box's tick, but only where a screen exists to show the words on: a
        tick left over from a Telmi run must not make a Lunii run refuse its own
        conversion."""
        return bool(self.captions_var.get()) and self.format_var.get() in CAPTION_FORMATS

    def captions_upper_wanted(self) -> bool:
        """The capitals only belong on a sentence picture that is being drawn at all."""
        return self.captions_wanted() and bool(self.captions_upper_var.get())

    def _pick_card_osd(self) -> None:
        self.options["card_osd"] = self.osd_var.get()
        settings.save(self.options)
        # The frame is the card's own picture: switching the lettering off takes it
        # off the frame too, and the boxes that place it have nothing left to place.
        self._show_card_text()
        self._show_crop()

    def _pick_captions(self) -> None:
        self.options["captions"] = self.captions_var.get()
        if self.captions_var.get() and self.cut != "sentence":
            # One picture per sentence is only worth drawing when each part is one.
            self._choose_cut("sentence")
        settings.save(self.options)
        self._show_captions()

    def _pick_captions_upper(self) -> None:
        self.options["captions_upper"] = self.captions_upper_var.get()
        settings.save(self.options)

    def _pick_format(self) -> None:
        self.options["format"] = self.format_var.get()
        settings.save(self.options)
        # The frame is the chosen player's screen, so it is drawn at its ratio again.
        self._crop_cover = None
        self._show_crop()

    def engine_name(self, key: str) -> str:
        if key == "auto":
            return self.t("engine_auto")
        if key == "off":
            return self.t("engine_off")
        return tts.LABELS.get(key, key)

    def _engine_probe(self, engine: str) -> None:
        """Whether a Python on this machine already has the engine just picked.

        That costs a Python per candidate interpreter, so it is asked off the window;
        an engine the machine has needs nothing more said about it.
        """
        if not tts.available(engine, self.options.get("python") or None):
            self.events.put(("install_engine", engine))

    def _offer_install(self, engine: str) -> None:
        """The install is asked where the engine was chosen, and nowhere else."""
        if self.options["tts"] != engine:
            return  # the box moved on while the machine was being asked
        label = tts.LABELS[engine]
        if messagebox.askokcancel(self.t("speech_title"), self.t("engine_needed").format(engine=label)):
            self._install_now(engine)
        else:
            self._append(f"{label} is not installed: it will be asked for again when the story is saved")

    def _rebuild_speech(self) -> None:
        """The audio columns are built out of the window's words, so a new language
        means building them again rather than re-labelling every box in them."""
        self.speech._close()
        self.cards.remove(self.speech.advanced)
        self.speech = Speech(self, self.speech_frame)

    def _show_crop(self) -> None:
        """Draw the crop frame over the cover: which part of a tall cover the frame
        keeps is not something a word can tell you.

        The frame is the chosen player's screen, so it is drawn with no cover too:
        the shape a cover has to be fitted into is worth seeing before one exists.

        The cover is scaled once per zoom, so dragging stays instant: a move only
        shifts the picture already on the canvas.
        """
        if self.format_var.get() not in CARD_FORMATS:
            return
        size = images.preview_size(self.format_var.get(), self._crop_width)
        # A cover smaller than the frame leaves its room empty on the canvas, which
        # is the card's band colour and not the window's.
        style = "bw" if self.format_var.get() == "lunii" else "colour"
        # A colour card has nothing to invert, so the preview inverts with the card.
        negative = self.negative_var.get() and style == "bw"
        contrast = float(self.options["card_contrast"])
        luminosity = float(self.options["card_luminosity"])
        self.crop_frame.configure(width=size[0], height=size[1], background=images.band_colour(style, negative))
        self._draw_osd(size, style, negative)
        source = self._typed_path(self.cover_var)
        if source is None or not source.is_file():
            self._clear_crop()
            return
        # The frame is the target screen, so it fills the way the card will be filled:
        # the picture the run keeps from the pack covers the whole screen, one named in
        # the user's place keeps the frame's crop.
        keeping = self._cover_is_kept(source)
        key = (
            str(source),
            self.format_var.get(),
            self._crop_zoom_value,
            negative,
            contrast,
            luminosity,
            self._crop_aspect_value,
            keeping,
        )
        if self._crop_cover is None or self._crop_cover[:8] != key:
            try:
                fit = images.picture_fit(source, size, keeping)
                self._crop_cover = (
                    *key,
                    fit,
                    images.cover_fit(
                        source,
                        size,
                        self._crop_zoom_value,
                        style,
                        negative,
                        contrast,
                        luminosity,
                        self._crop_aspect_value,
                        fit,
                    ),
                )
            except images.ImageError as exc:
                self._append(f"ERROR: {exc}")
                self._clear_crop()
                return
        self._draw_crop()

    def _card_words(self, size: tuple[int, int]) -> str:
        """The words the book's first card will carry, at the preview's size.

        Only a chapter-level cut has chapter names and a chapter count to letter a
        card with, and only the pack's own reading says what they are: until it has
        been read, the card carries its number alone.
        """
        chapters = self.cut == "chapter" and self._part_count is not None
        return images.card_label(
            self.story_code(),
            1,
            self._part_count or 1,
            self.cut == "chapter" and bool(self.options["card_word"]),
            chapters and bool(self.options["card_total"]),
            size,
        )

    def _card_title(self, size: tuple[int, int]) -> str:
        """The title the book's first card will letter on its second line, if it letters one."""
        if self.cut != "chapter" or not self.options["card_title"]:
            return ""
        return images.card_title(self._part_title or "", size, self._card_title_big())

    def _card_title_big(self) -> bool:
        return bool(self.options["card_title_big"])

    def _draw_osd(self, size: tuple[int, int], style: str, negative: bool) -> None:
        """Lay the card's own lettering over the preview, so the words it will carry
        are seen on the picture they will be carried on.

        A grey card carries its number alone, as every card of that player does.
        It is drawn once per card, not once per move: the cover slides under it.
        """
        number_at, title_at = self._card_at()
        lettered = self.osd_var.get()
        label = ("1" if style == "bw" else self._card_words(size)) if lettered else ""
        title = "" if style == "bw" or not lettered else self._card_title(size)
        big = self._card_title_big()
        # The name is the same words big or not, so the size has to be in the key: without
        # it a card already drawn at the small size is kept when the tick is put on.
        key = (label, title, number_at, title_at, size, style, negative, big)
        if self._crop_osd == key:
            return
        self._crop_osd = key
        self._osd_photo = tk.PhotoImage(
            master=self.root,
            data=images.card_layer_png(
                label,
                "",
                *size,
                style=style,
                negative=negative,
                title=title,
                number_at=number_at,
                title_at=title_at,
                title_big=big,
            ),
        )
        self.crop_frame.itemconfigure(self._osd_item, image=self._osd_photo)

    def _draw_crop(self) -> None:
        """Slide the drawn cover under the frame until the frame sits at its focus."""
        if self._crop_cover is None:
            return
        png, picture = self._crop_cover[-1]
        frame = images.preview_size(self.format_var.get(), self._crop_width)
        focus = self._crop_focus or images.CROP_FOCUS.get(self._crop_band(), images.CROP_FOCUS["center"])
        self._crop_photo = tk.PhotoImage(master=self.root, data=png)
        self.crop_frame.itemconfigure(self._crop_item, image=self._crop_photo)
        self.crop_frame.coords(
            self._crop_item,
            -round((picture[0] - frame[0]) * focus[0]),
            -round((picture[1] - frame[1]) * focus[1]),
        )

    def _clear_crop(self) -> None:
        """The picture belongs to the cover that went away; the frame and the chosen band do not."""
        self._crop_cover = None
        self._crop_photo = None
        self._crop_focus = None
        self.crop_frame.itemconfigure(self._crop_item, image="")

    def _grab_crop(self, event: tk.Event) -> None:
        if self._crop_cover is None:
            return
        self.crop_frame.focus_set()
        self._crop_drag = (event.x, event.y, self._current_focus())

    def _drag_crop(self, event: tk.Event) -> None:
        """A drag moves the cover, so the frame's place moves the other way. It is
        measured from where the pointer went down, not from the move before."""
        if self._crop_drag is None:
            return
        x, y, start = self._crop_drag
        self._move_crop(event.x - x, event.y - y, start)

    def _step_crop(self, dx: int, dy: int) -> None:
        """The keyboard reaches the same frame: the arrows move it by a tenth."""
        self._move_crop(dx * self._crop_width / 10, dy * self._crop_width / 10)

    def _move_crop(
        self, dx: float, dy: float, start: tuple[float, float] | None = None
    ) -> None:
        if self._crop_cover is None:
            return
        frame = images.preview_size(self.format_var.get(), self._crop_width)
        picture = self._crop_cover[-1][1]
        focus = start or self._current_focus()
        room = (picture[0] - frame[0], picture[1] - frame[1])
        self._crop_focus = (
            min(1.0, max(0.0, focus[0] - dx / room[0])) if room[0] > 0 else focus[0],
            min(1.0, max(0.0, focus[1] - dy / room[1])) if room[1] > 0 else focus[1],
        )
        # A frame that has been dragged answers to no band: it sits where the pointer
        # left it, and no band name describes that any more.
        self.crop_var.set("")
        self._draw_crop()

    def _current_focus(self) -> tuple[float, float]:
        """The frame's place over the cover: the chosen band until it is moved."""
        return self._crop_focus or images.CROP_FOCUS.get(self._crop_band(), images.CROP_FOCUS["center"])

    def _crop_band(self) -> str:
        return self.crop_var.get() or "center"

    def _wheel_crop(self, event: tk.Event, factor: float | None = None) -> str:
        """The wheel enlarges the cover, and stops there: the picture stands in sections
        the wheel moves, and a notch on the picture is not a notch on them. macOS reports
        a notch as 1 unit and Windows as 120; X11 sends buttons 4 and 5, which are bound
        on their own."""
        if factor is None:
            notches = event.delta / (1 if sys.platform == "darwin" else 120)
            factor = 1 - notches * 0.25
        self._zoom_crop(factor)
        return "break"

    def _zoom_crop(self, factor: float) -> None:
        # A wheel notch scales the zoom, and zero scales to zero: from the whole cover
        # the only way out is a step in, and there is nothing below it to step down to.
        if self._crop_zoom_value:
            self._set_crop_zoom(self._crop_zoom_value * factor)
        elif factor > 1:
            self._set_crop_zoom(0.25)

    def _show_crop_zoom(self) -> None:
        """The zoom as the row writes it: a percentage of the cover's own size."""
        self.crop_zoom_var.set(f"{round(self._crop_zoom_value * 100)}%")

    def _set_crop_zoom(self, value: float) -> None:
        zoom = images.clamp_zoom(value)
        if abs(zoom - self._crop_zoom_value) < 0.005:
            self._show_crop_zoom()
            return
        self._crop_zoom_value = zoom
        self._show_crop_zoom()
        # A new zoom means a new picture, which takes a moment: a wheel gesture
        # asks for one, at the end of it.
        if self._crop_redraw is not None:
            self.root.after_cancel(self._crop_redraw)
        self._crop_redraw = self.root.after(120, self._show_crop)

    def _show_crop_aspect(self) -> None:
        """The shape as the row writes it: a percentage of the width the fit chose."""
        self.crop_aspect_var.set(f"{round(self._crop_aspect_value * 100)}%")

    def _step_crop_aspect(self, notches: int) -> None:
        self._set_crop_aspect(self._crop_aspect_value + notches * images.ASPECT_STEP)

    def _set_crop_aspect(self, value: float) -> None:
        aspect = images.clamp_aspect(value)
        if abs(aspect - self._crop_aspect_value) < 0.005:
            self._show_crop_aspect()
            return
        self._crop_aspect_value = aspect
        self._show_crop_aspect()
        self._show_crop()

    def _show_cover_tools(self) -> None:
        """Only a grey Lunii card is redrawn in three tones, so only for it are the
        cover models offered at all.

        The buttons are put away rather than greyed: a colour output has nothing for
        them to draw, and a box that would do nothing reads as a box that is broken.
        """
        if self.format_var.get() == "lunii":
            self.ai_cover_frame.pack(anchor="w", pady=(10, 0))
            self.ai_cover_hint.pack(anchor="w", pady=(2, 0))
        else:
            self.ai_cover_frame.pack_forget()
            self.ai_cover_hint.pack_forget()
        self._show_crop_knobs()

    def _show_original_tools(self) -> None:
        """Only a pack that carries a cover of its own has an original to keep.

        The ticks are put away rather than greyed, as the grey screen's inversion is: a
        box that would keep nothing reads as a box that is broken.
        """
        if self._own_pack_cover:
            self.original_frame.pack(anchor="w")
            self.cover_audio_original_box.grid()
        else:
            self.original_frame.pack_forget()
            self.cover_audio_original_box.grid_remove()
        self._show_announce()
        self._show_crop_knobs()

    def _show_crop_knobs(self) -> None:
        """Keeping the cover decides which picture the cards get, not how it is framed.

        The frame's knobs stay live: a picture drawn for one player's screen still has to
        be moved, enlarged and reshaped onto another's, whatever picture stands under
        them. The cover models and the lettering are shut with the tick - redrawing a
        picture, or stamping a number over it, would undo the keeping. The lettering goes
        back to what the box was told when the cover is cropped again.
        """
        keeping = self.cover_original_var.get()
        state = ["disabled"] if keeping else ["!disabled"]
        for widget in (
            self.ai_cover_button,
            self.cover_back_button,
            self.cover_next_button,
            self.ai_advanced_button,
            self.osd_box,
        ):
            widget.state(state)
        self.osd_var.set(False if keeping else bool(self.options["card_osd"]))
        self._keeping_cover = keeping
        self._show_cover_steps()

    def _cropped_cover(self) -> tuple[Path, Path] | None:
        """Write the picture the crop frame keeps, and answer with the file the models
        are to leave behind.

        The preview already shows this picture: the models are handed the same one, so
        the crop and the zoom the user made are what gets drawn, never redone. Every
        try is drawn from the picture the first try was drawn from, never from a cover
        these models already drew.
        """
        source = self._cover_from or self._typed_path(self.cover_var)
        if source is None or not source.is_file():
            self._append("ERROR: choose a cover picture first")
            return None
        folder = settings.cover_out()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            images.crop_picture(
                source,
                folder / "cropped.png",
                ombres.source_size(),
                self.crop_var.get() or "center",
                self._crop_zoom_value,
                self._crop_focus,
                float(self.options["card_contrast"]),
                float(self.options["card_luminosity"]),
                self._crop_aspect_value,
            )
        except images.ImageError as exc:
            self._append(f"ERROR: {exc}")
            return None
        # A redrawn cover is a picture like any other, so every try is named after the
        # cover it came from rather than after the last redraw.
        return folder / "cropped.png", ombres.drawn(source, self._variant)

    def _cover_changed(self) -> None:
        """A cover picked in the user's place starts a new chain of tries.

        The box filling itself with a cover the models just drew is not one of those.
        """
        if self.cover_var.get() not in self._covers.values():
            self._covers = {}
            self._variant = 0
            self._cover_from = None
        self._show_crop()

    def _ai_cover(self, values: dict | None = None) -> None:
        """Redraw the cropped cover with the shadow-and-light models, from the first try.

        The models are not in the app: they run in the Python the app builds for them,
        which takes a minute to build and a model apiece to load, so the whole job goes
        to a worker thread and the window keeps drawing.
        """
        if self.cover_var.get() not in self._covers.values():
            self._cover_from = self._typed_path(self.cover_var)
        self._covers = {}
        self._variant = 0
        self._draw_cover(0, values)

    def _cover_step(self, step: int) -> None:
        """Ask the models for a different cover of the same crop, or step back over the
        ones already drawn.

        The models answer one picture the same way every time, so a second cover comes
        from a different set of values rather than from asking twice. Each answer is
        kept, so the best-looking one is chosen between covers already seen.
        """
        asked = ombres.variants(self.cover_params())
        target = self._variant + step
        if not 0 <= target < len(asked):
            return
        if (path := self._covers.get(target)) is not None:
            self._variant = target
            self._took_ai_cover(path)
            return
        # The try moves only once the run starts: a step taken while another cover is
        # still being drawn would file that cover under the try the click named.
        self._draw_cover(target, asked[target])

    def _draw_cover(self, variant: int, values: dict | None = None) -> None:
        if self._ai_running:
            return
        if self._cover_pending(lambda: self._draw_cover(variant, values)):
            return
        self._variant = variant
        cropped = self._cropped_cover()
        if cropped is None:
            return
        source, dest = cropped
        # A thread that asks Tk for a word dies with "main thread is not in main loop",
        # so everything the run has to say is read here.
        self._ai_running = True
        self.ai_cover_button.state(["disabled"])
        self._show_cover_steps()
        self._report_line.configure(text=self.t("cover_drawing"), foreground=INK)
        threading.Thread(
            target=self._ai_answers,
            args=(source, dest, self.t("cover_installing"), self.cover_params(values)),
            daemon=True,
        ).start()

    def cover_params(self, values: dict | None = None) -> dict:
        """The fine-tuning values: what the last Advanced page left, or what this one answers."""
        return dict(values) if values is not None else dict(self.options["cover_params"])

    def _ai_answers(self, source: Path, dest: Path, notice: str, values: dict) -> None:
        try:
            if not ombres.available():
                log.info(notice)
                ombres.install(self.options.get("python") or None)
            ombres.make_cover(source, dest, values)
        except Exception as exc:
            # Anything this thread can die on has to say so and hand the button back:
            # a thread that dies with the event unposted leaves the button disabled
            # with no word in the journal.
            log.error("%s", exc)
            self.events.put(("ombres", None))
            return
        self.events.put(("ombres", str(dest)))

    def _took_ai_cover(self, path: str | None) -> None:
        self._ai_running = False
        self.ai_cover_button.state(["!disabled"])
        if path is None:
            self._report_line.configure(text=self.t("cover_failed"), foreground=ALERT)
            self._show_cover_steps()
            return
        self._covers[self._variant] = path
        self._auto_cover = path
        self.cover_var.set(path)
        self._show_crop()
        self._show_cover_steps()
        drawn = self.t("cover_drawn")
        tries = len(ombres.VARIANTS)
        self._report_line.configure(text=f"{drawn} ({self._variant + 1}/{tries})", foreground=INK)

    def _show_cover_steps(self) -> None:
        """The two step buttons only stand once a cover has been drawn: there is nothing
        to step away from before the first one, and nothing behind the last try.
        """
        # Keeping the cover as the pack carries it shuts the whole row, these with it.
        drawn = bool(self._covers) and not self._ai_running and not self.cover_original_var.get()
        self.cover_back_button.state(["!disabled"] if drawn and self._variant > 0 else ["disabled"])
        self.cover_next_button.state(
            ["!disabled"] if drawn and self._variant + 1 < len(ombres.VARIANTS) else ["disabled"]
        )

    def _ai_advanced(self) -> None:
        CoverAdvanced(self)

    def _on_drop(self, event: tk.Event) -> None:
        dropped = self.root.tk.splitlist(event.data)
        if dropped:
            self._open_pack(Path(dropped[0]))

    def _show_log(self) -> None:
        self.log_window.deiconify()
        self.log_window.lift(self.root)

    def _show_report(self) -> None:
        """Two lines at the bottom right of the window, on the line the overwrite box
        stands on: how the last round ended, and the first thing that stopped it.

        An overwrite is the one failure the window answers in its own words. The log's
        line names the folder and both ways out of it; what the user needs here is the
        tick, said once, in the language the window is written in.
        """
        if self._last_report is None:
            return
        code, count, first = self._last_report
        if first.startswith(OVERWRITE):
            self._report_line.configure(text=self.t("report_overwrite"), foreground=ALERT)
            return
        words = self.t("report_done") if code == 0 else self.t("report_failed").format(errors=count)
        self._report_line.configure(
            text=f"{words}\n{first}" if first else words, foreground=INK if code == 0 else ALERT
        )

    def _append(self, line: str, counted: bool = True) -> None:
        tags = _tag(line)
        if counted and tags == ("error",):
            self._errors.append(line)
        self.log_view.configure(state="normal")
        self.log_view.insert("end", line + "\n", *tags)
        self.log_view.see("end")
        self.log_view.configure(state="disabled")
        if self._running:
            self._show_step(line, tags)

    def _show_step(self, line: str, tags: tuple[str, ...]) -> None:
        """The bottom line holds the step being taken, while a run takes it.

        The Journal keeps every line; this one carries the last thing the run said,
        so the wheel turning beside it has a word attached to it. The command the
        run was written as is not a step, and the report that closes the round
        takes the line back at the end.
        """
        if tags == ("detail",):
            return
        head, sep, rest = line.strip().partition(":")
        step = rest.strip() if sep and head in LEVELS else line.strip()
        self._report_line.configure(
            text=step, foreground=ALERT if tags == ("error",) else INK
        )

    def _clear_log(self) -> None:
        """Start a round on an empty frame, so its report closes something readable."""
        self.log_view.configure(state="normal")
        self.log_view.delete("1.0", "end")
        self.log_view.configure(state="disabled")
        self._errors = []

    def _report(self, code: int) -> None:
        """Close a round with the errors it produced, repeated where they can be read."""
        errors = self._errors
        head = "done" if code == 0 else f"failed with exit code {code}"
        self._append("")
        self._append(f"REPORT: {head}, {len(errors)} error(s)" if errors else f"REPORT: {head}")
        for line in errors:
            self._append(line, counted=False)
        self._last_report = (code, len(errors), errors[0].removeprefix("ERROR: ") if errors else "")
        self._show_report()

    def _typed_path(self, var: tk.StringVar) -> Path | None:
        """The folder or file the box holds, or None when it is empty.

        An empty box must not become Path('.'), which exists and would be read as
        the working directory.
        """
        typed = var.get().strip()
        return Path(typed).expanduser() if typed else None

    def _sources(self) -> tuple[Path, Path | None] | None:
        """The pack and the cover the window points at, refusing either when it is
        not there. Both buttons start a run, so both read the same boxes."""
        source = self._typed_path(self.pack_var)
        if source is None:
            self._append("ERROR: choose a DAISY pack first")
            return None
        if not source.exists():
            self._append(f"ERROR: no such pack: {source}")
            return None
        cover = self._typed_path(self.cover_var)
        if cover is not None and not cover.exists():
            self._append(f"ERROR: no such image: {cover}")
            return None
        return source, cover

    def _cover_request(self, cover: Path | None) -> tuple[Path | None, bool]:
        """What the run is asked for, given what the Image box holds: the cover to name,
        and whether to ask for the search instead.

        A cover the window looked up stands in a folder that belongs to this window and to
        the pack it was looked up for: the command line asks the converter for the same
        search rather than pointing at a picture that is gone by the time the words are
        typed or the batch runs. Left out too: the picture the pack carries - the
        converter reads it from the pack, along with the picture each part carries - and
        one picked with the browse button, which is not named because naming a cover asks
        the converter to draw every card over that one picture rather than reuse the one
        each part carries.
        """
        if cover is None or self.cover_original_var.get() or cover == self._own_cover or cover == self._picked_cover:
            return None, False
        if self._cover_dir is not None and cover.is_relative_to(self._cover_dir):
            return None, True
        return cover, False

    def _cover_is_kept(self, cover: Path) -> bool:
        """Whether the picture in the Image box is the one the run keeps from the pack.

        The same question `_cover_request` answers for the converter, so the frame shows
        the picture filling the way the card it becomes will be filled.
        """
        given, search = self._cover_request(cover)
        return given is None and not search

    def _convert(
        self,
        source: Path,
        out_dir: Path,
        cover: Path | None,
        force: bool,
        card: Path | None = None,
        send_on: str = "flam",
    ) -> None:
        """Hand the conversion to a worker thread and let the window keep drawing."""
        self._clear_log()
        self.save_button.state(["disabled"])
        self.progress.start(12)
        self._running = True
        engine, install = self._speech()
        announce = replace(self.announce(), engine=engine)
        dropped = sorted(self.dropped)
        drop = ",".join(str(number) for number in dropped) if dropped else None
        given, found = self._cover_request(cover)
        keeping = self.cover_original_var.get()
        crop, zoom, focus, aspect = self._crop_band(), self._crop_zoom_value, self._crop_focus, self._crop_aspect_value
        self._append(
            "$ "
            + " ".join(
                command_line(
                    source,
                    out_dir,
                    force=force,
                    announce=announce,
                    cover=given,
                    find_cover=found,
                    drop=drop,
                    cut=self.cut,
                    fmt=self.format_var.get(),
                    crop=crop,
                    zoom=zoom,
                    focus=focus,
                    aspect=aspect,
                    negative=self.negative_var.get(),
                    captions=self.captions_wanted(),
                    install=card,
                    install_on=send_on,
                    cover_scenes=self.options["cover_scenes"],
                    cover_original=keeping,
                    cover_audio_original=self.cover_audio_original_var.get(),
                )
            ),
            counted=False,
        )
        threading.Thread(
            target=self._run,
            args=(
                source,
                out_dir,
                force,
                announce,
                install,
                given,
                drop,
                self.cut,
                self.format_var.get(),
                crop,
                zoom,
                focus,
                aspect,
                self.negative_var.get(),
                self.captions_wanted(),
                self.captions_upper_wanted(),
                card,
                send_on,
                bool(self.options["cover_scenes"]),
                keeping,
                self.cover_audio_original_var.get(),
            ),
            daemon=True,
        ).start()

    def _start(self) -> None:
        if self._batch is not None:
            return
        if self._send_to:
            # A device is plugged in when it is plugged in, so the folder the window
            # found when the box was last filled can be one that is gone. Writing the
            # pack beside the device instead is the failure this window caused once
            # already: the story looked sent and the device never saw it.
            self._show_save()
            if self._card_mount is None:
                # A Linux machine that mounts nothing on its own is asked for the card
                # here, when sending was actually asked for - not every time the
                # format box is touched.
                found = CARD_DEVICES[self._send_to].auto_mount()
                if found:
                    self._card_mount = found[0]
            if self._card_mount is None:
                hint = self.t(f"{self._send_to}_not_mounted")
                self._report_line.configure(text=hint, foreground=ALERT)
                self._append(f"ERROR: {hint}")
                return
        if self._cover_pending(self._start):
            return
        picked = self._sources()
        if picked is None:
            return
        source, cover = picked
        out_dir = self._out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        card = self._card_mount
        send_on = self._send_to or "flam"

        # A test that has not been changed since it was played needs no converter:
        # the pack the player just showed is written as it stands. A run that also has
        # to write onto a card is not one of those: the converter is what builds the
        # pack the card is written from.
        if card is None and (
            self._test_key is not None
            and self._test_key == self._settings_key()
            and self._test_folder is not None
            and self._test_folder.is_dir()
        ):
            self._clear_log()
            if self._copy_tested(out_dir):
                self._append(self.t("test_reuse"))
            return

        if not self._voice_choice():
            return
        self._test_key = None
        self._convert(source, out_dir, cover, self.force_var.get(), card, send_on)

    def _add_job(self) -> None:
        """Keep the whole run this window is set up for, to be run later with the others."""
        if self._cover_pending(self._add_job):
            return
        picked = self._sources()
        if picked is None:
            return
        source, cover = picked
        given, found = self._cover_request(cover)
        self._one_cover_ask()
        job = jobs.Job(
            pack=source,
            out=self._out_dir(),
            cut=self.cut,
            fmt=self.format_var.get(),
            crop=self.crop_var.get() or "center",
            zoom=self._crop_zoom_value,
            focus=self._crop_focus,
            aspect=self._crop_aspect_value,
            cover=given,
            find_cover=found,
            negative=self.negative_var.get(),
            captions=self.captions_wanted(),
            captions_upper=self.captions_upper_wanted(),
            cover_scenes=bool(self.options["cover_scenes"]),
            cover_original=self.cover_original_var.get(),
            cover_audio_original=self.cover_audio_original_var.get(),
            install_on=self._send_to,
            force=self.force_var.get(),
            drop=tuple(sorted(self.dropped)),
            announce=self.announce(),
        )
        self._jobs_dirty = True
        held, self._editing = self._editing, None
        if held is None:
            self.jobs.append(job)
        else:
            # The job being edited left the list when it was opened, so this one takes its
            # place in the order rather than standing beside a copy of it.
            self.jobs.insert(min(held, len(self.jobs)), job)
        self._append(self.t("jobs_added").format(pack=source.name), counted=False)
        if self.jobs_window is not None:
            self.jobs_window.refresh()

    def _show_job(self, job: jobs.Job) -> None:
        """The window set up again as one kept job was set up, so it can be changed and
        added back.

        The parts that were left out are numbers into one pack's chapters, so they come
        back only with the pack they were counted on. The cover a job names is put in the
        Image box as a picture picked from the disk: a cover the window looked up was
        looked up for another pack, and the search is asked for again instead.
        """
        self.pack_var.set(str(job.pack))
        self.out_var.set(str(job.out))
        self.format_var.set(job.fmt)
        self._send_to = job.install_on
        self.cut = job.cut
        self.options["cut"] = job.cut
        self.crop_var.set(job.crop)
        self._crop_zoom_value = job.zoom
        self._crop_focus = job.focus
        self._crop_aspect_value = job.aspect
        self._own_cover = None
        self._picked_cover = None
        self._own_pack_cover = None
        self.cover_var.set("" if job.cover is None else str(job.cover))
        self._cover_asked = "pack"
        self.negative_var.set(job.negative)
        self.captions_var.set(job.captions)
        self.captions_upper_var.set(job.captions_upper)
        self.options["cover_scenes"] = job.cover_scenes
        self.cover_original_var.set(job.cover_original)
        self._one_cover_ask()
        self.cover_audio_original_var.set(job.cover_audio_original)
        self.force_var.set(job.force)
        self.dropped = set(job.drop)
        self.dropped_source = job.pack
        self.options["speech_language"] = None if job.announce.auto_language else job.announce.language
        for key, value in (
            ("announce", job.announce.mode),
            ("card_seconds", job.announce.seconds),
            ("autoplay", job.announce.autoplay),
            ("pause_after", job.announce.pause_after),
            ("card_total", job.announce.show_total),
            ("card_word", job.announce.show_word),
            ("card_title", job.announce.show_title),
            ("card_osd", job.announce.show_osd),
            ("card_number_at", job.announce.number_at),
            ("card_title_at", job.announce.title_at),
            ("card_title_big", job.announce.title_big),
            ("card_contrast", job.announce.contrast),
            ("card_luminosity", job.announce.luminosity),
            ("tts", job.announce.engine),
            ("voice", job.announce.voice),
            ("command", job.announce.command),
            ("python", job.announce.python),
            ("clip", job.announce.clip),
            ("device", job.announce.device),
            ("speed", job.announce.speed),
            ("expression", job.announce.expression),
            ("read_tts", job.announce.read_engine),
            ("read_voice", job.announce.read_voice),
            ("read_clip", job.announce.read_clip),
            ("read_device", job.announce.read_device),
            ("read_speed", job.announce.read_speed),
            ("read_expression", job.announce.read_expression),
        ):
            self.options[key] = value
        settings.save(self.options)
        self._show_formats()
        self._show_cut()
        self._show_announce()
        self._show_captions()
        self._show_card_at()
        self._show_cover()
        self._show_crop()
        self._show_paths()
        self._append(self.t("jobs_editing").format(pack=job.pack.name), counted=False)

    def _open_jobs(self) -> None:
        """The list keeps its own window: closing it hides it, and what it held stays."""
        if self.jobs_window is None:
            self.jobs_window = JobList(self)
        else:
            self.jobs_window.window.deiconify()
            self.jobs_window.refresh()

    def _save_jobs(self) -> None:
        if not self.jobs:
            self._append(self.t("jobs_empty"))
            return
        folder = self._browse("jobs_save", "", "folder", option="output_dir")
        if not folder:
            return
        path = Path(folder) / jobs.FILE
        try:
            jobs.save(self.jobs, path)
        except OSError as exc:
            self._append(f"ERROR: {exc}")
            return
        self._jobs_dirty = False
        self._append(self.t("jobs_saved").format(n=len(self.jobs), path=path), counted=False)

    def _import_jobs(self) -> None:
        chosen = self._browse("jobs_import", "", "file")
        if not chosen:
            return
        path = Path(chosen)
        try:
            read = jobs.load(path)
        except jobs.JobError as exc:
            self._append(f"ERROR: {self.t('jobs_bad').format(error=exc)}")
            return
        self.jobs.extend(read)
        self._append(self.t("jobs_imported").format(n=len(read), path=path), counted=False)
        if self.jobs_window is not None:
            self.jobs_window.refresh()

    def _start_batch(self, batch: list[jobs.Job]) -> None:
        """Run the ticked jobs one after the other, in the order they stand on the list."""
        if self._batch is not None:
            return
        if not batch:
            self._append(self.t("jobs_none"))
            return
        # Asked once, for the whole batch, like the engine is asked once.
        if not self._voice_choice():
            return
        # Which engine reads the cards, and whether it has to be installed first, is
        # answered once for the batch: a batch would otherwise ask at every job.
        self._batch = list(batch)
        self._batch_speech = self._speech()
        self._next_job(first=True)

    def _next_job(self, first: bool = False) -> None:
        while self._batch:
            job = self._batch.pop(0)
            if self._convert_job(job, first):
                return
            first = False
        self._batch = None
        self._batch_speech = None

    def _convert_job(self, job: jobs.Job, first: bool) -> bool:
        """Run one kept job as it was kept. Only the first clears the log, so the Journal
        holds the whole batch while each job's report counts only its own errors.

        Returns whether the run started: a job whose folder cannot be made, or whose card
        is not in the machine, is said so and the batch goes on with the next one.
        """
        if first:
            self._clear_log()
        else:
            self._errors = []
        try:
            job.out.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._append(f"ERROR: {exc}")
            return False
        card: Path | None = None
        if job.install_on is not None:
            # A job kept the card it was added for, not the folder it was mounted on: the
            # mount is looked up now, and a card that is not in the machine stops this job
            # rather than quietly writing the story somewhere else.
            found = CARD_DEVICES[job.install_on].auto_mount()
            if not found:
                self._append(f"ERROR: {self.t(f'{job.install_on}_not_mounted')}")
                return False
            card = found[0]
        self.save_button.state(["disabled"])
        self.progress.start(12)
        self._running = True
        engine, install = self._batch_speech or (self.options["tts"], False)
        announce = replace(job.announce, engine=engine)
        drop = ",".join(str(number) for number in job.drop) or None
        self._append("$ " + " ".join(job.words(announce, card)), counted=False)
        self._on_done = lambda _code: self._next_job()
        threading.Thread(
            target=self._run,
            args=(
                job.pack,
                job.out,
                job.force,
                announce,
                install,
                job.cover,
                drop,
                job.cut,
                job.fmt,
                job.crop,
                job.zoom,
                job.focus,
                job.aspect,
                job.negative,
                job.captions,
                job.captions_upper,
                card,
                job.install_on or "flam",
                job.cover_scenes,
                job.cover_original,
                job.cover_audio_original,
            ),
            daemon=True,
        ).start()
        return True

    def story_language(self) -> Language:
        """The language this book's cards are spoken in."""
        return LANGUAGES.get(self.story_code(), LANGUAGES["en"])

    def _plain_voice(self) -> bool:
        """Whether this story's cards would be read by the machine's own voice.

        `auto` reaches for Piper first, and only where a voice for this book's language
        is on the machine; an engine chosen by name is used as it was chosen. A card that
        says nothing needs no voice at all, and neither does one that keeps the sound the
        pack brought with it.
        """
        if (
            self.options["announce"] == "off"
            or self.options["cover_audio_original"]
            or self.options["tts"] not in (tts.AUTO, tts.PIPER)
        ):
            return False
        return not tts.piper_voices(self.story_code())

    def _show_voice_warning(self) -> None:
        """The red line on the open part of the Audio card: this run has no voice of its own.

        Said where it is read with the card shut, and only where the run would really fall
        back to the machine's plain voice - which is what the card's voice box is there to
        avoid. An engine chosen by name is used as it was chosen.
        """
        self.voice_warning.configure(
            text=self.t("voice_missing").format(language=self.story_language().name)
            if self._plain_voice()
            else ""
        )

    def _voice_choice(self) -> bool:
        """Whether to start a run whose cards have no voice of their own.

        A voice is a download, so the window says where to get one instead of letting the
        story come out spoken by the machine's plain voice. OK runs it anyway.
        """
        if not self._plain_voice():
            return True
        language = self.story_language().name
        if messagebox.askokcancel(self.t("speech_title"), self.t("voice_needed").format(language=language)):
            return True
        self._append(f"ERROR: {self.t('voice_stopped').format(language=language)}")
        return False

    def _speech(self) -> tuple[str, bool]:
        """The engine this story's cards get, and whether one has to be installed first.

        The neural engines do not ship inside the app: they are packages a Python of
        the user's installs. OK starts that install, Cancel takes the best voice the
        machine already has.
        """
        engine = self.options["tts"]
        if engine not in tts.PACKAGES or tts.available(engine, self.options["python"]):
            return engine, False
        label = tts.LABELS[engine]
        if messagebox.askokcancel(self.t("speech_title"), self.t("engine_needed").format(engine=label)):
            return engine, True
        self._append(f"{label} is not installed: the machine's own voice will read the cards")
        return tts.AUTO, False

    def _install_engine(self) -> None:
        """The engine the app ships with is installed without being asked for.

        A first run that answers "no Python to build a Piper environment" is a first
        run whose cards are never spoken, and that install is the only thing between
        the two. Whether it is needed costs a Python per candidate interpreter, so it
        is asked off the window's thread, and the answer goes to the log.
        """
        engine = self.options["tts"]
        if engine in tts.PACKAGES:
            self._install_now(engine)

    def _install_now(self, engine: str) -> None:
        threading.Thread(target=self._install_answers, args=self._install_job(engine), daemon=True).start()

    def _install_job(self, engine: str) -> tuple[str, str, str]:
        """The worker's arguments, every one of them read on the window's thread.

        A thread that asks Tk for a word dies with "main thread is not in main loop",
        so nothing the install has to say may be read inside it.
        """
        return engine, self.story_code(), self.t("engine_installing").format(engine=tts.LABELS[engine])

    def _install_answers(self, engine: str, language: str, notice: str) -> None:
        python = self.options.get("python") or None
        if tts.available(engine, python):
            return
        log.info(notice)
        try:
            built = tts.install_engine(engine, python, language)
        except tts.TtsError as exc:
            log.error("%s", exc)
            return
        # The interpreter the app built is not written into the Python option: that box
        # is the base a person chose for the app to build with, and every engine the app
        # built lives in an environment the app can find by itself. Recording it there
        # is what handed the speech environment to the cover install as its base.
        version = tts.package_version(engine, built) if built else None
        if version:
            # The options page names the version it found, and this is the only moment
            # the app knows which one it put there itself.
            self.options["tts_versions"][engine] = version
            settings.save(self.options)

    def _book_language(self, source: Path, announce: Announce) -> str:
        """The language the voices being installed now have to cover.

        Read here rather than from the window's setting: a French book on an English
        machine needs a French voice, and the pack is the only thing that says so.
        Asked on the worker thread, because reading a pack is work the window must
        not sit still for; a pack that will not open leaves the language the window
        was already using, and the install goes ahead either way.
        """
        try:
            with open_pack(source) as pack:
                return card_language(announce, extract(pack, self.cut))[0]
        except Exception as exc:  # the conversion reports the pack itself, in full
            log.warning("no language read from %s: %s", source.name, exc)
            return announce.language

    def _run(
        self,
        source: Path,
        out_dir: Path,
        force: bool,
        announce: Announce,
        install: bool,
        cover: Path | None,
        drop: str | None,
        cut: str,
        fmt: str,
        crop: str,
        zoom: float = 1.0,
        focus: tuple[float, float] | None = None,
        aspect: float = 1.0,
        negative: bool = False,
        captions: bool = False,
        captions_upper: bool = False,
        card: Path | None = None,
        send_on: str = "flam",
        scenes: bool = False,
        original: bool = False,
        original_audio: bool = False,
    ) -> None:
        try:
            if install:
                try:
                    tts.install_engine(announce.engine, announce.python, self._book_language(source, announce))
                except tts.TtsError as exc:
                    log.error("%s: the machine's own voice will read the cards instead", exc)
                    announce = replace(announce, engine=tts.AUTO)
            self.events.put(
                (
                    "code",
                    convert(
                        source,
                        out_dir,
                        force,
                        announce,
                        cover,
                        drop,
                        cut,
                        fmt,
                        crop,
                        zoom=zoom,
                        focus=focus,
                        aspect=aspect,
                        negative=negative,
                        captions=captions,
                        captions_upper=captions_upper,
                        install=card,
                        install_on=send_on,
                        cover_scenes=scenes,
                        cover_original=original,
                        cover_audio_original=original_audio,
                    ),
                )
            )
        except Exception as exc:
            # A round has to close whatever this thread hits. Without the code the
            # bar keeps turning and the log frame says nothing about the failure.
            # The frames under it go too: a failure on a machine nobody has is
            # only fixable from what the machine itself says.
            log.error("%s: %s", type(exc).__name__, exc, exc_info=True)
            self.events.put(("code", 1))

    def _drain(self) -> None:
        while True:
            try:
                item = self.events.get_nowait()
            except queue.Empty:
                break
            if item[0] == "code":
                done, self._on_done = self._on_done, None
                self._running = False
                self.progress.stop()
                self.save_button.state(["!disabled"])
                self._report(item[1])
                if done is not None:
                    done(item[1])
            elif item[0] == "cover":
                self._took_cover(*item[1:])
            elif item[0] == "pack":
                self._took_pack(*item[1:])
            elif item[0] == "levels":
                self._took_levels(*item[1:])
            elif item[0] == "ombres":
                self._took_ai_cover(item[1])
            elif item[0] == "install_engine":
                self._offer_install(item[1])
            elif item[0] == "card":
                self._announced(item[1])
            elif item[0] == "story_names":
                self._took_story_names(item[1])
            else:
                self._append(item)

        self.root.after(100, self._drain)

    def _took_pack(self, job: int, parts: int, named: str, code: str) -> None:
        """Letter the preview's card with what the pack itself said.

        A pack that is already a story — a card picture and a sound for every part — is
        opened to be changed of format, so both keep-original ticks start on for it. A
        pack that carries neither has nothing to keep, and starts with them off: the
        converter is then asked to make the pictures and the sound it was missing.
        """
        if job != self._cover_job:
            return
        self._part_count, self._part_title, self._part_code = parts, named, code
        self.cover_original_var.set(self._own_built)
        self.cover_audio_original_var.set(self._own_built)
        self._one_cover_ask()
        settings.save(self.options)
        self._show_original_tools()
        self._show_card_text()
        self._show_story_language()
        self._show_book_language()
        self._show_crop()

    def _took_levels(self, job: int, rows: list[chapters.LevelInfo]) -> None:
        """Offer the cut levels this pack's own outline can give."""
        if job != self._cover_job:
            return
        self._offer_levels(rows)

    def _fetch_story_names(self) -> None:
        """The story lists the stores publish, fetched on a machine that has never had them.

        Two web requests, off the window's thread. A machine with no network gets a
        warning in the journal and asks again at the next start: nothing is written when
        neither list answered.
        """
        threading.Thread(target=self._story_names_answers, daemon=True).start()

    def _story_names_answers(self) -> None:
        counts = story_names.ensure()
        if counts is not None:
            self.events.put(("story_names", counts))

    def _took_story_names(self, counts: dict[str, int]) -> None:
        self._append(self.t("story_names_found").format(**counts))
        for page in self.stories_windows.values():
            page.refresh()

    def _took_cover(self, job: int, path: str, title: str, author: str, own: bool = False) -> None:
        """Put a looked-up cover in the Image box.

        Only the newest lookup counts, and a cover the user typed or picked
        themselves is never replaced by a suggestion - but it is replaced by a
        search they asked for, which is why the answer carries what was asked.
        The author and the title the pack's own metadata gave go into the search
        boxes, so the search is ready to make even when none of the services had
        the book. `own` says the picture is the one the pack carries, which the
        converter is asked for by name when it reuses each part's own picture.
        """
        if job != self._cover_job:
            return
        self._spin_off()
        if not self._running:
            # A conversion already using the wheel keeps it: the pack read is not its owner.
            self.progress.stop()
        self._show_original_tools()
        asked = self._cover_asked
        if asked == "pack":
            self._pack_title = title
            if author and not self.author_var.get().strip():
                self._auto_author = author
                self.author_var.set(author)
            if title and not self.title_var.get().strip():
                self._auto_title = title
                self.title_var.set(title)
        if self.cover_var.get().strip() and asked == "pack":
            return
        then, self._cover_then = self._cover_then, None
        if path:
            if self.cover_original_var.get() and self._own_pack_cover is not None:
                # Keeping the cover: the pack's own picture is the one the cards get,
                # whatever a search found for the book.
                path, own = str(self._own_pack_cover), True
            self._auto_cover = path
            self._own_cover = Path(path) if own else None
            self.cover_var.set(path)
            # The answer arrives on its own thread, after the frame was drawn for the box
            # as it stood then: the picture the lookup brought back is drawn now.
            self._show_crop()
            self._append(self.t("cover_found"))
            if asked == "link" and then is not None:
                # The run that waited for this picture goes on now that it is a file.
                self.root.after(0, then)
        elif asked == "link":
            # A link that gave no picture is not a cover: the box is left empty rather
            # than holding something every later reader of it would have to reject.
            self.cover_var.set("")
            self._show_crop()
            self._append(self.t("cover_link_failed"))
        else:
            self._append(self.t("cover_none"))


class ChapterList:
    """The pack's chapters, drawn inside the chapters card: listen to one, uncheck the
    ones to leave out.

    The pack stays open while the card is open, so listening costs no extra work.
    Durations and previews run on worker threads and post their results to a queue
    the Tk thread drains: widgets may only be touched from the thread that made
    them.

    The parts are drawn by one Treeview rather than a row of widgets each. A book
    cut to the sentence level has hundreds of parts, and X runs out of pixmaps
    long before that: the tree draws only the rows on screen, so the list stays
    scrollable at any level.
    """

    PART_COLUMNS = ("keep", "number", "title", "length")
    TICK_COLUMN = "#1"
    SHOWN_ROWS = 16

    def __init__(self, app: App, source: Path, parent: tk.Widget) -> None:
        self.app = app
        self.source = source
        self.events: queue.Queue = queue.Queue()
        self.packs = contextlib.ExitStack()
        # The pack is given up when the last thread reading it is done, not when
        # the card closes: a parse that outlived the card was reading a folder that
        # had already been deleted, and reported the pack's own files missing.
        weakref.finalize(self, self.packs.close)
        try:
            self.pack = self.packs.enter_context(open_pack(source))
        except (DaisyPackError, OSError) as exc:
            app._append(f"ERROR: {exc}")
            return

        self.cut = app.cut
        app.chapter_list = self
        # The chapter now playing, when the app started the player itself: only
        # then can the card stop it, and only one chapter plays at a time.
        self._playing: subprocess.Popen | None = None
        self.frame = ttk.Frame(parent)
        self.frame.grid(row=0, column=0, sticky="nsew")
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)

        listing = ttk.Frame(self.frame)
        listing.grid(row=0, column=0, sticky="nsew")
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.rows = ttk.Treeview(
            listing,
            columns=self.PART_COLUMNS,
            show="headings",
            height=self.SHOWN_ROWS,
            selectmode="browse",
        )
        self.rows.heading("keep", text="")
        self.rows.heading("number", text="#")
        self.rows.heading("title", text=app.t("chapters"))
        self.rows.heading("length", text=app.t("chapters_length"))
        self.rows.column("keep", width=34, stretch=False, anchor="center")
        self.rows.column("number", width=52, stretch=False, anchor="e")
        self.rows.column("title", width=320)
        self.rows.column("length", width=64, stretch=False, anchor="e")
        self.rows.grid(row=0, column=0, sticky="nsew")
        scroller = ttk.Scrollbar(listing, orient="vertical", command=self.rows.yview)
        scroller.grid(row=0, column=1, sticky="ns")
        self.rows.configure(yscrollcommand=scroller.set)
        self.rows.bind("<ButtonRelease-1>", self._click)
        self.rows.bind("<space>", lambda _event: self._toggle_selected())
        self.rows.bind("<Double-1>", lambda _event: self._play_selected())
        self.rows.bind("<Return>", lambda _event: self._play_selected())

        actions = ttk.Frame(self.frame)
        actions.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        actions.columnconfigure(1, weight=1)
        self.play_button = ttk.Button(
            actions, text=app.t("chapters_play"), command=self._play_or_stop
        )
        self.play_button.grid(row=0, column=0)
        self.status = ttk.Label(actions, text="")
        self.status.grid(row=0, column=1, sticky="w", padx=(10, 0))

        self._build()
        threading.Thread(target=self._measure, daemon=True).start()
        self.app.root.after(100, self._drain)

    def _build(self) -> None:
        """(Re)draw the part list for the level now chosen."""
        self.rows.delete(*self.rows.get_children())
        self.info, self.keep = [], []
        try:
            self.book = extract(self.pack, self.cut)
        except Exception as exc:  # a pack that will not be read has to say so here
            self._unread(exc)
            return
        self.info = chapters.describe(self.book, with_durations=False)
        self.cache = (
            Path(tempfile.gettempdir()) / "daisy2telmi-preview" / (slugify(self.book.title) or "pack")
        )

        for offset, info in enumerate(self.info):
            box = tk.BooleanVar(value=info.number not in self._dropped())
            self.keep.append(box)
            self.rows.insert(
                "",
                "end",
                iid=str(offset),
                values=(self._mark(box), info.number, info.title, ""),
            )
        self.status.configure(text="")

    def _unread(self, error: object) -> None:
        """Say what the pack could not be read as. The log is shut until it is asked
        for, and cut levels that never opened look like a book with no chapters."""
        message = self.app.t("chapters_unread").format(error=error)
        self.status.configure(text=message)
        self.app._append(f"ERROR: {message}")

    @staticmethod
    def _mark(box: tk.BooleanVar) -> str:
        """The tick box drawn as text: a row of the tree is not a widget to put one in."""
        return "☒" if box.get() else "☐"

    def _toggle(self, index: int) -> None:
        box = self.keep[index]
        box.set(not box.get())
        self.rows.set(str(index), "keep", self._mark(box))
        self._sync()

    def _click(self, event) -> str:
        """A click on the tick changes that part; anywhere else it just selects the row."""
        row = self.rows.identify_row(event.y)
        if row and self.rows.identify_column(event.x) == self.TICK_COLUMN:
            self._toggle(int(row))
        return ""

    def _selected(self) -> int | None:
        chosen = self.rows.selection()
        return int(chosen[0]) if chosen else None

    def _toggle_selected(self) -> None:
        index = self._selected()
        if index is not None:
            self._toggle(index)

    def _play_or_stop(self) -> None:
        """One button plays and stops. Two chapters over each other is not a choice
        anyone means to make, and there was no way back once a row was clicked."""
        if self._playing is not None:
            self._stop()
        else:
            self._play_selected()

    def _play_selected(self) -> None:
        index = self._selected()
        if index is not None:
            self._play(index)

    def _recut(self, level: str) -> None:
        """Redraw the list for the level the main window just chose.

        A different level is a different book: the old part numbers mean nothing.
        """
        if level == self.cut:
            return
        self.cut = level
        self._build()
        threading.Thread(target=self._measure, daemon=True).start()

    def _repack(self, source: Path) -> None:
        """Redraw the list for the pack the main window just opened.

        The card starts where the window starts, so a new pack is read the way it
        would be if the card had been shut and opened again.
        """
        chapters.stop_preview(self._playing)
        self._playing = None
        try:
            self.pack = self.packs.enter_context(open_pack(source))
        except (DaisyPackError, OSError) as exc:
            self.app._append(f"ERROR: {exc}")
            return
        self.source = source
        self.cut = self.app.cut
        self._build()
        threading.Thread(target=self._measure, daemon=True).start()

    def _measure(self) -> None:
        """Read the parts' lengths, for the row each one stands on."""
        cut = self.cut
        try:
            rows = chapters.describe(extract(self.pack, cut))
            self.events.put(("sizes", (cut, rows)))
        except Exception as exc:  # the pack's own problems belong in this window
            self.events.put(("unread", str(exc)))

    def _play(self, index: int) -> None:
        chapters.stop_preview(self._playing)
        self._playing = None
        self.play_button.state(["disabled"])
        self.status.configure(text=self.app.t("chapters_loading"))
        threading.Thread(
            target=self._render, args=(self.info[index], self.book.chapters[index]), daemon=True
        ).start()

    def _render(self, info: chapters.ChapterInfo, chapter) -> None:
        try:
            self.events.put(("play", (info.number, chapters.render_preview(info, chapter, self.cache))))
        except (chapters.ChapterError, audio.AudioError) as exc:
            self.events.put(("error", (info.number, str(exc))))

    def _stop(self) -> None:
        chapters.stop_preview(self._playing)
        self._playing = None
        self._enable()
        self.status.configure(text="")

    def _enable(self) -> None:
        """The button offers the one thing that makes sense now: Stop while a part
        plays, Listen otherwise."""
        self.play_button.state(["!disabled"])
        self.play_button.configure(
            text=self.app.t("chapters_stop" if self._playing is not None else "chapters_play")
        )

    def _drain(self) -> None:
        if not self.frame.winfo_exists():
            return
        while True:
            try:
                item = self.events.get_nowait()
            except queue.Empty:
                break
            kind, payload = item[0], item[1]
            if kind == "sizes":
                cut, rows = payload
                if cut != self.cut:
                    continue  # a rebuild already replaced the rows these were measured for
                for offset, info in enumerate(rows):
                    self.rows.set(str(offset), "length", chapters.format_seconds(info.seconds))
            elif kind == "unread":
                self._unread(payload)
            elif kind == "play":
                number, path = payload
                self.status.configure(
                    text=self.app.t("chapters_playing").format(n=number)
                )
                try:
                    self._playing = chapters.open_preview(path)
                except chapters.ChapterError as exc:
                    self._report("chapters_failed", number, exc)
                self._enable()
            else:
                number, reason = payload
                self._report("chapters_failed", number, reason)
                self._enable()
        if self._playing is not None and self._playing.poll() is not None:
            # The part ran to its end on its own: the button goes back to Listen.
            self._playing = None
            self._enable()
        self.app.root.after(100, self._drain)

    def _report(self, key: str, number: int, reason: object) -> None:
        """Say what went wrong under the user's cursor: the log is shut until it is
        asked for, which is why a failed preview used to look like nothing."""
        message = self.app.t(key).format(n=number, error=reason)
        self.status.configure(text=message)
        self.app._append(f"ERROR: {message}")

    def _close(self) -> None:
        # A card can be opened again before the first one is finished with, so an older
        # list must not clear the tracking of the one still open.
        if self.app.chapter_list is self:
            self.app.chapter_list = None
        self._sync()
        self.app.options["cut"] = self.cut
        settings.save(self.app.options)
        chapters.stop_preview(self._playing)
        self.frame.destroy()

    def _dropped(self) -> set[int]:
        """The parts left out of the book this card is reading.

        A part number is a number in one book's part list. The window can hold a
        pack this card was never opened on, and the numbers it left out there mean
        nothing among these rows.
        """
        return self.app.dropped if self.app.dropped_source == self.source else set()

    def _sync(self) -> None:
        """The parts left out are the card's answer, not something kept for a Close
        button: the story is written with whatever the ticks say at that moment."""
        self.app.dropped = {
            info.number for info, box in zip(self.info, self.keep) if not box.get()
        }
        self.app.dropped_source = self.source


class JobList:
    """The runs the window kept, in a window of their own.

    Each line is one job as it was kept: the pack, the folder it writes to, the player
    it is made for, and the level it was cut at. The first column is a tick box drawn as
    text - a row of a Treeview is not a widget to put one in - and the ticks are what the
    buttons under the table act on: which jobs to delete, and which to run.

    The jobs themselves live on the app, so one added while this window is shut is on the
    table when it opens again, and so is a list read back from a file.
    """

    JOB_COLUMNS = ("run", "pack", "out", "format", "cut")
    TICK_COLUMN = "#1"
    SHOWN_ROWS = 12

    def __init__(self, app: App) -> None:
        self.app = app
        self.ticked: list[bool] = []
        self.window = tk.Toplevel(app.root)
        self.window.title(app.t("jobs_list"))
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        set_icon(self.window)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        listing = ttk.Frame(self.window)
        listing.grid(row=0, column=0, sticky="nsew")
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.rows = ttk.Treeview(
            listing, columns=self.JOB_COLUMNS, show="headings", height=self.SHOWN_ROWS, selectmode="browse"
        )
        self._headings()
        self.rows.column("run", width=34, stretch=False, anchor="center")
        self.rows.column("pack", width=240)
        self.rows.column("out", width=240)
        self.rows.column("format", width=130, stretch=False)
        self.rows.column("cut", width=110, stretch=False)
        self.rows.grid(row=0, column=0, sticky="nsew")
        scroller = ttk.Scrollbar(listing, orient="vertical", command=self.rows.yview)
        scroller.grid(row=0, column=1, sticky="ns")
        self.rows.configure(yscrollcommand=scroller.set)
        self.rows.bind("<ButtonRelease-1>", self._click)
        self.rows.bind("<space>", lambda _event: self._toggle_selected())

        actions = ttk.Frame(self.window)
        actions.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        for column in range(6):
            actions.columnconfigure(column, uniform="jobs")
        self.all_button = app._button(actions, "jobs_all", self._all)
        self.all_button.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.delete_button = app._button(actions, "jobs_delete", self._delete)
        self.delete_button.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.edit_button = app._button(actions, "jobs_edit", self._edit)
        self.edit_button.grid(row=0, column=2, sticky="ew", padx=(0, 8))
        self.start_button = app._button(actions, "jobs_start", self._start, style="Work.TButton")
        self.start_button.grid(row=0, column=3, sticky="ew", padx=(0, 8))
        self.save_button = app._button(actions, "jobs_save", app._save_jobs)
        self.save_button.grid(row=0, column=4, sticky="ew", padx=(0, 8))
        self.import_button = app._button(actions, "jobs_import", app._import_jobs)
        self.import_button.grid(row=0, column=5, sticky="ew")
        self.refresh()

    def relabel(self) -> None:
        self.window.title(self.app.t("jobs_list"))
        self._headings()
        self.refresh()

    def _headings(self) -> None:
        app = self.app
        self.rows.heading("run", text="")
        self.rows.heading("pack", text=app.t("jobs_pack"))
        self.rows.heading("out", text=app.t("jobs_out"))
        self.rows.heading("format", text=app.t("jobs_format"))
        self.rows.heading("cut", text=app.t("jobs_cut"))

    def refresh(self) -> None:
        """(Re)draw the table from the jobs the app holds. A tick that no longer names a
        job is gone with it; a job that arrived since keeps the tick its place had."""
        kept = self.ticked
        self.ticked = [kept[index] if index < len(kept) else True for index in range(len(self.app.jobs))]
        self.rows.delete(*self.rows.get_children())
        for index, job in enumerate(self.app.jobs):
            self.rows.insert("", "end", iid=str(index), values=self._row(job, index))

    def _row(self, job: jobs.Job, index: int) -> tuple[str, ...]:
        """A job as one line. A format or a cut level this version does not know is
        written as the file names it, rather than losing the line."""
        fmt = self.app.t(f"fmt_{job.fmt.replace('-', '_')}") if job.fmt in FORMATS else job.fmt
        cut = self.app.t(f"cut_{job.cut}") if job.cut in CUT_LEVELS else job.cut
        return self._mark(self.ticked[index]), job.pack.name, str(job.out), fmt, cut

    @staticmethod
    def _mark(ticked: bool) -> str:
        return "☒" if ticked else "☐"

    def _toggle(self, index: int) -> None:
        self.ticked[index] = not self.ticked[index]
        self.rows.set(str(index), "run", self._mark(self.ticked[index]))

    def _click(self, event) -> str:
        """A click on the tick changes that job; anywhere else it just selects the line."""
        row = self.rows.identify_row(event.y)
        if row and self.rows.identify_column(event.x) == self.TICK_COLUMN:
            self._toggle(int(row))
        return ""

    def _toggle_selected(self) -> None:
        chosen = self.rows.selection()
        if chosen:
            self._toggle(int(chosen[0]))

    def _all(self) -> None:
        """The quick way to take the whole list. Unticking is done one line at a time."""
        self.ticked = [True] * len(self.app.jobs)
        self.refresh()

    def _ticked(self) -> list[jobs.Job]:
        return [job for index, job in enumerate(self.app.jobs) if self.ticked[index]]

    def _delete(self) -> None:
        """The ticked lines go, the rest keep their order."""
        left = [job for index, job in enumerate(self.app.jobs) if not self.ticked[index]]
        if len(left) == len(self.app.jobs):
            self.app._append(self.app.t("jobs_none"))
            return
        self.app.jobs = left
        self.app._jobs_dirty = True
        self.refresh()

    def _edit(self) -> None:
        """The selected line, put back into the window's own options so it can be changed.

        It leaves the list while that is done, so the run added back takes its place in the
        order instead of standing beside a copy of it. The list is a batch to run, not a
        place a story's settings are kept: a job opened and never added back is gone with
        the settings it held.
        """
        chosen = self.rows.selection()
        if not chosen:
            self.app._append(self.app.t("jobs_edit_none"))
            return
        index = int(chosen[0])
        job = self.app.jobs[index]
        opened = self.app._opened_pack()
        if (opened is None or opened.resolve() != job.pack.resolve()) and not self.app._may_replace("jobs_edit"):
            return
        self.app.jobs.pop(index)
        self.app._editing = index
        self.app._jobs_dirty = True
        self.refresh()
        self.app._show_job(job)

    def _start(self) -> None:
        self.app._start_batch(self._ticked())


def format_bytes(size: int) -> str:
    """A disk size the way a file list writes one: 940 KB, 12.4 MB."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def card_device(machine: str, mount: Path):
    """The keys the card mounted at `mount` carries."""
    if machine == "flam":
        return flam_device.read_mdf(mount / flam_device.MDF_FILE)
    return lunii_device.read_md(mount / lunii_device.MD_FILE)


class StoryPick:
    """The window that asks which story teller was meant.

    It opens when the app cannot tell: nothing was found mounted, or two different tellers
    are plugged in at once. Each button opens that teller's own list, with the folder it was
    found under written beneath it, so two cards answer with two names rather than with two
    identical buttons.

    A teller plugged in but left unmounted is mounted by the button, the way the command
    line does it. Only Linux is asked - Windows and macOS mount what is plugged in by
    themselves - so the button stands there and nowhere else.
    """

    def __init__(self, app: App, cards: dict[str, Path | None]) -> None:
        self.app = app
        self.cards = cards
        app.stories_pick = self
        self.window = tk.Toplevel(app.root)
        self.window.title(app.t("stories_window"))
        self.window.configure(background=PAPER)
        self.window.resizable(False, False)
        self.window.transient(app.root)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        set_icon(self.window)

        self.line = ttk.Label(self.window, wraplength=REPORT_WIDTH)
        self.line.grid(padx=14, pady=(12, 6))
        row = ttk.Frame(self.window)
        row.grid(padx=14, pady=(0, 12))
        self.folders: dict[str, ttk.Label] = {}
        for column, machine in enumerate(CARD_STORIES):
            cell = ttk.Frame(row)
            cell.grid(row=0, column=column, padx=(10, 0) if column else (0, 0))
            app._button(cell, f"machine_{machine}", lambda machine=machine: self._open(machine)).grid(
                row=0, column=0
            )
            self.folders[machine] = ttk.Label(cell, wraplength=180)
            self.folders[machine].grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.mount_button = None
        if sys.platform.startswith("linux"):
            self.mount_button = app._button(row, "stories_mount", self._mount)
            self.mount_button.grid(row=1, column=0, columnspan=len(CARD_STORIES), pady=(10, 0))
        self._show()

    def _show(self) -> None:
        """The line says what the window could not decide; each folder says what it did find."""
        found = [machine for machine, card in self.cards.items() if card is not None]
        self.line.configure(text=self.app.t("stories_which" if found else "stories_no_teller"))
        for machine, label in self.folders.items():
            card = self.cards.get(machine)
            label.configure(text=str(card) if card is not None else "")

    def relabel(self) -> None:
        self.window.title(self.app.t("stories_window"))
        self._show()

    def _close(self) -> None:
        self.app.stories_pick = None
        self.window.destroy()

    def _open(self, machine: str) -> None:
        self._close()
        self.app._show_stories_for(machine)

    def _mount(self) -> None:
        """Ask the machine to mount what it left unmounted, then say what was found.

        The desktop answers for its own session, so a teller plugged in after this window
        opened - or one the session would not mount on its own - is had here.
        """
        self.cards = {machine: self.app._card_for(machine) for machine in CARD_STORIES}
        found = [machine for machine, card in self.cards.items() if card is not None]
        if len(found) == 1:
            self._open(found[0])
            return
        self._show()


class CardStories:
    """The stories a mounted card holds, and the packs they can be saved as.

    The list is read off the card each time the window opens, so a story sent by another
    tool shows up without a restart. A line is named by the title the card itself carries
    - a Flam keeps one in the ciphered `info` of a story this tool wrote - then by the
    story lists the stores publish, which is the only name a Lunii story can have. A
    story neither knows is said to be unknown, and its uuid is on the line beside it.

    A card is a slow disk, so reading it and writing packs out of it run on a thread of
    their own, and the answers come back through the window's own queue.
    """

    STORY_COLUMNS = ("pick", "name", "origin", "uuid", "size")
    TICK_COLUMN = "#1"
    # A card holds dozens of stories and this window exists to read them, so it opens as
    # tall as the screen allows rather than at the ten rows its list used to ask for. The
    # list is stretched to whatever the window actually got; the row count is only what it
    # asks Tk for. Never taller than the screen: a window hanging above it cannot be dragged
    # far enough up to show what is cut off, the reason `_fit_window` gives for the main one.
    SHOWN_ROWS = 20
    WIDTH = 900
    HEIGHT = 640
    MIN_HEIGHT = 320

    def __init__(self, app: App, machine: str) -> None:
        self.app = app
        self.machine = machine
        self.module = CARD_DEVICES[machine]
        self.mount: Path | None = None
        self.stories: list = []
        self.ticked: list[bool] = []
        self._reading = False
        self._held: tuple[str, str] | None = None
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.window = tk.Toplevel(app.root)
        self.window.title(app.t("stories_window"))
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        set_icon(self.window)
        self.window.geometry(f"{self.WIDTH}x{self._open_height()}")
        self.window.minsize(640, self.MIN_HEIGHT)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        listing = ttk.Frame(self.window)
        listing.grid(row=0, column=0, sticky="nsew")
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.rows = ttk.Treeview(
            listing, columns=self.STORY_COLUMNS, show="headings", height=self.SHOWN_ROWS, selectmode="browse"
        )
        self._headings()
        self.rows.column("pick", width=34, stretch=False, anchor="center")
        self.rows.column("name", width=190)
        self.rows.column("origin", width=132, stretch=False)
        self.rows.column("uuid", width=306, stretch=False)
        self.rows.column("size", width=78, stretch=False, anchor="e")
        self.rows.grid(row=0, column=0, sticky="nsew")
        scroller = ttk.Scrollbar(listing, orient="vertical", command=self.rows.yview)
        scroller.grid(row=0, column=1, sticky="ns")
        self.rows.configure(yscrollcommand=scroller.set)
        self.rows.bind("<ButtonRelease-1>", self._click)
        self.rows.bind("<space>", lambda _event: self._toggle_selected())

        footer = ttk.Frame(self.window)
        footer.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        for column in range(5):
            footer.columnconfigure(column, uniform="stories")
        self.space_line = ttk.Label(footer, text="", wraplength=REPORT_WIDTH)
        self.space_line.grid(row=0, column=0, columnspan=5, sticky="w")
        self.all_var = tk.BooleanVar(value=True)
        self.all_button = app._check(footer, "stories_all", self.all_var, self._set_all)
        self.all_button.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.save_button = app._button(footer, "stories_save", self._save)
        self.save_button.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(6, 0))
        self.backup_button = app._button(footer, f"stories_backup_{machine}", self._backup_all)
        self.backup_button.grid(row=1, column=2, sticky="ew", padx=(0, 8), pady=(6, 0))
        self.send_button = app._button(footer, "stories_send", self._send, style="Work.TButton")
        self.send_button.grid(row=1, column=3, sticky="ew", padx=(0, 8), pady=(6, 0))
        # Last, and without the accent the send button carries: this is the one button on
        # the row that takes something off the card instead of putting something on it.
        self.delete_button = app._button(footer, "stories_delete", self._delete)
        self.delete_button.grid(row=1, column=4, sticky="ew", pady=(6, 0))
        # A card is a slow disk: without the wheel, a backup that takes a minute reads as
        # a window that stopped answering. It stands at the end of the button row, so it
        # reads as those four buttons' own state.
        self.progress = Wheel(footer, max(WORK_WHEEL, self.send_button.winfo_reqheight()))
        self.progress.grid(row=1, column=5, padx=(12, 0), pady=(6, 0))

        self.drop_line = None
        if DND_FILES:
            self.drop_line = ttk.Label(footer, text=app.t("stories_drop"), wraplength=REPORT_WIDTH)
            self.drop_line.grid(row=2, column=0, columnspan=6, sticky="w", pady=(6, 0))
            self.window.drop_target_register(DND_FILES)
            self.window.dnd_bind("<<Drop>>", self._on_drop)

        self.window.after(200, self._drain)
        self.refresh()

    def _open_height(self) -> int:
        """How tall the window may open: `HEIGHT`, unless the screen is shorter than it."""
        room = self.window.winfo_screenheight() - 2 * WINDOW_MARGIN
        return max(self.MIN_HEIGHT, min(self.HEIGHT, room))

    def relabel(self) -> None:
        self.window.title(self.app.t("stories_window"))
        self._headings()
        if self.drop_line is not None:
            self.drop_line.configure(text=self.app.t("stories_drop"))
        self.refresh()

    def _headings(self) -> None:
        app = self.app
        self.rows.heading("pick", text="")
        self.rows.heading("name", text=app.t("stories_name"))
        self.rows.heading("origin", text=app.t("stories_origin"))
        self.rows.heading("uuid", text=app.t("stories_uuid"))
        self.rows.heading("size", text=app.t("stories_size"))

    def refresh(self, answer: tuple[str, str] | None = None) -> None:
        """Read the card again: what it holds is the list, and nothing else is.

        The read walks every story folder on a slow disk and names each one, so it runs on
        the window's worker thread with the wheel turning. A window that went still while
        it read looked like a window that had stopped answering.

        `answer` is what the line under the list must still say once the read comes back.
        A job's report is the line the user is looking at; the space line the read brings
        would only push it away a moment after it appeared.
        """
        if self._reading:
            return
        self._held = answer
        self.mount = self.app._card_for(self.machine)
        self.stories = []
        self.ticked = []
        self.all_var.set(False)
        self.rows.delete(*self.rows.get_children())
        if self.mount is None:
            self._foot(self.app.t(f"{self.machine}_not_mounted"), ALERT)
            return
        mount, language = self.mount, self.app.language_var.get()
        self._reading = True
        self._start(lambda: self._read(mount, language))

    def _read(self, mount: Path, language: str) -> tuple:
        try:
            return ("listed", self.module.stories(mount, language), "")
        except (flam_device.FlamDeviceError, lunii_device.LuniiDeviceError, OSError) as exc:
            return ("listed", [], str(exc))

    def _listed(self, stories: list, unread: str) -> None:
        self._reading = False
        self.stories = stories
        self.ticked = [True] * len(stories)
        self.all_var.set(bool(stories))
        for index, story in enumerate(stories):
            self.rows.insert(
                "", "end", iid=str(index),
                values=(
                    self._mark(self.ticked[index]),
                    story.title or self.app.t("story_name_unknown"),
                    self.app.t(story_origin.label(story.origin)),
                    story.uuid,
                    format_bytes(story.bytes),
                ),
            )
        if unread:
            self._foot(unread, ALERT)
        elif self._held is not None:
            self._foot(*self._held)
        elif not stories:
            self._foot(self.app.t("stories_empty").format(machine=self.app.t(f"machine_{self.machine}")), ALERT)
        else:
            self._foot(
                self.app.t("stories_space").format(
                    card=self.mount, size=format_bytes(self.module.free_space(self.mount))
                ),
                INK,
            )

    def _foot(self, text: str, colour: str) -> None:
        self.space_line.configure(text=text, foreground=colour)

    @staticmethod
    def _mark(ticked: bool) -> str:
        return "☒" if ticked else "☐"

    def _toggle(self, index: int) -> None:
        self.ticked[index] = not self.ticked[index]
        self.rows.set(str(index), "pick", self._mark(self.ticked[index]))
        self.all_var.set(all(self.ticked))

    def _set_all(self) -> None:
        """The tick under the list is the state of every line at once."""
        value = bool(self.all_var.get())
        self.ticked = [value] * len(self.stories)
        for index in range(len(self.stories)):
            self.rows.set(str(index), "pick", self._mark(value))

    def _click(self, event) -> str:
        """A click on the tick changes that story; anywhere else it just selects the line."""
        row = self.rows.identify_row(event.y)
        if row and self.rows.identify_column(event.x) == self.TICK_COLUMN:
            self._toggle(int(row))
        return ""

    def _toggle_selected(self) -> None:
        chosen = self.rows.selection()
        if chosen:
            self._toggle(int(chosen[0]))

    def _chosen(self) -> list:
        return [story for index, story in enumerate(self.stories) if self.ticked[index]]

    def _save(self) -> None:
        """The ticked stories, each written out as a pack. One story is asked for a name of
        its own, under the folder it is saved into; several go into a folder as they are
        named on the card."""
        if not self._card_ready():
            return
        chosen = self._chosen()
        if not chosen:
            self._foot(self.app.t("stories_none"), ALERT)
            self.app._append(self.app.t("stories_none"))
            return
        if len(chosen) == 1:
            story = chosen[0]
            file = self.app._browse(
                "stories_save", "", "save", name=self.module.save_name(story), option="output_dir"
            )
            if file:
                target = Path(file)
                self._start(lambda: self._backup([story], target.parent, target.name))
            return
        folder = self.app._browse("stories_save", "", "folder", option="output_dir")
        if folder:
            self._start(lambda: self._backup(chosen, Path(folder)))

    def _backup_all(self) -> None:
        """Every story on the card at once, which is said out loud before it is done."""
        if not self._card_ready():
            return
        if not self.stories:
            self._foot(self.app.t("stories_empty").format(machine=self.app.t(f"machine_{self.machine}")), ALERT)
            self.app._append(self.app.t("stories_empty").format(machine=self.app.t(f"machine_{self.machine}")))
            return
        asked = self.app.t("stories_backup_ask").format(
            n=len(self.stories), machine=self.app.t(f"machine_{self.machine}")
        )
        if not messagebox.askokcancel(self.app.t(f"stories_backup_{self.machine}"), asked):
            return
        folder = self.app._browse(f"stories_backup_{self.machine}", "", "folder", option="output_dir")
        if folder:
            self._start(lambda: self._backup(list(self.stories), Path(folder)))

    def _delete(self) -> None:
        """The ticked stories, taken off the card.

        Said out loud before anything is touched: this is the only button here that the
        window cannot undo afterwards - only a pack saved off the card earlier can put a
        story back on it."""
        if not self._card_ready():
            return
        chosen = self._chosen()
        if not chosen:
            self._foot(self.app.t("stories_none"), ALERT)
            self.app._append(self.app.t("stories_none"))
            return
        asked = self.app.t("stories_delete_ask").format(
            n=len(chosen), machine=self.app.t(f"machine_{self.machine}")
        )
        if not messagebox.askokcancel(self.app.t("stories_delete"), asked):
            return
        self._start(lambda: self._remove(chosen))

    def _send(self) -> None:
        """A pack from the disk, written onto the card. A pack for the other machine is refused."""
        if not self._card_ready():
            return
        path = self.app._browse("stories_send", "", "file", option="input_dir")
        if path:
            self._send_pack(Path(path))

    def _on_drop(self, event) -> None:
        """A pack dropped on the list goes onto the card the way the button sends one.
        Several are sent one after the other; one this card cannot take is refused the
        same way, and offered to the jobs list only when it is the only thing dropped."""
        if not self._card_ready():
            return
        dropped = [Path(text) for text in self.window.tk.splitlist(event.data)]
        accepted = [pack for pack in dropped if self.module.is_pack(pack)]
        for pack in dropped:
            if pack not in accepted:
                self._refused(pack)
        if not accepted:
            if len(dropped) == 1:
                self._offer_job(dropped[0])
            return
        self._start(lambda: self._install(accepted))

    def _send_pack(self, pack: Path) -> None:
        if not self.module.is_pack(pack):
            self._refused(pack)
            self._offer_job(pack)
            return
        self._start(lambda: self._install([pack]))

    def _refused(self, pack: Path) -> None:
        refused = self.app.t("stories_wrong_format").format(
            pack=pack.name, machine=self.app.t(f"machine_{self.machine}")
        )
        self.app._append(f"ERROR: {refused}")
        self._foot(refused, ALERT)

    def _offer_job(self, pack: Path) -> None:
        """A story written for another card is a story to convert, so the refused file is
        offered to the jobs list aimed at this card instead of being sent back to the folder
        it came from. The job holds the window's own settings: what a refused story says
        about how it should be converted is a guess, and the list can be edited after."""
        asked = self.app.t("stories_send_job").format(
            pack=pack.name, machine=self.app.t(f"machine_{self.machine}")
        )
        if not messagebox.askokcancel(self.app.t("stories_send"), asked):
            return
        self.app.jobs.append(
            jobs.Job(
                pack=pack,
                out=self.app._out_dir(),
                fmt=MACHINE_FORMATS[self.machine][-1],
                install_on=self.machine,
            )
        )
        self.app._append(self.app.t("jobs_added").format(pack=pack.name), counted=False)
        if self.app.jobs_window is not None:
            self.app.jobs_window.refresh()

    def _card_ready(self) -> bool:
        """The card may have been pulled out since the window was opened."""
        self.mount = self.app._card_for(self.machine)
        if self.mount is None:
            self.app._append(f"ERROR: {self.app.t(f'{self.machine}_not_mounted')}")
            self.refresh()
            return False
        return True

    def _backup(self, chosen: list, dest: Path, name: str = "") -> tuple:
        written, failed = 0, []
        for index, story in enumerate(chosen, start=1):
            self.events.put(("saving", story.name, index, len(chosen)))
            try:
                out = self.module.backup(self.mount, story.uuid, dest, name or story.title)
            except (flam_device.FlamDeviceError, lunii_device.LuniiDeviceError, OSError) as exc:
                failed.append(f"{story.name}: {exc}")
                continue
            written += 1
            self.events.put(("pack", out.name))
        return ("saved", written, str(dest), failed)

    def _install(self, packs: list[Path]) -> tuple:
        folders = []
        for pack in packs:
            self.events.put(("sending", pack.name))
            folder = self.module.install(pack, card_device(self.machine, self.mount), self.mount)
            folders.append(folder.name)
            self.events.put(("sent", folder.name))
        return ("sent", folders)

    def _remove(self, chosen: list) -> tuple:
        """The worker's half of the delete: one story at a time, so a card that refuses
        one of them still loses the others."""
        gone, failed = 0, []
        for index, story in enumerate(chosen, start=1):
            self.events.put(("deleting", story.name, index, len(chosen)))
            try:
                self.module.delete(self.mount, story.uuid)
            except (flam_device.FlamDeviceError, lunii_device.LuniiDeviceError, OSError) as exc:
                failed.append(f"{story.name}: {exc}")
                continue
            gone += 1
        return ("deleted", gone, failed)

    def _saving(self, story: str, index: int, total: int) -> str:
        if total == 1:
            return self.app.t("stories_saving_one").format(story=story)
        return self.app.t("stories_saving").format(story=story, n=index, total=total)

    def _deleting(self, story: str, index: int, total: int) -> str:
        if total == 1:
            return self.app.t("stories_deleting_one").format(story=story)
        return self.app.t("stories_deleting").format(story=story, n=index, total=total)

    def _start(self, work) -> None:
        for button in (self.save_button, self.backup_button, self.send_button, self.delete_button):
            button.state(["disabled"])
        self.progress.start()
        threading.Thread(target=self._guard, args=(work,), daemon=True).start()

    def _guard(self, work) -> None:
        try:
            self.events.put(("result", work()))
        except Exception as exc:
            # The buttons were handed to this thread, and only an event gives them back.
            # A fault the card modules never name - on a card nobody here has seen - has
            # to reach the window, or the job ends with greyed buttons and no word said.
            log.error("%s: %s", type(exc).__name__, exc, exc_info=True)
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))

    def _drain(self) -> None:
        if not self.window.winfo_exists():
            return
        while True:
            try:
                item = self.events.get_nowait()
            except queue.Empty:
                break
            # The job names what it is on but never words it: a Tk variable read from the
            # worker thread is an error, so the window puts the words on here.
            if item[0] == "saving":
                self._foot(self._saving(item[1], item[2], item[3]), INK)
                continue
            if item[0] == "sending":
                self._foot(self.app.t("stories_sending").format(pack=item[1]), INK)
                continue
            if item[0] == "deleting":
                self._foot(self._deleting(item[1], item[2], item[3]), INK)
                continue
            if item[0] == "pack":
                self.app._append(self.app.t("stories_saved_one").format(pack=item[1]))
                continue
            if item[0] == "sent":
                self.app._append(self.app.t("stories_sent").format(name=item[1]))
                continue
            for button in (self.save_button, self.backup_button, self.send_button, self.delete_button):
                button.state(["!disabled"])
            self.progress.stop()
            if item[0] == "error":
                self.app._append(f"ERROR: {item[1]}")
                self.refresh((str(item[1]), ALERT))
                continue
            result = item[1]
            if result[0] == "listed":
                self._listed(result[1], result[2])
                continue
            if result[0] == "sent":
                folders = result[1]
                answer = (
                    self.app.t("stories_sent").format(name=folders[0])
                    if len(folders) == 1
                    else self.app.t("stories_sent_many").format(n=len(folders))
                )
                self.refresh((answer, INK))
                continue
            if result[0] == "deleted":
                gone, failed = result[1], result[2]
                for line in failed:
                    self.app._append(f"ERROR: {line}")
                answer = self.app.t("stories_deleted").format(
                    n=gone, machine=self.app.t(f"machine_{self.machine}")
                )
                self.app._append(answer)
                # The list is read off the card again: what the card holds is the list, and
                # a story taken off it must leave the window on the same read that added
                # one does. The answer is handed along so the re-read does not erase it.
                self.refresh((failed[0] if failed else answer, ALERT if failed else INK))
                continue
            _, written, dest, failed = result
            for line in failed:
                self.app._append(f"ERROR: {line}")
            answer = self.app.t("stories_saved").format(n=written, path=dest)
            self.app._append(answer)
            # The line under the list is the only answer this window shows, and it is the
            # one the user is looking at: the report it also writes lands in the main
            # window, behind this one. It is handed to the re-read for the same reason -
            # the space line that read brings must not replace it.
            self.refresh((failed[0] if failed else answer, ALERT if failed else INK))
        self.window.after(200, self._drain)


class Settings:
    """The rows a settings window is made of: labels, boxes, ticks and folder fields.

    Both windows below are built the same way, so the helpers live here: the boxes
    show translated names, and each one keeps its own list of keys in the same order
    as the values it displays, reading the choice back by index.
    """

    def __init__(self, app: App, title_key: str, parent: tk.Widget | None = None) -> None:
        self.app = app
        if parent is None:
            self.top = tk.Toplevel(app.root)
            self.top.title(app.t(title_key))
            self.top.configure(background=PAPER)
            self.top.resizable(False, False)
            self.top.columnconfigure(0, weight=1)
            self.top.rowconfigure(0, weight=1)
            # The Options page asks for 1106 px, more than a 1080-tall screen leaves room
            # for, and Tk cuts whatever hangs past the bottom of a window: its last row -
            # the Close button - was off-screen. The page stands on a canvas, so a window
            # shorter than what it carries still reaches its last row.
            body = ttk.Frame(self.top)
            body.grid(sticky="nsew")
            body.columnconfigure(0, weight=1)
            body.rowconfigure(0, weight=1)
            self.page_canvas = tk.Canvas(body, highlightthickness=0, borderwidth=0, background=PAPER)
            self.page_bar = ttk.Scrollbar(body, orient="vertical", command=self.page_canvas.yview)
            self.page_canvas.configure(yscrollcommand=self.page_bar.set, yscrollincrement=1)
            self.page_canvas.grid(row=0, column=0, sticky="nsew")
            host: tk.Widget = self.page_canvas
        else:
            # Built inside a card of the main window: the card is the page's frame, so
            # there is no window to title and no window to shut.
            self.top = None
            host = parent
        self.grid = ttk.Frame(host, padding=12)
        if self.top is None:
            self.grid.grid(sticky="nsew")
        self.grid.columnconfigure(1, weight=1)
        self.folders: dict[str, ttk.Combobox] = {}
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.grid.after(200, self._drain)
        if self.top is not None:
            self.page_window = self.page_canvas.create_window((0, 0), window=self.grid, anchor="nw")
            self.grid.bind("<Configure>", self._page_fitted)
            self.page_canvas.bind("<Configure>", self._page_canvas_fitted)
            for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.top.bind(event, self._page_wheel, add="+")
            # The window's own button is the other way this page closes, and Tk's answer
            # to it is to throw the window away: everything typed in a box that had not
            # been applied yet was lost with it.
            self.top.protocol("WM_DELETE_WINDOW", self._close)
            # The page is built after this returns, so the height it asks for is only
            # known once the subclass has laid its rows out.
            self.grid.after(REFIT_WAIT, self._fit_page)

    def _fit_page(self) -> None:
        """Open the window no taller than the screen, and give it a bar when the page is taller."""
        if not self.top.winfo_exists():
            return
        self.top.update_idletasks()
        room = (
            self.top.winfo_screenwidth() - 2 * WINDOW_MARGIN,
            self.top.winfo_screenheight() - 2 * WINDOW_MARGIN,
        )
        width = min(self.grid.winfo_reqwidth(), room[0])
        height = min(self.grid.winfo_reqheight(), room[1])
        self.top.geometry(f"{width}x{height}")
        self.page_canvas.itemconfigure(self.page_window, width=width)
        self._show_page_bar(self.grid.winfo_reqheight() > height)

    def _page_canvas_fitted(self, _event: tk.Event) -> None:
        self.page_canvas.itemconfigure(self.page_window, width=self.page_canvas.winfo_width())
        self._show_page_bar(self.grid.winfo_reqheight() > self.page_canvas.winfo_height())

    def _page_fitted(self, _event: tk.Event) -> None:
        """What the canvas can reach is whatever its content asks for, however it changed."""
        self.page_canvas.configure(scrollregion=self.page_canvas.bbox("all"))
        self._show_page_bar(self.grid.winfo_reqheight() > self.page_canvas.winfo_height())

    def _show_page_bar(self, needed: bool) -> None:
        """The bar stands only when there is something to reach."""
        if needed and self.page_bar.winfo_manager() != "grid":
            self.page_bar.grid(row=0, column=1, sticky="ns")
        elif not needed and self.page_bar.winfo_manager() == "grid":
            self.page_bar.grid_forget()

    def _page_wheel(self, event: tk.Event) -> None:
        """A notch anywhere on the window moves the page, unless it landed on a widget the
        wheel already moves."""
        if isinstance(event.widget, WHEEL_OWN_WIDGETS):
            return
        if event.delta:
            notches = -event.delta / (1 if sys.platform == "darwin" else 120)
        else:
            notches = -1 if event.num == 4 else 1
        self.page_canvas.yview_scroll(int(notches) * WHEEL_NOTCH, "units")

    def _label_text(self, key: str | None, labels: dict[str, str] | None = None) -> str:
        # "off" means two different things here: a silent card on one row, no
        # speech engine on another, so the row's own table decides which.
        if labels and key in labels:
            return self.app.t(labels[key])
        if key is None:
            return self.app.t("voice_default")
        if key == "auto":
            return self.app.t("engine_auto")
        if key == "off":
            return self.app.t("engine_off")
        if key in LANGUAGES:
            return f"{key} - {LANGUAGES[key].name}"
        return tts.LABELS.get(key, key)

    def _combo(
        self, parent: tk.Widget, keys: list[str | None], current: str | None,
        names: dict[str, str] | None = None,
    ) -> ttk.Combobox:
        box = ttk.Combobox(parent, values=[self._label_text(k, names) for k in keys], state="readonly", width=26)
        box.set(self._label_text(current if current in keys else keys[0], names))
        return box

    def _chosen(
        self, box: ttk.Combobox, keys: list[str | None], names: dict[str, str] | None = None
    ) -> str | None:
        labels = [self._label_text(k, names) for k in keys]
        try:
            return keys[labels.index(box.get())]
        except ValueError:
            return keys[0]

    def _row(self, parent: ttk.Frame, key: str, row: int, widget: tk.Widget) -> None:
        ttk.Label(parent, text=self.app.t(key)).grid(row=row, column=0, sticky="w", pady=4)
        widget.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)

    def _check(self, parent: ttk.Frame, key: str, row: int, var: tk.BooleanVar) -> None:
        """The tick and its words in one widget: a label in the left column would
        leave the box a hand's width from the sentence it belongs to."""
        ttk.Checkbutton(parent, text=self.app.t(key), variable=var).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=4
        )

    def _folder(self, parent: ttk.Frame, key: str, row: int, value: str | None, option: str = "") -> ttk.Combobox:
        """A folder that can be typed as well as picked, with the folders it held before.

        `option` is the setting the box answers for. Given, the box offers the folders
        that setting has been pointed at, and applies the folder as soon as one is typed
        in or picked out of that list, so the window answers the new folder while this
        page is still open.
        """
        line = ttk.Frame(parent)
        box = ttk.Combobox(line, width=28, values=settings.folder_choices(self.app.options, option))
        box.insert(0, value or "")
        box.pack(side="left")
        ttk.Button(line, text=self.app.t("browse_output"), command=lambda: self._pick_folder(box, option)).pack(
            side="left", padx=(6, 0)
        )
        if option:
            self.folders[option] = box
            for event in ("<Return>", "<<ComboboxSelected>>", "<FocusOut>"):
                box.bind(event, lambda _event, name=option: self._folder_answer(name))
        self._row(parent, key, row, line)
        return box

    def _pick_folder(self, box: ttk.Combobox, option: str = "") -> None:
        path = self.app._browse("browse_output", box.get(), "folder")
        if path:
            box.delete(0, "end")
            box.insert(0, path)
            if option:
                self._folder_answer(option)

    def _folder_answer(self, option: str) -> None:
        """The folder one box now holds, put into the running window at once.

        Every part of the window that shows a folder reads it from the options, so the
        answer is the option itself plus the lines that were drawn from it: the paths
        line under the buttons, and the folder the next file list opens in.
        """
        folder = self.folders[option].get().strip() or None
        if self.app.options.get(option) != folder:
            # The folder left behind stays pickable: it is the one the last story went
            # to, and a folder typed over it is not always the answer.
            settings.remember_folder(self.app.options, option, self.app.options.get(option))
            settings.remember_folder(self.app.options, option, folder)
            self.app.options[option] = folder
            if option == "input_dir":
                # A folder the user named beats the one a file list happened to end in.
                self.app.options["last_dir"] = None
            self._save({option: folder})
        if option == "input_dir":
            self.folders_hint.configure(
                text=self.app.t("opt_input_hint" if folder else "opt_input_unset")
            )
        elif option == "output_dir":
            self.app.out_var.set(folder or "")

    def _save(self, options: dict) -> None:
        self.app.options.update(options)
        try:
            settings.save(self.app.options)
        except OSError as exc:
            self.app._append(f"ERROR: could not save options: {exc}")

    def _drain(self) -> None:
        """Whatever a background job finished, in the order the jobs were started."""
        if not self.grid.winfo_exists():
            return
        try:
            while True:
                self.finished(*self.events.get_nowait())
        except queue.Empty:
            pass
        self.grid.after(200, self._drain)

    def finished(self, kind: str, result: object) -> None:
        """What a finished job changes: each page answers for the jobs it started."""


# Where a machine without a Python is sent to get one.
PYTHON_URL = "https://www.python.org/downloads/"


class Options(Settings):
    """The app's own settings, saved when the window closes.

    The voices are not here: they have a page of their own, because everything that
    goes with them - a voice per page, a reference clip, a sample to clone - is a
    page's worth, and what a card says is asked there beside the voice that says it.
    The engine and the Python it runs on are here, because they are
    one choice for the whole app, and finding a Python is the one thing on that page
    a user has to go and do themselves. Every engine the app can install has its own
    button here, so a machine can be given the voice it wants before a story is opened.
    """

    def __init__(self, app: App) -> None:
        super().__init__(app, "opt_title")

        self.language_keys = list(LANGUAGES)
        self._probe = 0
        self._answered = 0
        self._cover_probe = 0

        # The language row keeps a frame of its own, so the line naming the machine it
        # was read off stands under the box it belongs to and not in the page's rows.
        language = ttk.Frame(self.grid)
        language.grid(row=0, column=0, columnspan=2, sticky="ew")
        language.columnconfigure(1, weight=1)
        self.language_box = self._combo(language, self.language_keys, app.options["language"])
        self._row(language, "opt_language", 0, self.language_box)
        self.machine_language = ttk.Label(language, text=self._machine_line(), style="Brand.TLabel")
        self.machine_language.grid(row=1, column=0, columnspan=2, sticky="w")
        # The bar is not asked for here: the system's own bar is kept everywhere Tk can
        # only lose it by handing the window back to the app, and macOS is the one
        # system where it can be hidden and leave the window managed. Autoplay is not
        # asked here either: it belongs with the chapters it advances through.

        engine = ttk.Labelframe(self.grid, text=app.t("speech_section"), padding=(10, 6))
        engine.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        engine.columnconfigure(1, weight=1)
        self.python_box = ttk.Entry(engine, width=28)
        # A path an older version wrote here is one of the app's own environments, not a
        # Python the user chose. It is no base for anything, and leaving it in the box
        # would have the next install asked for it.
        saved = app.options["python"] or ""
        self.python_box.insert(0, "" if tts._own(saved) else saved)
        self._row(engine, "opt_python", 0, self.python_box)
        self.engine_state = ttk.Label(engine, text="")
        self.engine_state.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        # Every engine the app can install has its own button, so a machine can be set
        # up with the voice it wants before a story is opened.
        installs = ttk.Frame(engine)
        self.install_buttons = {}
        for name in tts.PACKAGES:
            button = ttk.Button(
                installs,
                text=app.t("speech_install").format(engine=tts.LABELS[name]),
                command=lambda chosen=name: self._install_engine(chosen),
            )
            button.pack(side="left", padx=(0, 6))
            self.install_buttons[name] = button
        installs.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        # An engine cannot be installed on a machine with no Python to build it with,
        # so the page says where to get one rather than leave the install to fail.
        self.python_button = ttk.Button(engine, text=app.t("speech_get_python"), command=self._get_python)
        self.python_button.grid(row=3, column=1, sticky="e", pady=(6, 0))
        self.python_button.grid_remove()
        ttk.Label(engine, text=app.t("speech_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self.python_box.bind("<FocusOut>", lambda _e: self._python_changed())
        self._show_engines()

        # The cover models are installed the same way an engine is: their own Python
        # environment, a pinned snapshot of packages, and big model files kept out of
        # it. They are asked for here rather than at the first Auto cover press,
        # because 180 MB is not something to wait for mid-conversion.
        cover = ttk.Labelframe(self.grid, text=app.t("cover_section"), padding=(10, 6))
        cover.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        cover.columnconfigure(1, weight=1)
        self.cover_state = ttk.Label(cover, text="")
        self.cover_state.grid(row=0, column=0, columnspan=2, sticky="w")
        self.cover_button = ttk.Button(cover, text=app.t("cover_install"), command=self._install_cover)
        self.cover_button.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.cover_python_button = ttk.Button(cover, text=app.t("speech_get_python"), command=self._get_python)
        self.cover_python_button.grid(row=1, column=1, sticky="e", pady=(6, 0))
        self.cover_python_button.grid_remove()
        ttk.Label(cover, text=app.t("cover_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self._show_cover_state()

        # The names a card's stories go by are published by the stores that sold them,
        # and a store adds stories: the lists are fetched once on their own, and can be
        # asked for again here.
        names = ttk.Labelframe(self.grid, text=app.t("story_names_section"), padding=(10, 6))
        names.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        names.columnconfigure(1, weight=1)
        self.names_state = ttk.Label(names, text="")
        self.names_state.grid(row=0, column=0, columnspan=2, sticky="w")
        self.names_button = ttk.Button(names, text=app.t("story_names_update"), command=self._update_story_names)
        self.names_button.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(names, text=app.t("story_names_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self._show_story_names()

        folders = ttk.Labelframe(self.grid, text=app.t("opt_section_folders"), padding=(10, 6))
        folders.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        folders.columnconfigure(1, weight=1)
        self.input_box = self._folder(folders, "opt_input_dir", 0, app.options["input_dir"], "input_dir")
        self.output_box = self._folder(folders, "output_label", 1, app.options["output_dir"], "output_dir")
        # Telmi-Sync lists its own stories folder every time it starts, so a story
        # written there is on its shelf without an import. The folder is Telmi-Sync's
        # to make: a machine it has never run on has none, and nothing here makes one.
        self.telmi_button = ttk.Button(folders, text=app.t("browse_stories"), command=self._telmi_stories)
        self.telmi_button.grid(row=2, column=1, sticky="e", pady=(6, 0))
        # A machine that mounts its disks somewhere the app cannot walk - a folder two
        # deep, a mount point of its own - is given each card's folder once here. A
        # folder is only ever used when the files that hold that card's keys sit at its
        # root, so a wrong folder cannot send a story to the wrong disk.
        self.flam_box = self._folder(folders, "opt_flam_mount", 3, app.options["flam_mount"])
        ttk.Label(folders, text=app.t("opt_flam_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self.lunii_box = self._folder(folders, "opt_lunii_mount", 5, app.options["lunii_mount"])
        ttk.Label(folders, text=app.t("opt_lunii_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self.merlin_box = self._folder(folders, "opt_merlin_mount", 7, app.options["merlin_mount"])
        ttk.Label(folders, text=app.t("opt_merlin_hint"), style="Brand.TLabel", wraplength=380).grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        asked = "opt_input_hint" if app.options.get("input_dir") else "opt_input_unset"
        self.folders_hint = ttk.Label(folders, text=app.t(asked), style="Brand.TLabel", wraplength=380)
        self.folders_hint.grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))

        self.close_button = ttk.Button(self.grid, text=app.t("opt_close"), command=self._close)
        self.close_button.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))

    def _machine_line(self) -> str:
        """The language the machine was read as, and the file or setting it was read from.

        A window that starts in the wrong language on a machine set to another one is a
        question about this line: it names what the app could actually see.
        """
        code, source = settings.machine_language()
        if not source:
            return ""
        return self.app.t("opt_language_machine").format(language=LANGUAGES[code].name, source=source)

    def _telmi_stories(self) -> None:
        stories = Path.home() / ".telmi" / "stories"
        if not stories.is_dir():
            self.app._append(f"no Telmi-Sync stories folder at {stories}: run Telmi-Sync once, or pick a folder yourself")
            return
        self.output_box.delete(0, "end")
        self.output_box.insert(0, str(stories))
        self._folder_answer("output_dir")

    def engine(self) -> str:
        """The engine the speech page left saved: this window installs that one."""
        return self.app.options["tts"]

    def _show_engines(self) -> None:
        """Ask every engine the app can install whether it is there, off the window's thread.

        Answering means starting a Python per candidate interpreter, which is slow
        enough to leave the window frozen if it is asked here.
        """
        self._probe += 1
        threading.Thread(
            target=self._engine_answers,
            args=(self._probe, self.engine(), self.python_box.get().strip() or None),
            daemon=True,
        ).start()

    def _engine_answers(self, token: int, engine: str, python: str | None) -> None:
        states = {name: tts.available(name, python) for name in tts.PACKAGES}
        found = engine not in tts.PACKAGES or states[engine]
        # The version comes out of the same probe that answered whether each engine is
        # there, so naming it costs nothing on top.
        versions = {name: tts.package_version(name, python) for name in tts.PACKAGES if states[name]}
        self.events.put(("engine", (token, states, found, found or tts.has_python(python), versions)))

    def _install_engine(self, engine: str) -> None:
        """pip runs in the background: a neural engine is a gigabyte or more."""
        engine, language, notice = self.app._install_job(engine)
        self.install_buttons[engine].configure(text=self.app.t("speech_installing"), state="disabled")
        threading.Thread(target=self._install_answers, args=(engine, language, notice), daemon=True).start()

    def _install_answers(self, engine: str, language: str, notice: str) -> None:
        self.app._install_answers(engine, language, notice)
        self.events.put(("installed", engine))

    def _engine_label(self, name: str, versions: dict[str, str | None]) -> str:
        """The engine's name, with the version it was installed at when one is known.

        The version the machine answers with wins; the one the app wrote at install
        time is what is left when the package cannot be asked about.
        """
        version = versions.get(name) or self.app.options["tts_versions"].get(name)
        return f"{tts.LABELS[name]} {version}" if version else tts.LABELS[name]

    def _engine_text(self, found: bool, has_python: bool, versions: dict[str, str | None]) -> str:
        engine = self.engine()
        if engine not in tts.PACKAGES:
            return self.app.t("speech_builtin")
        if found:
            return self.app.t("speech_found").format(engine=self._engine_label(engine, versions))
        if not has_python:
            return self.app.t("speech_no_python")
        return self.app.t("speech_missing").format(engine=tts.LABELS[engine])

    def _get_python(self) -> None:
        open_url(PYTHON_URL)

    def _python_changed(self) -> None:
        """One typed Python is the base of every environment the app builds, so both
        pages that report one have to be asked again."""
        self._show_engines()
        self._show_cover_state()

    def _show_cover_state(self) -> None:
        """Ask whether the cover models are installed, off the window's thread: the
        answer starts a Python of its own."""
        self._cover_probe += 1
        threading.Thread(
            target=self._cover_answers, args=(self._cover_probe, self.python_box.get().strip() or None), daemon=True
        ).start()

    def _cover_answers(self, token: int, python: str | None) -> None:
        try:
            status = ombres.status(python)
        except Exception as exc:
            log.error("%s", exc)
            status = (False, None, False)
        self.events.put(("cover", (token, *status)))

    def _install_cover(self) -> None:
        """pip and the two model downloads run in the background: 180 MB is not
        something the window sits still for. Every word the run has to say is read
        here, because a thread that asks Tk for one dies."""
        notice = self.app.t("cover_installing")
        self.cover_button.configure(text=notice, state="disabled")
        threading.Thread(target=self._cover_install, args=(notice, self.python_box.get().strip() or None), daemon=True).start()

    def _cover_install(self, notice: str, python: str | None) -> None:
        failure = None
        try:
            if not ombres.available():
                log.info(notice)
                ombres.install(python)
        except Exception as exc:
            log.error("%s", exc)
            failure = str(exc)
        self.events.put(("cover_installed", failure))

    def _cover_text(self, found: bool, has_python: bool, version: str | None) -> str:
        if found:
            return self.app.t("cover_tools").format(version=f" {version}" if version else "")
        if not has_python:
            return self.app.t("cover_no_python")
        return self.app.t("cover_missing")

    def _show_story_names(self) -> None:
        known, written = story_names.count()
        self.names_state.configure(
            text=self.app.t("story_names_none") if not known else self.app.t("story_names_count").format(
                names=known, written=written[:10]
            )
        )

    def _update_story_names(self) -> None:
        """Both stores, on a thread of their own: the official list is a token and a
        catalogue, and neither is something the window sits still for."""
        self.names_button.configure(text=self.app.t("story_names_updating"), state="disabled")
        threading.Thread(target=self._story_names_answers, daemon=True).start()

    def _story_names_answers(self) -> None:
        self.events.put(("story_names", story_names.refresh()))

    def finished(self, kind: str, result: object) -> None:
        if kind == "story_names":
            self.names_button.configure(text=self.app.t("story_names_update"), state="!disabled")
            self._show_story_names()
            self.app._append(self.app.t("story_names_found").format(**result))
            for page in self.app.stories_windows.values():
                page.refresh()
            return
        if kind == "cover":
            token, found, version, has_python = result
            if token != self._cover_probe:
                return  # an answer about a Python the user has already typed over
            self.cover_state.configure(text=self._cover_text(found, has_python, version))
            if found:
                self.cover_button.configure(text=self.app.t("cover_installed"), state="disabled")
            else:
                self.cover_button.configure(text=self.app.t("cover_install"), state="!disabled")
            if has_python:
                self.cover_python_button.grid_remove()
            else:
                self.cover_python_button.grid()
            return
        if kind == "cover_installed":
            if result:
                self.app._append(f"ERROR: {result}")
            self._show_cover_state()
            return
        if kind == "installed":
            self._show_engines()
            return
        if kind != "engine":
            return
        token, states, found, has_python, versions = result
        self._answered = token
        if token != self._probe:
            return  # an answer about a Python the user has already typed over
        self.engine_state.configure(text=self._engine_text(found, has_python, versions))
        for name, button in self.install_buttons.items():
            if states[name]:
                button.configure(text=self.app.t("speech_installed").format(engine=self._engine_label(name, versions)))
                button.state(["disabled"])
            else:
                button.configure(text=self.app.t("speech_install").format(engine=tts.LABELS[name]))
                button.state(["!disabled"])
        if has_python:
            self.python_button.grid_remove()
        else:
            self.python_button.grid()

    def _close(self) -> None:
        language = self._chosen(self.language_box, self.language_keys)
        self._save(
            {
                "language": language,
                # A choice is a box that moved away from both what the window was showing
                # and the machine's own language. Up to 1.8.4 this was only the second
                # half, which pinned whatever a run that had not read the machine had left
                # in the box, on every launch after it.
                "language_chosen": bool(self.app.options.get("language_chosen"))
                or (language != self.app.options["language"] and language != settings.system_language()),
                "python": self.python_box.get().strip() or None,
                "flam_mount": self.flam_box.get().strip() or None,
                "lunii_mount": self.lunii_box.get().strip() or None,
                "merlin_mount": self.merlin_box.get().strip() or None,
            }
        )
        # The two folder boxes applied themselves as they were typed; this catches a
        # folder typed into one and closed over without ever leaving it.
        for option in self.folders:
            self._folder_answer(option)
        self.app.language_var.set(self.app.options["language"])
        self.app._show_paths()
        self.app._relabel()
        self.top.destroy()


class CoverAdvanced(Settings):
    """The knobs of the cover redrawing, and the choice about the story's other pictures.

    Each slider is one value of the pipeline the app was tested on, and moves only over
    the range that still gives a card; the number beside it is what the pipeline is
    given. Apply Changes redraws the cover the window is previewing, so a knob is
    answered by the picture it changes rather than by a guess.

    The tick over the story's own pictures is offered only for a pack that carries them.
    A story built from a book draws every card over the cover this page already redrew,
    and redrawing that a second time would only coarsen it.
    """

    def __init__(self, app: App) -> None:
        super().__init__(app, "cover_advanced_title")
        self.values = ombres.params(app.options["cover_params"])
        self.paint_var = tk.BooleanVar(value=bool(self.values[ombres.PAINT]))
        self.scenes_var = tk.BooleanVar(value=bool(app.options["cover_scenes"]))

        ttk.Label(self.grid, text=app.t("cover_advanced_hint"), style="Brand.TLabel", wraplength=430).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        self.scales: dict[str, ttk.Scale] = {}
        self.numbers: dict[str, ttk.Label] = {}
        for row, (name, param) in enumerate(ombres.PARAMS.items(), start=1):
            ttk.Label(self.grid, text=app.t(f"cover_{name}")).grid(row=row, column=0, sticky="w", pady=2)
            # ttk.Scale has no step of its own, so the value is read back on the step:
            # the number beside the slider is the one the pipeline is given.
            scale = ttk.Scale(self.grid, from_=param.low, to=param.high, length=170)
            scale.set(self.values[name])
            scale.configure(command=lambda _value, key=name: self._show_number(key))
            scale.grid(row=row, column=1, sticky="ew", padx=(8, 8), pady=2)
            number = ttk.Label(self.grid, width=6, anchor="e")
            number.grid(row=row, column=2, sticky="e", pady=2)
            self.scales[name] = scale
            self.numbers[name] = number
            self._show_number(name)

        row = len(ombres.PARAMS) + 1
        self._check(self.grid, "cover_paint", row, self.paint_var)
        if app._own_scenes:
            self._check(self.grid, "cover_scenes", row + 1, self.scenes_var)

        line = ttk.Frame(self.grid)
        line.grid(row=row + 2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(line, text=app.t("cover_apply"), command=self._apply).pack(side="left")
        ttk.Button(line, text=app.t("cover_reset"), command=self._reset).pack(side="left", padx=(6, 0))
        ttk.Button(line, text=app.t("opt_close"), command=self._close).pack(side="right")

    def _snapped(self, name: str) -> float:
        """The slider's position, brought back onto the step that value moves by."""
        step = ombres.PARAMS[name].step
        return round(round(self.scales[name].get() / step) * step, 6)

    def _show_number(self, name: str) -> None:
        value = self._snapped(name)
        self.numbers[name].configure(
            text=str(int(round(value))) if ombres.PARAMS[name].whole else f"{value:g}"
        )

    def chosen(self) -> dict:
        """The page's answer, in the shape the pipeline takes it."""
        values = {name: self._snapped(name) for name in self.scales}
        values[ombres.PAINT] = self.paint_var.get()
        return ombres.params(values)

    def _keep(self) -> None:
        self._save({"cover_params": self.chosen(), "cover_scenes": self.scenes_var.get()})
        self.app._one_cover_ask()

    def _apply(self) -> None:
        """Redraw the cover the window is previewing, with the values as they stand."""
        self._keep()
        self.app._ai_cover(self.chosen())

    def _reset(self) -> None:
        """Put every value back on the one the pipeline was tested with, and redraw."""
        defaults = ombres.params()
        for name, scale in self.scales.items():
            scale.set(defaults[name])
            self._show_number(name)
        self.paint_var.set(defaults[ombres.PAINT])
        self.scenes_var.set(False)
        self._apply()

    def _close(self) -> None:
        self._keep()
        self.top.destroy()


class Speech(Settings):
    """Everything about the audio that is not said on the window's own Audio card.

    One frame titled Advanced folded inside that card, holding two columns, because a
    card and a chapter are read differently: one says a few words, the other is a page
    of prose, and each gets its own voice, reference clip, device, speed and
    expressiveness. Every reading box starts at "Same as the cards", so a book is read
    with the cards' settings until one is changed. Each column starts at the engine it
    speaks with, so the reading column follows the cards' engine until its own is chosen.

    The voices are downloaded from here for the engine the cards speak with - a Piper
    voice, a Coqui model, Chatterbox's model; an engine is installed where it is chosen,
    and the Python it runs on is written in the options.
    A box the chosen engine has nothing to do with is greyed out rather than taken
    away, so the two columns keep their shape when the engine changes.
    """

    # The rows each engine can answer for. `auto` gets the voice downloads because
    # it reaches for Piper as soon as a voice for the language is on the machine.
    # The Python an engine runs on is not one of them: it lives in the options.
    LIVE = {
        "auto": ("speed", "download"),
        tts.PIPER: ("voice", "speed", "download"),
        tts.ESPEAK: ("voice", "speed"),
        tts.SAY: ("voice", "speed"),
        tts.SAPI: ("voice", "speed"),
        tts.COQUI: ("voice", "clip", "device", "download"),
        tts.CHATTERBOX: ("voice", "clip", "device", "expression", "download"),
        tts.COMMAND: (),
        "off": (),
    }

    def __init__(self, app: App, parent: tk.Widget) -> None:
        super().__init__(app, "speech_title", parent)

        self.device_keys = list(tts.DEVICES)
        self.speed_keys = list(tts.SPEEDS)
        self._try_folder: Path | None = None
        self._playing: subprocess.Popen | None = None
        self._probe = 0
        self._answered = 0
        self._spoken = ""

        # One frame titled Advanced, with its own fold button. The two readings of the
        # same book still answer the same questions side by side, so they are read
        # across rather than scrolled down; what changed is that they are two columns of
        # one frame rather than two cards, which had to be folded one after the other.
        self.grid.columnconfigure(0, weight=1)
        self.advanced = app._card(self.grid, "speech_advanced", sticky="ew")
        self.advanced.grid_configure(columnspan=2)
        columns = ttk.Frame(self.advanced.body)
        # The two columns are the whole body, so they follow the card's width rather than
        # their own fields' - a window made wider by the top line leaves them no gap.
        self.advanced.body.columnconfigure(0, weight=1)
        columns.grid(sticky="ew")
        columns.columnconfigure(0, weight=1, uniform="audio")
        columns.columnconfigure(1, weight=1, uniform="audio")
        self.cards_head = ttk.Label(columns, text=app.t("speech_tab_cards"))
        self.cards_head.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.reading_head = ttk.Label(columns, text=app.t("speech_tab_reading"))
        self.reading_head.grid(row=0, column=1, sticky="w", padx=(6, 0))
        cards = self.cards_column = ttk.Frame(columns)
        cards.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(4, 0))
        reading = self.reading_column = ttk.Frame(columns)
        reading.grid(row=1, column=1, sticky="nsew", padx=(6, 0), pady=(4, 0))
        cards.columnconfigure(1, weight=1)
        reading.columnconfigure(1, weight=1)

        # The engine the cards speak with, and the voice it reads with, head the column
        # that uses them: the rest of the column configures this engine, and a voice
        # belongs to an engine, so both are asked before anything they decide.
        self.engine_keys = engine_keys()
        self.engine_box = self._combo(cards, self.engine_keys, app.options["tts"])
        self.voice_keys: list[str | None] = [None]
        self.voice_box = self._combo(cards, self.voice_keys, app.options["voice"])
        self.speed_box = self._combo(cards, self.speed_keys, app.options["speed"], SPEED_KEYS)
        self.expression_keys = list(tts.EXPRESSIONS)
        self.expression_box = self._combo(cards, self.expression_keys, app.options["expression"], EXPRESSION_KEYS)
        self.device_box = self._combo(cards, self.device_keys, app.options["device"])
        clip_row = ttk.Frame(cards)
        self.clip_box = ttk.Entry(clip_row, width=22)
        self.clip_box.insert(0, app.options["clip"] or "")
        self.clip_box.pack(side="left")
        ttk.Button(clip_row, text=app.t("browse_output"), command=self._pick_clip).pack(side="left", padx=(6, 0))
        try_row = ttk.Frame(cards)
        self._sample = self._sample_text()
        self.try_box = ttk.Entry(try_row, width=22)
        self.try_box.insert(0, self._sample)
        self.try_box.pack(side="left")
        self.try_button = ttk.Button(try_row, text=app.t("speech_try"), command=self._try_voice)
        self.try_button.pack(side="left", padx=(6, 0))

        # The language the book is read in is asked once, at the top of the window, so
        # both columns start from it, and each one starts at the engine it speaks with.
        self._row(cards, "speech_label", 1, self.engine_box)
        self._row(cards, "opt_voice", 2, self.voice_box)
        self._row(cards, "opt_speed", 3, self.speed_box)
        self._row(cards, "opt_expression", 4, self.expression_box)
        self._row(cards, "opt_device", 5, self.device_box)
        self._row(cards, "opt_clip", 6, clip_row)
        self._row(cards, "speech_try_label", 7, try_row)
        # Fetched for the engine the cards speak with, so it sits in the cards' column:
        # a voice belongs to an engine, and this one is the engine named above.
        download_row = ttk.Frame(cards)
        self.download_box = ttk.Combobox(download_row, values=[], state="readonly", width=26)
        self.download_box.pack(side="left")
        self.download_button = ttk.Button(
            download_row, text=app.t("speech_download"), command=self._download_voice
        )
        self.download_button.pack(side="left", padx=(6, 0))
        self._row(cards, "speech_download_label", 8, download_row)

        ttk.Label(reading, text=app.t("speech_read_hint"), style="Brand.TLabel", wraplength=420).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        self.read_engine_keys: list[str | None] = [None, *engine_keys()]
        self.read_engine_box = self._combo(reading, self.read_engine_keys, app.options["read_tts"], READ_ENGINE_KEYS)
        self.read_voice_keys: list[str | None] = [None]
        self.read_voice_box = self._combo(reading, self.read_voice_keys, app.options["read_voice"], READ_VOICE_KEYS)
        self.read_speed_keys: list[str | None] = [None, *self.speed_keys]
        self.read_speed_box = self._combo(reading, self.read_speed_keys, app.options["read_speed"], READ_SPEED_KEYS)
        self.read_expression_keys: list[str | None] = [None, *self.expression_keys]
        self.read_expression_box = self._combo(
            reading, self.read_expression_keys, app.options["read_expression"], READ_EXPRESSION_KEYS
        )
        self.read_device_keys: list[str | None] = [None, *self.device_keys]
        self.read_device_box = self._combo(reading, self.read_device_keys, app.options["read_device"], READ_DEVICE_KEYS)
        read_clip_row = ttk.Frame(reading)
        self.read_clip_box = ttk.Entry(read_clip_row, width=22)
        self.read_clip_box.insert(0, app.options["read_clip"] or "")
        self.read_clip_box.pack(side="left")
        ttk.Button(read_clip_row, text=app.t("browse_output"), command=lambda: self._pick_folder(self.read_clip_box)).pack(
            side="left", padx=(6, 0)
        )
        read_try_row = ttk.Frame(reading)
        self.read_try_box = ttk.Entry(read_try_row, width=22)
        self.read_try_box.insert(0, self._sample)
        self.read_try_box.pack(side="left")
        self.read_try_button = ttk.Button(read_try_row, text=app.t("speech_try"), command=self._try_reading)
        self.read_try_button.pack(side="left", padx=(6, 0))

        # The engine the book is read with is asked at the top of its column: a page of
        # prose can be spoken by another engine than the one that says the card's few words.
        self._row(reading, "speech_label", 1, self.read_engine_box)
        self._row(reading, "opt_voice", 2, self.read_voice_box)
        self._row(reading, "opt_speed", 3, self.read_speed_box)
        self._row(reading, "opt_expression", 4, self.read_expression_box)
        self._row(reading, "opt_device", 5, self.read_device_box)
        self._row(reading, "opt_clip", 6, read_clip_row)
        self._row(reading, "speech_try_label", 7, read_try_row)

        for box in (
            self.voice_box, self.speed_box, self.expression_box, self.device_box, self.clip_box,
            self.read_engine_box, self.read_voice_box, self.read_speed_box, self.read_expression_box,
            self.read_device_box, self.read_clip_box,
        ):
            self._watch(box)
        self.engine_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_engine())
        self.read_engine_box.bind("<<ComboboxSelected>>", lambda _event: self._choose_read_engine())
        self._show_engine()

    def _watch(self, box: tk.Widget) -> None:
        """A box in these cards is the answer, not a draft: the story is written with
        the options, and the window has no Close button left to commit them with."""
        for event in ("<<ComboboxSelected>>", "<FocusOut>", "<Return>"):
            box.bind(event, lambda _event: self._commit())

    def engine(self) -> str:
        """The engine the cards speak with, chosen at the head of this column."""
        return self.app.options["tts"]

    def _choose_engine(self) -> None:
        """The engine the cards speak with, and everything that follows from it.

        The install is offered from here because this is where the engine is chosen, and
        the voice lists are refilled here because a voice belongs to an engine.
        """
        self.app.options["tts"] = self._chosen(self.engine_box, self.engine_keys)
        settings.save(self.app.options)
        self._show_engine()
        if self.app.options["tts"] in tts.PACKAGES:
            threading.Thread(target=self.app._engine_probe, args=(self.app.options["tts"],), daemon=True).start()

    def read_engine(self) -> str:
        """The engine the book's own text is read with: the cards' until another is chosen."""
        return self.app.options["read_tts"] or self.engine()

    def language(self) -> Language:
        return self.app.story_language()

    def _sample_text(self) -> str:
        """What the try box holds before the user types anything: the card's own words."""
        return self.language().chapter.format(n=1)

    def _show_language(self) -> None:
        """Refill both voice cards for the language the book is read in now.

        A voice belongs to a language, so a book read as Japanese has to be offered the
        Japanese ones. An engine that answers its voice list slowly is asked again on a
        thread; the two that keep their voices on disk are read here, as they are when
        the engine itself changes.
        """
        code = self.language().code
        if code == self._spoken:
            return
        self._spoken = code
        self._fill_downloads()
        self._show_sample()
        self._fill_voices(self._known_voices(self.engine()), self._known_voices(self.read_engine()))
        self._ask_engine()

    def _show_sample(self) -> None:
        """Write the card's words over the try boxes, in the language the book is read in.

        Only the words this page wrote itself are replaced: a sample the user typed is
        theirs to keep.
        """
        sample = self._sample_text()
        for box in (self.try_box, self.read_try_box):
            if box.get() in ("", self._sample):
                box.delete(0, "end")
                box.insert(0, sample)
        self._sample = sample

    def _show_engine(self) -> None:
        """Grey out the rows the two engines cannot answer for, then ask them what they have.

        The asking is the slow half of the page: a voice list can mean PowerShell,
        and whether an engine is installed means starting a Python per candidate
        interpreter. Asked on the window's own thread, the page sits frozen until
        every one of them has answered.
        """
        self._spoken = self.language().code
        self._fill_downloads()
        self._show_live()
        self._fill_voices(self._known_voices(self.engine()), self._known_voices(self.read_engine()))
        self._ask_engine()

    def _known_voices(self, engine: str) -> list[str] | None:
        """The voices this engine reads with, when they can be had without asking it.

        Piper keeps its models in a folder and Coqui has a table the app already holds. The
        rest answer slowly - PowerShell, a Python per candidate interpreter - so None says
        that box keeps the list it was last given until the thread answers.
        """
        if engine in (tts.PIPER, tts.COQUI):
            return tts.voices(engine, self.language(), any_language=True)
        if engine in (None, "auto", "off"):
            return []
        return None

    def _choose_read_engine(self) -> None:
        """The engine the book is read with is chosen on this page, so its voice list is
        refilled from here: a Piper model name is not a Coqui model."""
        self._commit()
        self._show_live()
        self._fill_voices(None, self._known_voices(self.read_engine()))
        self._ask_engine()

    def _ask_engine(self) -> None:
        self._probe += 1
        threading.Thread(
            target=self._engine_answers,
            args=(self._probe, self.engine(), self.read_engine(), self.language()),
            daemon=True,
        ).start()

    def _engine_answers(self, token: int, engine: str, read_engine: str, language: Language) -> None:
        # None means the window already answered that half on its own thread.
        def listed(name: str) -> list[str] | None:
            slow = name not in (None, "auto", "off", tts.PIPER, tts.COQUI)
            return tts.voices(name, language, any_language=True) if slow else None

        names = listed(engine)
        self.events.put(("engine", (token, names, names if read_engine == engine else listed(read_engine))))

    def _show_live(self) -> None:
        live = self.LIVE.get(self.engine(), ())
        read_live = self.LIVE.get(self.read_engine(), ())
        combos = (
            ("voice", self.voice_box, live), ("speed", self.speed_box, live),
            ("device", self.device_box, live), ("expression", self.expression_box, live),
            ("voice", self.read_voice_box, read_live), ("speed", self.read_speed_box, read_live),
            ("device", self.read_device_box, read_live), ("expression", self.read_expression_box, read_live),
        )
        for key, box, rows in combos:
            box.configure(state="readonly" if key in rows else "disabled")
        self.clip_box.configure(state="normal" if "clip" in live else "disabled")
        self.read_clip_box.configure(state="normal" if "clip" in read_live else "disabled")
        self.download_box.configure(state="readonly" if "download" in live else "disabled")
        self.download_button.state(["!disabled"] if "download" in live and self.download_keys else ["disabled"])
        self.app._show_voice_warning()

    def _own_voices(self, engine: str, names: list[str]) -> list[str]:
        """The voices of the language the book is read in.

        Only Piper keeps every language's voices in one folder, so only its answer has to
        be cut down; each other engine answers with the language it was asked about.
        """
        return tts.piper_voices(self.language()) if engine == tts.PIPER else names

    def _fill_voices(self, names: list[str] | None, read_names: list[str] | None) -> None:
        """Both voice boxes, each filled with the voices of the engine it reads with.

        None means that engine has not answered yet, and its box keeps the list it was
        given. A box is left holding a voice of the language this book is read in: a voice
        saved for another book's language is dropped, or the last book opened would decide
        the language this one is spoken in.
        """
        if names is not None:
            own = self._own_voices(self.engine(), names)
            self.voice_keys = [None, *names]
            self.voice_box.configure(values=[self._label_text(k) for k in self.voice_keys])
            saved = self.app.options["voice"]
            self.voice_box.set(self._label_text(saved if saved in own else (own[0] if own else None)))
            self.app._show_voice_warning()
        if read_names is not None:
            own = self._own_voices(self.read_engine(), read_names)
            self.read_voice_keys = [None, *read_names]
            self.read_voice_box.configure(values=[self._label_text(k, READ_VOICE_KEYS) for k in self.read_voice_keys])
            read = self.app.options["read_voice"]
            self.read_voice_box.set(self._label_text(read if read in own else None, READ_VOICE_KEYS))

    def _fill_downloads(self) -> None:
        """What this engine can fetch for this language and is not set up yet."""
        engine = self.engine()
        self.download_keys = tts.downloadable(engine, self.language().code)
        self.download_box.configure(values=self.download_keys)
        self.download_box.set(self.download_keys[0] if self.download_keys else "")

    def _pick_clip(self) -> None:
        path = self.app._browse("opt_clip", self.clip_box.get(), "file")
        if path:
            self.clip_box.delete(0, "end")
            self.clip_box.insert(0, path)

    def _settings(self, reading: bool = False) -> dict:
        """The engine settings as they stand in the boxes. Only this thread reads a widget.

        `reading` takes the reading page's boxes instead, keeping the cards' answer for
        each one left at "Same as the cards".
        """
        settings = {
            "engine": self.engine(),
            "voice": self._chosen(self.voice_box, self.voice_keys),
            "speed": self._chosen(self.speed_box, self.speed_keys, SPEED_KEYS),
            "expression": self._chosen(self.expression_box, self.expression_keys, EXPRESSION_KEYS),
            "python": self.app.options.get("python") or None,
            "clip": self.clip_box.get().strip() or None,
            "device": self._chosen(self.device_box, self.device_keys),
        }
        if reading:
            # A voice belongs to an engine, so the cards' voice is only taken over when
            # the book is read with the cards' engine as well: a Piper model name is not
            # a Coqui model.
            engine = self.read_engine()
            same = engine == settings["engine"]
            settings.update(
                engine=engine,
                voice=self._chosen(self.read_voice_box, self.read_voice_keys, READ_VOICE_KEYS)
                or (settings["voice"] if same else None),
                speed=self._chosen(self.read_speed_box, self.read_speed_keys, READ_SPEED_KEYS) or settings["speed"],
                expression=self._chosen(self.read_expression_box, self.read_expression_keys, READ_EXPRESSION_KEYS)
                or settings["expression"],
                device=self._chosen(self.read_device_box, self.read_device_keys, READ_DEVICE_KEYS) or settings["device"],
                clip=self.read_clip_box.get().strip() or settings["clip"],
            )
        return settings

    def _download_voice(self) -> None:
        name = self._chosen(self.download_box, self.download_keys)
        if not name:
            return
        self.download_button.state(["disabled"])
        self.download_button.configure(text=self.app.t("speech_installing"))
        threading.Thread(target=self._job, args=("voice", name, self._settings()), daemon=True).start()

    def _try_voice(self) -> None:
        """Speak the sample with the settings as they stand, then play it back."""
        self._try_with("try", self.try_button, self.try_box, self._settings())

    def _try_reading(self) -> None:
        """Speak the sample the way the book would be read, then play it back."""
        self._try_with("read", self.read_try_button, self.read_try_box, self._settings(reading=True))

    def _try_with(self, kind: str, button: ttk.Button, box: ttk.Entry, options: dict) -> None:
        button.state(["disabled"])
        threading.Thread(
            target=self._job, args=(kind, box.get().strip() or self._sample_text(), options), daemon=True
        ).start()

    def _job(self, kind: str, argument: str, options: dict) -> None:
        code = self.language().code
        try:
            if kind == "voice":
                self.events.put(("voice", tts.download_voice(argument, options["python"], options["engine"])))
                return
            if self._try_folder is None:
                self._try_folder = Path(tempfile.mkdtemp(prefix="daisy2telmi-try-"))
            clip = options["clip"]
            if clip and not Path(clip).is_file():
                raise tts.TtsError(f"no such reference clip: {clip}")
            tts.synthesize(
                argument, code, self._try_folder / "try.mp3",
                options["engine"], options["voice"], self.app.options["command"], options["python"],
                clip, options["device"], options["speed"], options["expression"],
            )
            self.events.put((kind, self._try_folder / "try.mp3"))
        except tts.TtsError as exc:
            log.error("%s", exc)
            self.events.put((kind, None))

    def finished(self, kind: str, result: object) -> None:
        if kind == "engine":
            token, names, read = result
            self._answered = token
            if token != self._probe:
                return  # an answer about an engine the user has already moved on from
            self._fill_voices(names, read)
        elif kind == "voice":
            self.download_button.state(["!disabled"])
            self.download_button.configure(text=self.app.t("speech_download"))
            self._show_engine()
        elif kind in ("try", "read"):
            button = self.try_button if kind == "try" else self.read_try_button
            button.state(["!disabled"])
            button.configure(text=self.app.t("speech_try"))
            if result is not None:
                chapters.stop_preview(self._playing)
                self._playing = chapters.open_preview(Path(result))

    def _commit(self) -> None:
        self._save(
            {
                "voice": self._chosen(self.voice_box, self.voice_keys),
                "speed": self._chosen(self.speed_box, self.speed_keys, SPEED_KEYS),
                "expression": self._chosen(self.expression_box, self.expression_keys, EXPRESSION_KEYS),
                "clip": self.clip_box.get().strip() or None,
                "device": self._chosen(self.device_box, self.device_keys),
                "read_tts": self._chosen(self.read_engine_box, self.read_engine_keys, READ_ENGINE_KEYS),
                "read_voice": self._chosen(self.read_voice_box, self.read_voice_keys, READ_VOICE_KEYS),
                "read_clip": self.read_clip_box.get().strip() or None,
                "read_device": self._chosen(self.read_device_box, self.read_device_keys, READ_DEVICE_KEYS),
                "read_speed": self._chosen(self.read_speed_box, self.read_speed_keys, READ_SPEED_KEYS),
                "read_expression": self._chosen(
                    self.read_expression_box, self.read_expression_keys, READ_EXPRESSION_KEYS
                ),
            }
        )

    def _close(self) -> None:
        self._commit()
        chapters.stop_preview(self._playing)
        if self._try_folder is not None:
            shutil.rmtree(self._try_folder, ignore_errors=True)
        self.grid.destroy()


class Emulator:
    """The story a run just wrote, played on a machine drawn like the icon's.

    The story folder is already the machine's: `nodes.json` says where each button
    leads, `images/` and `audios/` hold what a stage shows and plays. A Lunii run
    writes a second copy of the story as a STUdio archive, and that one holds the
    greys its screen shows, so the window opens the archive when it finds one.
    Reading either back answers "what will the teller do" without a teller, at the
    sizes that machine's screen has.

    The face is drawn rather than widgeted, because Tk's buttons are rectangles and
    the teller's keys are round: the screen on its bezel, the speaker's grill beside
    it, and along the bottom the two chapter keys, Back, Play/pause and OK. A chapter
    keeps the card it was read from on the screen for a few seconds, then the screen
    goes dark until a key is pressed.
    """

    # The screen is drawn at the width every player's card can be blown up to by
    # whole pixels, which keeps the sixteen greys of a Lunii card grey. Each story's
    # own height follows its own player: a Flam's screen is shorter than a Telmi's.
    SCREEN_WIDTH = 640

    PAD = 14
    GAP = 22
    RING = 54
    DIAL = 32
    SPACING = 96
    CAPTION = 24

    # How long a chapter keeps its card on the screen before the screen goes dark.
    CARD_HOLD = 4000

    KEYS = ("up", "down", "ok", "pause", "home")
    # The words on the face are the player's, not the graph's: the key the graph calls
    # `home` is the way back, and the one that holds a clip is Play/pause.
    CAPTIONS = {"ok": "emu_ok", "pause": "emu_play", "home": "emu_back"}

    def __init__(self, app: App, folder: Path) -> None:
        self.app = app
        try:
            self.story = emulator.read_story(folder)
        except emulator.EmulatorError as exc:
            app._append(f"ERROR: {self.t('emu_failed').format(error=exc)}")
            return

        # The story's own screen, blown up to the width above by whole pixels: a Telmi
        # fills it as it is, a Lunii or a Flam is doubled onto it.
        scene, _ = images.screen(self.story.machine)
        step = max(1, round(self.SCREEN_WIDTH / scene[0]))
        self.SCREEN_WIDTH, self.SCREEN_HEIGHT = scene[0] * step, scene[1] * step
        self.FACE_WIDTH = self.PAD * 2 + self.SCREEN_WIDTH + self.GAP + self.RING * 2
        self.FACE_HEIGHT = self.PAD * 2 + self.SCREEN_HEIGHT + self.GAP + self.DIAL * 2 + self.CAPTION

        self.top = tk.Toplevel(app.root)
        self.top.title(f"{app.t('test_story')}: {self.story.title}")
        self.top.configure(background=PAPER)
        self.top.resizable(False, False)

        self.photo: tk.PhotoImage | None = None
        self.player: subprocess.Popen | None = None
        self.sound: Path | None = None
        self.current: str | None = None
        self.paused = False
        # How much of the clip has already been heard, which is where a resumed one
        # starts and what a side button steps through.
        self.heard = 0.0
        self.started = 0.0
        self._fade: str | None = None
        self.keys: dict[str, dict[str, int]] = {}

        body = ttk.Frame(self.top, padding=12)
        body.grid(sticky="nsew")
        self.name = ttk.Label(body, text=self.story.title, foreground=INK)
        self.name.grid(row=0, column=0, pady=(0, 6))

        self.face = tk.Canvas(
            body,
            width=self.FACE_WIDTH,
            height=self.FACE_HEIGHT,
            background=PAPER,
            highlightthickness=0,
        )
        self.face.grid(row=1, column=0)
        self.status = ttk.Label(
            body,
            text=f"{self.t('emu_hint')} {self.t('emu_dimmed')}",
            foreground=MUTED,
            wraplength=self.SCREEN_WIDTH,
        )
        self.status.grid(row=2, column=0, sticky="w", pady=(8, 0))

        self._build()

        self.top.bind("<Up>", lambda _event: self._press("up"))
        self.top.bind("<Down>", lambda _event: self._press("down"))
        self.top.bind("<Return>", lambda _event: self._press("ok"))
        self.top.bind("<space>", lambda _event: self._press("ok"))
        self.top.bind("<BackSpace>", lambda _event: self._press("home"))
        self.top.bind("<h>", lambda _event: self._press("home"))
        self.top.bind("<p>", lambda _event: self._press("pause"))
        self.top.protocol("WM_DELETE_WINDOW", self._close)

        self._show(self.story.start)
        self.top.after(200, self._poll)

    def t(self, key: str) -> str:
        return self.app.t(key)

    def _build(self) -> None:
        """The machine's face: the shell, the screen, the ring, and the keys."""
        left, top = 2, 2
        right, bottom = self.FACE_WIDTH - 2, self.FACE_HEIGHT - 2
        corner = 18
        self.face.create_polygon(
            (
                left + corner, top,
                right - corner, top,
                right, top + corner,
                right, bottom - corner,
                right - corner, bottom,
                left + corner, bottom,
                left, bottom - corner,
                left, top + corner,
            ),
            smooth=True,
            fill=MACHINE,
            outline=LINE,
        )
        self.face.create_rectangle(
            self.PAD,
            self.PAD,
            self.PAD + self.SCREEN_WIDTH,
            self.PAD + self.SCREEN_HEIGHT,
            fill=BEZEL,
            outline=LINE,
        )

        ring_x = self.PAD + self.SCREEN_WIDTH + self.GAP + self.RING
        ring_y = self.PAD + self.SCREEN_HEIGHT // 2
        self.face.create_oval(
            ring_x - self.RING,
            ring_y - self.RING,
            ring_x + self.RING,
            ring_y + self.RING,
            fill=DIAL,
            outline=DIAL_EDGE,
            width=6,
        )
        # The speaker's grill: holes on a grid, kept inside the circle they are drilled in.
        reach = self.RING - 12
        for dy in range(-reach, reach + 1, 12):
            for dx in range(-reach, reach + 1, 12):
                if dx * dx + dy * dy <= reach * reach:
                    self.face.create_oval(
                        ring_x + dx - 3, ring_y + dy - 3, ring_x + dx + 3, ring_y + dy + 3,
                        fill=SLOT, outline=SLOT,
                    )

        first = (self.FACE_WIDTH - (len(self.KEYS) - 1) * self.SPACING) / 2
        y = self.PAD + self.SCREEN_HEIGHT + self.GAP + self.DIAL
        for column, button in enumerate(self.KEYS):
            label = None if button in ("up", "down") else self.t(self.CAPTIONS[button])
            self._key(button, first + column * self.SPACING, y, label)
        # The two side keys are one pair with one word: they step from one chapter to
        # the next, which is what both machines do with them.
        self.pair_caption = self.face.create_text(
            first + self.SPACING / 2,
            y + self.DIAL + 12,
            text=self.t("emu_chapters"),
            fill=MUTED,
            font=("TkDefaultFont", 9),
        )

    def _key(self, button: str, x: float, y: float, label: str | None) -> None:
        group = f"key-{button}"
        dial = self.face.create_oval(
            x - self.DIAL,
            y - self.DIAL,
            x + self.DIAL,
            y + self.DIAL,
            fill=DIAL,
            outline=DIAL_EDGE,
            tags=(group,),
        )
        icons = []
        if button == "home":
            # Back, as the road's own u-turn: up on one side, over, and down the other.
            icons.append(
                self.face.create_line(x + 17, y - 2, x + 17, y + 14, width=5, fill=DIAL_INK, tags=(group,))
            )
            icons.append(
                self.face.create_arc(
                    x - 11, y - 14, x + 17, y + 10, start=0, extent=180, style="arc",
                    width=5, outline=DIAL_INK, tags=(group,),
                )
            )
            icons.append(
                self.face.create_polygon(
                    (x - 17, y - 2), (x - 5, y - 2), (x - 11, y + 11),
                    fill=DIAL_INK, outline=DIAL_INK, tags=(group,),
                )
            )
        elif button == "pause":
            # Play and pause on one key: the triangle, and the two bars beside it.
            icons.append(
                self.face.create_polygon(
                    (x - 16, y - 12), (x - 16, y + 12), (x - 3, y),
                    fill=DIAL_INK, outline=DIAL_INK, tags=(group,),
                )
            )
            for bar in (5, 13):
                icons.append(
                    self.face.create_rectangle(
                        x + bar, y - 12, x + bar + 6, y + 12, fill=DIAL_INK, outline=DIAL_INK, tags=(group,)
                    )
                )
        elif button == "ok":
            # The tick of a checkbox: one line, bent.
            icons.append(
                self.face.create_line(
                    x - 13, y + 1, x - 4, y + 12, x + 14, y - 11,
                    width=6, fill=DIAL_INK, capstyle="projecting", joinstyle="round", tags=(group,),
                )
            )
        else:
            points = {
                "up": [(x, y - 14), (x - 15, y + 10), (x + 15, y + 10)],
                "down": [(x, y + 14), (x - 15, y - 10), (x + 15, y - 10)],
            }[button]
            icons.append(self.face.create_polygon(*points, fill=DIAL_INK, outline=DIAL_INK, tags=(group,)))
        caption = 0
        if label:
            caption = self.face.create_text(
                x, y + self.DIAL + 12, text=label, fill=MUTED, font=("TkDefaultFont", 9), tags=(group,)
            )
        self.keys[button] = {"dial": dial, "icons": icons, "caption": caption, "state": "on"}
        self.face.tag_bind(group, "<Button-1>", lambda _event, which=button: self._press(which))

    def caption(self, button: str) -> str:
        item = self.pair_caption if button in ("up", "down") else self.keys[button]["caption"]
        return self.face.itemcget(item, "text")

    def lit(self, button: str) -> bool:
        return self.keys[button]["state"] != "off"

    def _show(self, stage_id: str) -> None:
        stage = self.story.stages.get(stage_id)
        if stage is None:
            return
        self.current = stage_id
        self._silence()
        self._screen(stage)
        if stage.audio is not None and stage.audio.is_file():
            self.sound = stage.audio
            self._play()
        self._light(stage)

    def _screen(self, stage: emulator.Stage) -> None:
        """The stage's own picture; a chapter keeps the card it was read from, then
        leaves the screen dark until the next key."""
        self._cancel()
        if stage.image is not None and stage.image.is_file():
            self._draw(stage.image)
        elif self.photo is not None:
            self._fade = self.top.after(self.CARD_HOLD, self._dark)
        else:
            self._draw(None)

    def _dark(self) -> None:
        self._fade = None
        self._draw(None)

    def _cancel(self) -> None:
        if self._fade is not None:
            self.top.after_cancel(self._fade)
            self._fade = None

    def _draw(self, image: Path | None) -> None:
        """The picture blown up by whole pixels and centred on the screen, which keeps
        the card's own pixels square the way the machine's screen shows them."""
        self.face.delete("picture")
        self.photo = None
        if image is None or not image.is_file():
            return
        photo = tk.PhotoImage(data=image.read_bytes())
        step = max(1, min(self.SCREEN_WIDTH // photo.width(), self.SCREEN_HEIGHT // photo.height()))
        self.photo = photo.zoom(step, step) if step > 1 else photo
        self.face.create_image(
            self.PAD + self.SCREEN_WIDTH // 2, self.PAD + self.SCREEN_HEIGHT // 2, image=self.photo, tags=("picture",)
        )

    def _light(self, stage: emulator.Stage | None) -> None:
        """A key is lit when the stage left it on; the machine ignores the rest."""
        if stage is None:
            return
        clip = self.sound is not None
        # The side pair are the chapter keys: each is lit where the book has a chapter
        # on that side of this one, and on a Lunii where its card left the wheel on.
        self._paint("up", stage.controls.wheel or bool(emulator.chapter_step(self.story, stage.id, -1)))
        self._paint("down", stage.controls.wheel or bool(emulator.chapter_step(self.story, stage.id, 1)))
        self._paint("ok", stage.controls.ok)
        self._paint("home", stage.controls.home)
        self._paint("pause", clip, playing=self.player is not None)

    def _paint(self, button: str, on: bool, playing: bool = False) -> None:
        key = self.keys[button]
        key["state"] = "playing" if on and playing else "on" if on else "off"
        fill, edge, ink = {
            "off": (OFF, OFF_EDGE, OFF_INK),
            "on": (DIAL, DIAL_EDGE, DIAL_INK),
            "playing": (ACCENT, ACCENT, "#ffffff"),
        }[key["state"]]
        self.face.itemconfigure(key["dial"], fill=fill, outline=edge)
        for icon in key["icons"]:
            # A line is coloured by `fill` and an arc by `outline`; a shape takes both.
            kind = self.face.type(icon)
            if kind == "arc":
                self.face.itemconfigure(icon, outline=ink)
            elif kind == "line":
                self.face.itemconfigure(icon, fill=ink)
            else:
                self.face.itemconfigure(icon, fill=ink, outline=ink)

    def _play(self) -> None:
        if self.sound is None:
            return
        try:
            self.player = chapters.open_preview(self.sound, self.heard)
        except chapters.ChapterError as exc:
            self.status.configure(text=str(exc))
            self.player = None
        self.started = time.monotonic()
        self.paused = False

    def _pause(self) -> None:
        if self.player is not None:
            self.heard += time.monotonic() - self.started
            self._stop()
            self.paused = True
        elif self.sound is not None:
            self._play()
        self._light(self.story.stages.get(self.current or ""))

    def _press(self, button: str) -> None:
        if self.current is None:
            return
        stage = self.story.stages.get(self.current)
        if stage is None or not self.lit(button):
            return
        self._cancel()
        if button == "pause":
            self._pause()
            return
        nxt = emulator.walk(self.story, self.current, button)
        if nxt and nxt != self.current:
            self._show(nxt)
        else:
            self._screen(stage)

    def _stop(self) -> None:
        chapters.stop_preview(self.player)
        self.player = None

    def _silence(self) -> None:
        self._stop()
        self.sound = None
        self.heard = 0.0
        self.paused = False

    def _poll(self) -> None:
        """The clip ends on its own, and an autoplayed one forces the next stage."""
        if not self.top.winfo_exists():
            return
        if self.player is not None and self.player.poll() is not None:
            self.player = None
            self.heard = 0.0
            stage = self.story.stages.get(self.current or "")
            self._light(stage)
            if stage is not None and stage.controls.autoplay:
                nxt = emulator.walk(self.story, self.current or "", "next")
                if nxt and nxt != self.current:
                    self._show(nxt)
        self.top.after(200, self._poll)

    def _close(self) -> None:
        self._cancel()
        chapters.stop_preview(self.player)
        self.player = None
        self.top.destroy()


def attach_log_handler(app: App, verbose: bool = False) -> logging.Handler:
    """Route the converter's log records into the app's queue.

    Verbose is the whole log, ffmpeg's own command lines included: on Windows the
    window is the only place the app can write, because its build carries no terminal.
    """
    level = logging.DEBUG if verbose else logging.INFO
    handler = _QueueHandler(app.events, level)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    log.addHandler(handler)
    # Without this the logger keeps the root's WARNING level and the window stays blank.
    log.setLevel(level)
    return handler


def make_root() -> tk.Misc:
    """tkinterdnd2 only adds the drop methods to its own root class.

    The package installs and still fails to load its tkdnd library at runtime, which is
    what a Windows machine does at random. A window that cannot take a drop is the same
    window as one on a machine that never installed the package, so the failure clears
    the two names the import would have left unset."""
    global DND_FILES, TkinterDnD
    if TkinterDnD:
        try:
            return TkinterDnD.Tk()
        except (RuntimeError, tk.TclError):
            DND_FILES = None
            TkinterDnD = None
    return tk.Tk()


def run_gui(verbose: bool = False) -> int:
    root = make_root()
    app = App(root)
    root.title(f"{app.t('app_title')} {__version__}")
    handler = attach_log_handler(app, verbose)
    app._install_engine()
    try:
        root.mainloop()
    finally:
        log.removeHandler(handler)
    return 0
