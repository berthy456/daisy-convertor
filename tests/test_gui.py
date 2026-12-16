"""The Tkinter front end. Skipped where no display or no Tk is available."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sys
import threading
import time
import types
import zipfile
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from PIL import Image
from tkinter import font as tkfont, ttk

from daisy2telmi import cli, covers, gui, i18n, images, jobs, lif, merlin, ombres, settings
from daisy2telmi.detector import DaisyPack, DaisyPackError, StoryPack
from daisy2telmi.extractor import AudioSegment, Book, Chapter


@pytest.fixture()
def app(tmp_path, monkeypatch):
    # A page that saves on close would otherwise leave its options in the config
    # folder the rest of the suite reads.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # A first start fetches the story names from the stores: a window test answers for
    # the machine instead, so no window test reaches the network.
    monkeypatch.setattr(gui.story_names, "ensure", lambda: None)
    # A runner whose Tk cannot build the window can answer nothing, so the window is
    # built here and every test reads what it holds.
    root = None
    try:
        root = gui.make_root()
        instance = gui.App(root)
    except tk.TclError as exc:  # headless CI
        if root is not None:
            with contextlib.suppress(tk.TclError):
                root.destroy()
        pytest.skip(f"Tk cannot draw the window: {exc}")
    instance.options["tts"] = "off"  # a window test must not stop on an engine install
    for device in gui.CARD_DEVICES.values():
        # Mounting asks the machine for its disks: a window test answers for it.
        monkeypatch.setattr(device, "auto_mount", lambda: [])
    try:
        yield instance
    finally:
        # A test that closes the window leaves nothing to destroy.
        with contextlib.suppress(tk.TclError):
            root.destroy()


def test_the_window_builds(app: gui.App) -> None:
    assert app.save_button.instate(["!disabled"])


def test_the_window_is_given_the_app_icon(app: gui.App) -> None:
    """The PNG and the .ico are committed as package data and unpacked next to the
    module in a frozen binary, so the window can always draw them."""
    assert gui.ICON.is_file()
    assert gui.ICON.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert gui.ICO.is_file()
    assert gui.ICO.read_bytes()[:4] == b"\x00\x00\x01\x00", "not an icon file"
    if sys.platform == "win32":
        assert not hasattr(app.root, "_icon"), "Windows takes the .ico, not a photo"
    else:
        assert app.root._icon is not None


def _bar_marks(window: tk.Misc, timeout: float = 10.0) -> dict[str, int]:
    """Every mark Windows could draw at the left of a window's own bar.

    A handle and a class index are both 64-bit on a 64-bit Windows, so each call is
    told the width of what it is handed: left to themselves they take a 32-bit int,
    which turns -34 into a number no class field answers to.

    The window only reaches the desktop, and its mark only reaches the bar, as Tk
    works through its own event loop, which on a runner nobody is looking at takes
    an unknown fraction of a second; the window is pumped and the bar re-read until
    a mark is there or the wait runs out.
    """
    import ctypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.SendMessageW.restype = ctypes.c_void_p
    user32.GetClassLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_ssize_t]
    user32.GetClassLongPtrW.restype = ctypes.c_size_t

    WM_GETICON, ICON_SMALL, ICON_BIG = 0x007F, 0, 1
    GCLP_HICONSM, GCLP_HICON = -34, -14
    held = {"no window on the desktop carries this title": 0}
    deadline = time.monotonic() + timeout
    while True:
        window.update()
        hwnd = user32.FindWindowW(None, window.wm_title())
        if hwnd:
            held = {
                "window small": user32.SendMessageW(hwnd, WM_GETICON, ICON_SMALL, 0) or 0,
                "window big": user32.SendMessageW(hwnd, WM_GETICON, ICON_BIG, 0) or 0,
                "class small": user32.GetClassLongPtrW(hwnd, GCLP_HICONSM) or 0,
                "class big": user32.GetClassLongPtrW(hwnd, GCLP_HICON) or 0,
            }
            if any(held.values()):
                return held
        if time.monotonic() > deadline:
            return held
        time.sleep(0.1)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows draws the bar the mark goes in")
def test_the_bar_mark_is_the_app_icon(app: gui.App) -> None:
    """Windows 10 left the corner at the left of the bar empty while the window was
    given a photo image; the bar draws its mark out of an icon file.

    `wm iconbitmap -default` hands the file to the window's class rather than to the
    window, and Windows reads the class fields only after asking the window itself,
    so a mark held in any of the four counts."""
    app.root.title("daisy-convertor bar probe")
    held = _bar_marks(app.root)
    assert any(held.values()), f"Windows holds no mark for the window's bar: {held}"


def test_the_work_and_the_picked_row_share_one_blue(app: gui.App) -> None:
    """The progress bar, the button that starts the work and what the window marks as
    picked share one colour, so the eye finds them by the same blue."""
    style = ttk.Style(app.root)
    assert style.lookup("TProgressbar", "background") == gui.NAVY
    assert app.save_button.cget("style") == "Work.TButton"
    assert style.lookup("Work.TButton", "background") == gui.NAVY
    assert style.map("Treeview", "background") == [("selected", gui.NAVY)], "a picked row"
    assert app.log_view.cget("selectbackground") == gui.NAVY


def test_each_mark_is_its_own_file(app: gui.App) -> None:
    """Tk cannot scale a photo image, so a size the window asks for has to be
    shipped as its own PNG; a missing one draws nothing at all."""
    for side in (gui.BAR_MARK, 16):
        photo = app._mark_photo(side)
        assert photo is not None, f"no {side}-pixel mark"
        assert (photo.width(), photo.height()) == (side, side)


def _bar_items(app: gui.App, kind: str) -> list[int]:
    return [item for item in app.bar.find_all() if app.bar.type(item) == kind]


def _bar_card(app: gui.App) -> int:
    """The bar's own card: the polygon the whole bar opens the release with."""
    return next(item for item in _bar_items(app, "polygon") if "link" in app.bar.gettags(item))


def _walk(widget: tk.Widget) -> list[tk.Widget]:
    """Every widget under `widget`, the window itself included."""
    seen, pending = [], [widget]
    while pending:
        item = pending.pop()
        seen.append(item)
        pending += item.winfo_children()
    return seen


def _bar_boxes(app: gui.App) -> dict[str, float]:
    """The left edge of each control the bar drew, by its name."""
    boxes = {}
    for item in _bar_items(app, "polygon"):
        for tag in app.bar.gettags(item):
            if tag.startswith("bar-"):
                boxes[tag[4:]] = app.bar.coords(item)[0]
    return boxes


def _frameless(app: gui.App, monkeypatch) -> None:
    """Ask for the one window that has no system bar, the way macOS gets it."""
    monkeypatch.setattr(gui, "system_bar_kept", lambda: False)
    app.set_frameless(True)


def _layout_settled(app: gui.App) -> None:
    """The window has the size it asked for. From here a size the user gives it stands, and
    the body is laid out again for it."""
    app._settled()
    app.root.update()


def _controls(app: gui.App) -> list[str]:
    """The controls the bar draws here, left to right. Nothing where the window has its
    own system bar."""
    return app.bar_controls()


def _answers_a_hide(root: tk.Misc) -> bool:
    """Whether anything on this machine puts a window away when asked.

    `iconic` is a request handed to the window manager: a screen with no window manager
    on it takes the call and changes nothing. A machine that refuses the call outright is
    no obstacle — the app withdraws the window itself there.
    """
    probe = tk.Toplevel(root)
    try:
        probe.state("iconic")
        root.update()
        return probe.state() == "iconic"
    except tk.TclError:
        return True
    finally:
        probe.destroy()


def test_the_window_draws_its_own_bar(app: gui.App) -> None:
    """A rounded card, the mark, the name with the version beside it, and the controls
    only where the window has no system bar of its own."""
    app.root.update()
    bar = app.bar
    kinds = [bar.type(item) for item in bar.find_all()]
    assert kinds.count("polygon") == 1 + len(_controls(app)), "the card and its control boxes"
    assert kinds.count("image") == 1, "the mark"
    card = _bar_card(app)
    assert bar.itemcget(card, "smooth") == "true", "the card is rounded, not squared"
    assert {bar.itemcget(item, "text") for item in _bar_items(app, "text")} == {
        app.t("app_title"),
        gui.__version__,
    }


def test_the_title_block_stands_at_the_top_left(app: gui.App) -> None:
    """The window's title is one block at the corner a title belongs to, and what the
    window asks for is at the other end of the same line - not a band across the bottom."""
    app.root.update()
    assert app.bar.winfo_width() <= gui.BAR_WIDTH
    assert app.bar.winfo_height() <= gui.BAR_HEIGHT
    assert app.bar.winfo_rootx() - app.root.winfo_rootx() < 40, "the block stands at the window's left edge"
    picks = app._labels["browse_zip"].master
    assert picks.winfo_rootx() >= app.bar.winfo_rootx() + app.bar.winfo_width(), "the buttons to its right"
    assert picks.winfo_rootx() + picks.winfo_width() > app.root.winfo_width() - 40, "at the window's right edge"


def test_the_headline_stands_under_the_name(app: gui.App) -> None:
    """The window says what it is for once, on the line under its name."""
    app.root.update()
    bar = app.bar
    assert app._labels["app_headline"] is bar.headline
    title = bar.bbox(bar._words["title"])
    assert bar.headline.winfo_y() > title[3], "the description is the line under the name"
    card = _bar_card(app)
    _, _, _, bottom = bar.bbox(card)
    assert bar.headline.winfo_y() + bar.headline.winfo_height() <= bottom, "and inside the card"
    said = [w for w in _walk(app.root) if isinstance(w, ttk.Label) and w.cget("text") == app.t("app_headline")]
    assert len(said) == 1, "said once, not again at the bottom of the window"


def test_the_bar_card_holds_its_mark(app: gui.App) -> None:
    """The mark is the biggest thing in the bar, so the card has to be taller than it:
    a mark spilling past the card's rounded edge reads as a drawing error."""
    app.root.update()
    bar = app.bar
    card = _bar_card(app)
    mark = next(item for item in _bar_items(app, "image"))
    _, top, _, bottom = bar.bbox(mark)
    _, card_top, _, card_bottom = bar.bbox(card)
    assert card_top <= top and bottom <= card_bottom, "the mark stands inside the card"


def test_the_version_is_the_smaller_word_of_the_name_s_own_line(app: gui.App) -> None:
    """The name is bold, the version beside it is smaller and not bold, and the two are
    one line: their letters stand on the same baseline, not their tops."""
    app.root.update()
    bar = app.bar
    assert bar.name_font.actual("weight") == "bold"
    assert bar.version_font.actual("weight") == "normal"
    assert bar.version_font.actual("size") < bar.name_font.actual("size")

    items = {bar.itemcget(item, "text"): item for item in _bar_items(app, "text")}
    name = bar.bbox(items[app.t("app_title")])
    version = bar.bbox(items[gui.__version__])
    assert version[0] > name[0], "the version follows the name"
    assert version[1] + bar.version_font.metrics("ascent") == name[1] + bar.name_font.metrics(
        "ascent"
    ), "the two words share a baseline"


def test_the_two_title_lines_stand_level_with_the_mark(app: gui.App) -> None:
    """The name and the description are the block's two lines: they are centred against
    the mark beside them, not crowded under the card's top edge."""
    app.root.update()
    bar = app.bar
    card = _bar_card(app)
    _, card_top, _, card_bottom = bar.bbox(card)
    name = bar.bbox(bar._words["title"])
    above = name[1] - card_top
    below = card_bottom - (bar.headline.winfo_y() + bar.headline.winfo_height())
    assert above >= gui.BAR_TITLE_DROP, "the two lines start below the card's edge"
    assert abs(above - below) <= 4, "with as much room under them as over"


def test_the_banner_is_a_link_to_the_release_it_versions(app: gui.App, monkeypatch) -> None:
    """The whole band - the card, the mark, the name and the version - is the release page
    they came from, and nothing about it is spelled out with a line under the words."""
    opened: list[str] = []
    monkeypatch.setattr(gui, "open_url", opened.append)
    app.root.update()
    bar = app.bar
    items = {bar.itemcget(item, "text"): item for item in _bar_items(app, "text")}
    name = items[app.t("app_title")]
    version = items[gui.__version__]
    assert "link" in bar.gettags(name) and "link" in bar.gettags(version), "both words are links"
    assert "link" in bar.gettags(_bar_card(app)), "the card behind them is one too"
    assert "link" in bar.gettags(next(item for item in _bar_items(app, "image"))), "and the mark beside them"
    assert not bar.name_font.actual("underline"), "the name's font draws no line under its letters"
    assert int(bar.itemcget(name, "underline")) <= 0, "and the words ask for none of their own"

    x, y = (int(value) for value in bar.coords(name))
    bar.event_generate("<Enter>", x=x, y=y)
    app.root.update()
    assert bar.cget("cursor") == "hand2", "the pointer says so too"

    bar.event_generate("<ButtonRelease-1>", x=x, y=y)
    app.root.update()
    assert opened == [gui.RELEASE_URL]


def test_a_button_on_the_band_is_not_the_release_link(app: gui.App, monkeypatch) -> None:
    """The card under the band's own buttons is the link: a button's release stops there,
    or closing the window would open the release page with it."""
    opened: list[str] = []
    asked: list[str] = []
    monkeypatch.setattr(gui, "open_url", opened.append)
    monkeypatch.setattr(gui, "system_bar_kept", lambda: False)
    monkeypatch.setattr(app, "bar_action", asked.append)
    app.set_frameless(True)
    try:
        app.root.update()
        bar = app.bar
        boxes = _bar_boxes(app)
        assert "close" in boxes, "the frameless window drew its own buttons"
        x = int(boxes["close"] + gui.BAR_BUTTON / 2)
        y = bar.winfo_height() // 2
        bar.event_generate("<ButtonPress-1>", x=x, y=y)
        bar.event_generate("<ButtonRelease-1>", x=x, y=y)
        app.root.update()
        assert asked == ["close"], "the button did its own job"
        assert opened == [], "and the release page stayed where it was"
    finally:
        app.set_frameless(False)


def test_holding_the_banner_moves_the_window_instead(app: gui.App, monkeypatch) -> None:
    """Where the block stands in for a system bar, the same press that could open the
    release page is what moves the window."""
    opened: list[str] = []
    moved: list[str] = []
    monkeypatch.setattr(gui, "open_url", opened.append)
    monkeypatch.setattr(app.root, "geometry", lambda spec="": moved.append(spec))
    app.root.update()
    bar = app.bar
    bar.frameless = True
    bar.redraw()
    name = next(item for item in _bar_items(app, "text") if bar.itemcget(item, "text") == app.t("app_title"))
    x, y = (int(value) for value in bar.coords(name))

    bar.event_generate("<Enter>", x=x, y=y)
    bar.event_generate("<ButtonPress-1>", x=x, y=y)
    bar.event_generate("<B1-Motion>", x=x + 30, y=y + 30)
    bar.event_generate("<ButtonRelease-1>", x=x + 30, y=y + 30)
    app.root.update()
    assert moved and moved[-1].startswith("+"), "the name moved the window"
    assert opened == [], "and opened nothing"


def test_the_bar_controls_stand_at_its_right_edge(app: gui.App, monkeypatch) -> None:
    _frameless(app, monkeypatch)
    try:
        app.root.update()
        boxes = _bar_boxes(app)
        assert sorted(boxes, key=lambda key: boxes[key]) == _controls(app), "the controls, left to right"
        assert boxes["close"] + gui.BAR_BUTTON < app.bar.winfo_width()
    finally:
        app.set_frameless(False)


def test_the_title_block_stays_the_same_card_when_the_window_widens(app: gui.App, monkeypatch) -> None:
    """The block is a card of its own, not a band stretched over the window: its controls
    stay where the card ends and the pick buttons are what moves."""
    _frameless(app, monkeypatch)
    _layout_settled(app)
    try:
        app.root.geometry("1200x600")
        app.root.update()
        close = _bar_boxes(app)["close"]
        width = app.bar.winfo_width()
        app.root.geometry("1300x600")
        app.root.update()
        assert _bar_boxes(app)["close"] == close, "the controls stay at the card's right edge"
        assert app.bar.winfo_width() == width, "and the card keeps its own width"
        picks = app._labels["browse_zip"].master
        assert picks.winfo_rootx() > app.bar.winfo_rootx() + app.bar.winfo_width(), "the buttons move with the edge"
    finally:
        app.set_frameless(False)


def test_the_bar_enlarges_the_window_and_puts_it_back(app: gui.App) -> None:
    app.root.geometry("700x600")
    app.root.update()
    before = app.root.geometry()
    app.bar_action("zoom")
    app.root.update()
    assert app.root.geometry() != before
    app.bar_action("zoom")
    app.root.update()
    assert app.root.geometry() == before


def test_the_bar_hides_the_window(app: gui.App) -> None:
    """The bar's hide button puts the window away."""
    if not _answers_a_hide(app.root):
        pytest.skip("no window manager here answers a window being put away")
    app.root.update()
    app.bar_action("hide")
    assert app.root.state() in ("iconic", "withdrawn")


def test_the_bar_closes_the_window(app: gui.App) -> None:
    app.bar_action("close")
    try:
        exists = bool(app.root.winfo_exists())
    except tk.TclError:  # the window is gone, which is the point
        exists = False
    assert not exists


def test_the_bar_follows_the_language(app: gui.App) -> None:
    english = app.t("app_headline")
    app.language_var.set("fr")
    app._relabel()
    texts = {app.bar.itemcget(item, "text") for item in _bar_items(app, "text")}
    assert app.t("app_title") in texts
    assert app._labels["app_headline"].cget("text") == app.t("app_headline")
    assert app._labels["app_headline"].cget("text") != english


def test_the_window_keeps_the_system_bar_it_is_given(app: gui.App) -> None:
    """Tk's only way to lose the title bar is `overrideredirect`, which hands the window
    back to the app: the taskbar entry, the resize edges and the minimise go with it,
    and so does the window manager that places, sizes and repaints the window. The bar
    the app draws is not worth that, so the window keeps its own."""
    app.root.update()
    assert app.frameless is False
    assert not app.root.overrideredirect()


def test_the_band_draws_no_buttons_over_the_system_bar(app: gui.App) -> None:
    """The system bar has the window's buttons. Drawing them again in the band gives the
    window two sets of them, so the band keeps its mark, its name and its description."""
    app.root.update()
    assert app.bar_controls() == []
    assert _bar_boxes(app) == {}
    assert len(_bar_items(app, "polygon")) == 1, "the card, and nothing else"


def test_a_frameless_window_draws_the_controls_it_replaced(app: gui.App, monkeypatch) -> None:
    """macOS is the one system where Tk hides the bar and leaves the window managed, so
    it is the one system with a frameless window - and a frameless window needs the
    buttons the bar it replaced was drawing."""
    monkeypatch.setattr(gui, "system_bar_kept", lambda: False)
    app.set_frameless(True)
    try:
        assert app.frameless is True
        boxes = set(_bar_boxes(app))
        assert {"hide", "zoom", "close"} <= boxes
    finally:
        app.set_frameless(False)


def test_the_options_page_never_asks_about_the_system_bar(app: gui.App, monkeypatch) -> None:
    """The bar is what the system allows rather than a preference: Tk loses it only by
    handing the window back to the app, so there is nothing to ask either way."""
    for kept in (True, False):
        monkeypatch.setattr(gui, "system_bar_kept", lambda value=kept: value)
        page = gui.Options(app)
        try:
            boxes = {item.cget("text") for item in page.grid.grid_slaves() if isinstance(item, ttk.Checkbutton)}
            assert not boxes, "the page asks about nothing you tick, the bar least of all"
        finally:
            page.top.destroy()


def test_the_window_opens_at_a_size_of_its_own(app: gui.App) -> None:
    """Tk leaves the size to the window manager, and a window left untold came up a
    small square."""
    app.root.update()
    assert app.root.winfo_width() >= min(gui.MIN_WIDTH, app.root.winfo_screenwidth())
    assert app.root.winfo_height() >= min(gui.MIN_HEIGHT, app.root.winfo_screenheight())


def test_the_window_is_as_big_as_its_widgets_ask_for(app: gui.App) -> None:
    """The manager answers a size request with a window of its own - its bar, a panel
    along the edge - and Tk lays the widgets out in the room the window was given, which
    cuts the column on the right. The window asks again until it has the room."""
    app.root.update()
    room = (
        app.root.winfo_screenwidth() - 2 * gui.WINDOW_MARGIN,
        app.root.winfo_screenheight() - 2 * gui.WINDOW_MARGIN,
    )
    assert app.root.winfo_width() >= min(app.root.winfo_reqwidth(), room[0])
    assert app.root.winfo_height() >= min(app.root.winfo_reqheight(), room[1])


def test_a_pack_does_not_choose_where_its_story_goes(app: gui.App, monkeypatch) -> None:
    """Nothing is written next to a book on its own: with nothing picked the line says
    the story would go to the home folder."""
    monkeypatch.setattr(gui.Path, "home", lambda: Path("/home"))
    app.pack_var.set("/books/Rachel/pack.zip")
    assert app.out_var.get() == ""
    assert app._paths_line.cget("text") == "/books/Rachel/pack.zip → /home"

    app.out_var.set("/stories")
    assert app._paths_line.cget("text") == "/books/Rachel/pack.zip → /stories"

    app.pack_var.set("/" + "deep" * 20 + "/pack.zip")
    line = app._paths_line.cget("text")
    assert line.endswith("pack.zip → /stories"), "a long path loses its front, not its end"
    assert len(line) <= gui.PATH_READ + 1 + 3 + len("/stories"), "and the line does not widen the window"


def test_the_book_is_picked_with_a_button(app: gui.App) -> None:
    """One button, no boxes: a pack is dropped on the window or picked from a list.
    The language the book is read in is asked beside it, at the top of the window."""
    button = app._labels["browse_zip"]
    assert isinstance(button, ttk.Button)
    row = button.master
    assert row.winfo_rootx() > app.bar.winfo_rootx(), "the picks stand right of the title block"
    assert row.winfo_rooty() < app.bar.winfo_rooty() + app.bar.winfo_height()
    assert app.story_language_box.winfo_rootx() > button.winfo_rootx(), "the language beside the pick"
    assert abs(app.story_language_box.winfo_rooty() - button.winfo_rooty()) <= 4, "one line, not a column"

    typed = [w for w in _walk(app.bar.master) if isinstance(w, ttk.Entry) and not isinstance(w, ttk.Combobox)]
    assert not typed, "no path is typed"


def test_the_pick_button_carries_the_book_s_mark(app: gui.App) -> None:
    """The book's own mark, so the button is read without its words. It is the size the
    window asked for: the height of a line of those words."""
    mark = app._pick_marks["book"]
    assert (mark.width(), mark.height()) == (app._pick_mark_size,) * 2
    assert app._pick_mark_size in gui.PICK_MARK_SIZES
    assert app._labels["browse_zip"].cget("image") == (str(mark),)


def test_every_mark_size_the_window_can_ask_for_is_shipped(app: gui.App) -> None:
    """The mark size comes from the words the window draws, which differ between screens,
    so every size the window can pick has to be a file the package carries."""
    for side in gui.PICK_MARK_SIZES:
        for name in gui.PICK_MARKS:
            photo = app._mark_photo(side, f"pick-{name}")
            assert photo is not None, f"no {side}-pixel {name} mark"
            assert (photo.width(), photo.height()) == (side, side)
        own = app._mark_photo(side)
        assert own is not None, f"no {side}-pixel mark of the app itself"
        assert (own.width(), own.height()) == (side, side)


def test_the_mark_is_not_a_different_height_from_the_words_beside_it(app: gui.App) -> None:
    """Tk draws words from points, which a Retina screen doubles, and never scales a photo
    image, so a mark of one fixed size reads small and high beside them there. The size is
    taken from the height of a line of words, so the two stay the same height."""
    linespace = tkfont.nametofont("TkDefaultFont").metrics("linespace")
    assert app._pick_mark_size - linespace <= 8, "the mark is not a block taller than the words"
    assert linespace - app._pick_mark_size <= 6, "and it is not smaller than the line it stands in"


def test_bigger_words_take_a_bigger_mark(app: gui.App) -> None:
    """The mark is chosen from the words, not fixed: a screen that draws the words twice
    as tall gets the bigger mark, which is what a Retina screen asks for."""
    words = tkfont.nametofont("TkDefaultFont")
    own = words.actual("size")
    try:
        words.configure(size=own * 2)
        assert app._mark_size() == max(gui.PICK_MARK_SIZES)
    finally:
        words.configure(size=own)


def test_the_two_marks_at_the_top_are_drawn_in_colour(app: gui.App) -> None:
    """The book and the machine are the two things the window opens with, and each mark is
    read on its own: they are drawn in their own colours, not in the window's ink."""
    app.root.update()
    for name in gui.PICK_MARKS:
        mark = app._pick_marks[name]
        seen = {
            "#%02x%02x%02x" % mark.get(x, y)
            for x in range(mark.width())
            for y in range(mark.height())
        }
        drawn = seen - {"#000000"}
        assert drawn, f"the {name} mark draws nothing"
        assert gui.INK not in drawn, f"the {name} mark is drawn in the window's own ink"


def test_the_machine_is_picked_under_the_book(app: gui.App) -> None:
    """Which machine the story is made for is asked for on the line under the button that
    opens the book, its box standing under the language box, and no wider than the
    longest name it holds."""
    app.root.geometry("1300x700")
    app.root.update()
    button = app._labels["browse_zip"]
    assert app.t("browse_zip") == "Open a pack"
    assert app.format_box.master is button.master, "both stand on the window's top line"
    assert app.format_box.winfo_rooty() > button.winfo_rooty(), "the machine is the line under the book"
    assert abs(app.format_box.winfo_rootx() - app.story_language_box.winfo_rootx()) <= 2, (
        "the two boxes share an edge"
    )
    longest = max(len(name) for name in app.format_box["values"])
    assert int(app.format_box.cget("width")) == longest, "the box is as wide as its own names"


def test_the_output_folder_is_set_with_the_other_options(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    stories = tmp_path / "stories"
    stories.mkdir()
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(stories))
    page = gui.Options(app)
    _probed(page)
    page._pick_folder(page.output_box)
    page._close()

    assert app.out_var.get() == str(stories)
    reopened = gui.App(gui.make_root(), options=settings.load())
    try:
        assert reopened.out_var.get() == str(stories)
    finally:
        reopened.root.destroy()


def test_an_output_folder_that_was_never_picked_is_home(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gui.Path, "home", lambda: tmp_path)
    app.out_var.set("")
    assert app._out_dir() == tmp_path


def test_the_options_page_can_point_the_output_at_telmi_sync(app: gui.App, tmp_path, monkeypatch) -> None:
    """Telmi-Sync reads ~/.telmi/stories each time it starts, so a story written there
    is on its shelf without an import."""
    stories = tmp_path / ".telmi" / "stories"
    stories.mkdir(parents=True)
    monkeypatch.setattr(gui.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))

    page = gui.Options(app)
    _probed(page)
    page._telmi_stories()
    page._close()

    assert app.out_var.get() == str(stories)
    assert app.options["output_dir"] == str(stories)
    written = json.loads((tmp_path / "config" / "daisy2telmi" / "config.json").read_text(encoding="utf-8"))
    assert written["output_dir"] == str(stories)


def test_the_options_page_says_when_telmi_sync_never_ran_here(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gui.Path, "home", lambda: tmp_path)
    page = gui.Options(app)
    _probed(page)
    page._telmi_stories()

    assert "no Telmi-Sync stories folder" in app.log_view.get("1.0", "end")
    assert page.output_box.get() == ""
    assert not (tmp_path / ".telmi").exists(), "the folder is Telmi-Sync's to make"
    page.top.destroy()


def test_a_second_pack_loses_the_cover_the_app_found(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """A cover, an author and a title the services found were found for one book, so
    the next pack gets its own. Everything else the window holds carries over."""
    monkeypatch.setattr(app, "_cover_lookup", lambda *args: None)
    app.options["cut"] = "paragraph"
    app.format_var.set("flam")

    first = tmp_path / "wesh.zip"
    first.write_bytes(b"PK")
    app.pack_var.set(str(first))
    app._find_cover()
    app._took_cover(app._cover_job, str(tmp_path / "cover-1.jpg"), "Wesh", "Rachel Corenblit")
    assert app.cover_var.get() == str(tmp_path / "cover-1.jpg")
    assert (app.title_var.get(), app.author_var.get()) == ("Wesh", "Rachel Corenblit")

    second = tmp_path / "aiguille.zip"
    second.write_bytes(b"PK")
    app.pack_var.set(str(second))
    app._find_cover()
    assert app.cover_var.get() == "", "the cover found for the first pack does not follow it"
    assert (app.title_var.get(), app.author_var.get()) == ("", ""), "nor the words it filled the boxes with"
    assert app.options["cut"] == "paragraph" and app.format_var.get() == "flam", "the chosen settings stayed"

    mine = tmp_path / "mine.png"
    mine.write_bytes(images.placeholder_png(300, 900))
    app.cover_var.set(str(mine))
    app.author_var.set("Corenblit")
    app._find_cover()
    assert app.cover_var.get() == str(mine), "a cover the user picked is kept"
    assert app.author_var.get() == "Corenblit", "words the user typed are kept"


def test_a_cover_lookup_says_it_is_searching_and_can_be_called_off(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """Four services are asked before the answer says there is nothing, so the window
    says it is working - and gives the way to call it off."""
    monkeypatch.setattr(app, "_cover_lookup", lambda *args: None)
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app._find_cover()
    assert app.cover_note.winfo_manager() == "pack", "the window says it is searching"
    assert app.cover_stop.winfo_manager() == "pack", "and offers the way to stop"

    job = app._cover_job
    app._stop_cover()
    assert app.cover_note.winfo_manager() == "", "the waiting goes away with the stop"
    assert app.cover_stop.winfo_manager() == ""
    assert app.t("cover_stopped") in app.log_view.get("1.0", "end")

    app._took_cover(job, str(tmp_path / "late.jpg"), "L'Aiguille creuse", "")
    assert app.cover_var.get() == "", "the answer a stopped lookup posts is an old one"


def test_the_words_typed_are_asked_of_the_catalogues(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The pack is named after its folder. Typing the book's real title and author and
    asking here asks the same services the pack's own metadata is asked of, and takes
    their answer into the Image box."""
    asked: list[tuple[str, str]] = []

    def find(words, dest: Path) -> Path:
        asked.append((words.title, words.author))
        dest.write_bytes(b"\xff\xd8\xff")
        return dest

    monkeypatch.setattr(covers, "find", find)
    app.title_var.set("Une vie")
    app.author_var.set("Guy de Maupassant")
    app._search_words()
    for _ in range(100):
        app._drain()
        if app.cover_var.get():
            break
        time.sleep(0.05)

    assert asked == [("Une vie", "Guy de Maupassant")]
    assert Path(app.cover_var.get()).read_bytes().startswith(b"\xff\xd8\xff")
    assert app.cover_note.winfo_manager() == "", "the waiting goes away with the answer"


def test_a_search_the_user_asked_replaces_the_cover_the_app_had_found(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The Image box holds a cover the app suggested from the pack's own words. A
    search the user asked for is not a suggestion, so it takes the box over."""
    monkeypatch.setattr(app, "_cover_lookup", lambda *args: None)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app._find_cover()
    app._took_cover(app._cover_job, str(tmp_path / "wrong.jpg"), "MaupassantUneVie", "Unknown")
    assert app.cover_var.get() == str(tmp_path / "wrong.jpg")

    def find(_words, dest: Path) -> Path:
        dest.write_bytes(b"\xff\xd8\xff")
        return dest

    monkeypatch.setattr(covers, "find", find)
    app.title_var.set("Une vie")
    app._search_words()
    for _ in range(100):
        app._drain()
        if app.cover_var.get() != str(tmp_path / "wrong.jpg"):
            break
        time.sleep(0.05)

    assert Path(app.cover_var.get()).read_bytes().startswith(b"\xff\xd8\xff")


def _story_lookup(
    app: gui.App, tmp_path: Path, monkeypatch, player: str, found: Path | None, block: threading.Event | None = None
) -> tuple[Path, list[str]]:
    """Ask the window for the cover of a story pack that carries one of its own.

    Returns the cover the pack carries and the titles the catalogues were asked for.
    With `block`, the pack is held on the worker thread until the event is set and
    nothing is waited for here, so the caller can watch the window while it reads.
    """
    cover = tmp_path / "story" / "cover.png"
    cover.parent.mkdir()
    cover.write_bytes(images.placeholder_png(320, 240))
    pack = StoryPack(root=cover.parent, layout="studio", cover=cover)
    asked: list[str] = []

    def find(book, _dest: Path) -> Path | None:
        asked.append(book.title)
        return found

    book = Book(
        title="Le Loup",
        chapters=(Chapter(title="Un", segments=(AudioSegment(src=cover.parent / "s0.mp3"),)),),
        language="fr",
    )
    def read(_pack, _level):
        if block is not None:
            block.wait(10)
        return book

    monkeypatch.setattr(gui, "open_pack", lambda _path: contextlib.nullcontext(pack))
    monkeypatch.setattr(gui, "extract", read)
    monkeypatch.setattr(gui.story_reader, "player_of", lambda _pack: player)
    monkeypatch.setattr(covers, "find", find)
    (tmp_path / "story.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "story.zip"))
    app._find_cover()
    if block is not None:
        return cover, asked
    for _ in range(100):
        app._drain()
        if app.cover_var.get():
            break
        time.sleep(0.05)
    return cover, asked


def test_the_wheel_turns_while_a_pack_is_read(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """A pack is read whole before its card can be lettered, and a big one takes long
    enough that a window with a wheel standing still read as one that had stopped."""
    release = threading.Event()
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None, block=release)

    assert app.progress.turning, "the wheel turns while the pack is being read"

    release.set()
    for _ in range(200):
        app._drain()
        if app.cover_var.get():
            break
        time.sleep(0.05)
    assert app.cover_var.get(), "the picture the pack carries arrives when the read is done"
    assert not app.progress.turning, "and the wheel stops with it"


def test_a_story_takes_its_own_cover_without_asking_the_catalogues(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    cover, asked = _story_lookup(app, tmp_path, monkeypatch, "telmi", None)

    taken = Path(app.cover_var.get())
    assert taken.read_bytes() == cover.read_bytes()
    assert taken != cover, "the folder a pack was read from is gone by the time the box is used"
    assert asked == [], "the pack already carries the picture its cards were drawn over"
    assert app._own_cover == taken


def test_a_lunii_story_is_asked_for_a_cover_before_its_own_is_taken(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The Lunii draws its pictures in greys, which read badly on a colour screen."""
    found = tmp_path / "print.jpg"
    found.write_bytes(b"\xff\xd8\xff")
    cover, asked = _story_lookup(app, tmp_path, monkeypatch, "lunii", found)

    assert asked == ["Le Loup"]
    assert app.cover_var.get() == str(found)
    assert app._own_cover is None


def test_a_lunii_story_keeps_its_own_cover_when_nothing_was_found(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    cover, asked = _story_lookup(app, tmp_path, monkeypatch, "lunii", None)

    assert asked == ["Le Loup"]
    taken = Path(app.cover_var.get())
    assert taken.read_bytes() == cover.read_bytes()
    assert app._own_cover == taken


def _shipped_lookup(app: gui.App, tmp_path: Path, monkeypatch, found: Path | None) -> tuple[Path, list[str]]:
    """Ask the window for the cover of a pack that ships one among its own files.

    Returns the cover the pack ships and the titles the catalogues were asked for.
    """
    root = tmp_path / "book"
    (root / "img").mkdir(parents=True)
    cover = root / "img" / "cover.jpg"
    cover.write_bytes(b"\xff\xd8\xff" + b"jacket" * 60)
    (root / "spacer.gif").write_bytes(b"GIF89a" + b" " * 40)
    (root / "img" / "plate1.png").write_bytes(b"\x89PNG" + b"plate" * 60)
    asked: list[str] = []

    def find(book, _dest: Path) -> Path | None:
        asked.append(book.title)
        return found

    book = Book(
        title="Le Loup",
        chapters=(Chapter(title="Un", segments=(AudioSegment(src=root / "s0.mp3"),)),),
        language="fr",
    )
    monkeypatch.setattr(gui, "open_pack", lambda _path: contextlib.nullcontext(DaisyPack(root=root)))
    monkeypatch.setattr(gui, "extract", lambda _pack, _level: book)
    monkeypatch.setattr(covers, "find", find)
    (tmp_path / "book.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "book.zip"))
    app._find_cover()
    for _ in range(100):
        app._drain()
        if app.cover_var.get():
            break
        time.sleep(0.05)
    return cover, asked


def test_a_pack_shipping_a_cover_is_not_asked_of_the_catalogues(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    cover, asked = _shipped_lookup(app, tmp_path, monkeypatch, None)

    taken = Path(app.cover_var.get())
    assert taken.name == cover.name
    assert taken.read_bytes() == cover.read_bytes()
    assert asked == [], "the pack carries the print book's own cover in its own folder"
    assert app._own_cover == taken


def test_the_picture_search_opens_on_the_pictures_the_pack_ships(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The browse button opens where the pack's pictures were copied, ahead of the folder
    the last browse ended in."""
    _shipped_lookup(app, tmp_path, monkeypatch, None)

    assert app._picture_dir is not None
    assert (app._picture_dir / "img" / "plate1.png").is_file()
    assert not (app._picture_dir / "spacer.gif").is_file(), "a spacer is not a picture"
    app.options["last_dir"] = str(tmp_path)
    assert app._start_dir("", app._picture_dir) == str(app._picture_dir)
    assert app._start_dir() == str(tmp_path)


def test_the_cover_a_pack_ships_is_not_asked_for_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """The converter reads the pack's own cover, and each part's own picture, off the pack."""
    _shipped_lookup(app, tmp_path, monkeypatch, None)

    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert "--cover" not in typed
    assert "--find-cover" not in typed


def test_the_window_offers_to_keep_a_cover_only_for_a_pack_that_carries_one(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    assert app.original_frame.winfo_manager() == "", "nothing was read from any pack yet"
    app.root.update()
    assert not app.cover_audio_original_box.winfo_ismapped(), "nor the tick for its sound"
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None)
    assert app.original_frame.winfo_manager() == "pack"
    app.root.update()
    assert app.cover_audio_original_box.winfo_ismapped(), "both ticks appear once a pack is known to carry its own"


def test_keeping_the_chapter_sounds_greys_out_the_card_audio(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """A chapter that keeps the recording it was made with leaves the card nothing to say
    before it: the box that chooses what a card says is greyed with the tick on, and comes
    back when the tick is taken off."""
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None)
    assert "disabled" not in app.announce_box.state(), "the box answers while nothing is kept"

    app.cover_audio_original_var.set(True)
    app._pick_cover_audio_original()
    assert "disabled" in app.announce_box.state(), "keeping the sound takes the choice away"
    assert "disabled" in app.announce_try_button.state(), "and there is nothing left to hear"
    assert str(app._labels["opt_announce"].cget("foreground")) == gui.MUTED, "the words say so too"

    app.cover_audio_original_var.set(False)
    app._pick_cover_audio_original()
    assert "disabled" not in app.announce_box.state(), "taking the tick off gives the choice back"
    assert "disabled" not in app.announce_try_button.state()
    assert str(app._labels["opt_announce"].cget("foreground")) == gui.INK


def test_keeping_the_chapter_sounds_leaves_no_voice_to_look_for(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """The red line beside the voice box warns about the voice the cards would be read
    with. A run that keeps the pack's own recordings speaks no card at all, so the line
    has nothing left to warn about."""
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)
    app.options["tts"] = "piper"
    app.options["speech_language"] = None
    app.options["language"] = "fr"
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None)
    app._show_voice_warning()
    assert app.voice_warning.cget("text") == app.t("voice_missing").format(language="Français")

    app.cover_audio_original_var.set(True)
    app._pick_cover_audio_original()
    assert app.voice_warning.cget("text") == "", "no card is spoken, so no voice is missing"

    app.cover_audio_original_var.set(False)
    app._pick_cover_audio_original()
    assert app.voice_warning.cget("text") == app.t("voice_missing").format(language="Français")


def test_keeping_the_cover_asks_the_converter_for_no_picture_at_all(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None)
    app.cover_original_var.set(True)
    app._pick_cover_original()
    app.cover_audio_original_var.set(True)
    app._pick_cover_audio_original()

    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert "--cover-original" in typed
    assert "--cover-audio-original" in typed
    assert "--cover " not in typed
    assert "--find-cover" not in typed


def test_keeping_the_cover_puts_the_pack_s_own_picture_back_in_the_box(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """A Lunii's own greys read badly on a monitor, so the window looked for a print
    cover; keeping the cover asks for the one the pack carries instead."""
    found = tmp_path / "print.jpg"
    found.write_bytes(b"\xff\xd8\xff")
    cover, _ = _story_lookup(app, tmp_path, monkeypatch, "lunii", found)
    assert app.cover_var.get() == str(found)

    app.cover_original_var.set(True)
    app._pick_cover_original()

    taken = Path(app.cover_var.get())
    assert taken.read_bytes() == cover.read_bytes()
    assert app._own_cover == taken


def test_keeping_the_pack_pictures_and_redrawing_them_are_one_choice(app: gui.App) -> None:
    """The run is given one ask: both together is a contradiction the converter refuses."""
    app.options["cover_scenes"] = True
    app.cover_original_var.set(True)
    app._pick_cover_original()
    assert app.options["cover_scenes"] is False, "keeping what the pack carries gives the redraw up"

    app.options["cover_scenes"] = True
    app.cover_original_var.set(False)
    app._one_cover_ask()
    assert app.cover_original_var.get() is False, "asking for redrawn pictures gives the keeping up"
    assert app.options["cover_original"] is False


def test_keeping_the_cover_leaves_the_frame_knobs_live(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """Keeping the cover says which picture the cards get, not how it is fitted out: the
    picture a pack carries was drawn for another player's screen, and reshaping it onto
    this one is exactly what the tick cannot do for you."""
    _story_lookup(app, tmp_path, monkeypatch, "telmi", None)
    app.cover_original_var.set(True)
    app._pick_cover_original()

    for widget in (app.crop_zoom_label, app.crop_zoom_in, app.crop_zoom_out, app.contrast_box, app.luminosity_box):
        assert "disabled" not in widget.state()
    for widget in (app.ai_cover_button, app.cover_back_button, app.cover_next_button, app.ai_advanced_button):
        assert "disabled" in widget.state(), "a redrawn cover is not one the pack carries"
    assert "disabled" in app.osd_box.state(), "lettering over a kept cover would undo the keeping"

    app._set_crop_zoom(1.5)
    assert app._crop_zoom_value == 1.5, "the zoom still answers while the cover is kept"
    app._step_crop_aspect(-1)
    assert app._crop_aspect_value < 1.0, "the shape still answers while the cover is kept"

    app.cover_original_var.set(False)
    app._pick_cover_original()
    for widget in (app.crop_zoom_label, app.contrast_box, app.osd_box, app.ai_cover_button):
        assert "disabled" not in widget.state()


def test_a_pasted_link_becomes_the_cover(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The Image box takes a file or a link: a link is fetched and the box is left
    holding the picture it gave."""

    def link(_url: str, dest: Path) -> Path:
        dest.write_bytes(b"\xff\xd8\xff")
        return dest

    monkeypatch.setattr(covers, "link", link)
    app.cover_var.set("https://example.org/cover.jpg")
    app._cover_typed()
    for _ in range(100):
        app._drain()
        if app.cover_var.get() and not gui.is_link(app.cover_var.get()):
            break
        time.sleep(0.05)

    assert Path(app.cover_var.get()).read_bytes().startswith(b"\xff\xd8\xff")


def test_a_link_in_the_image_box_is_fetched_before_the_book_is_converted(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """One press of the Save button does both jobs: the picture lands, then the run
    that was asked for goes on over it."""

    def link(_url: str, dest: Path) -> Path:
        dest.write_bytes(b"\xff\xd8\xff")
        return dest

    monkeypatch.setattr(covers, "link", link)
    runs: list[tuple] = []
    monkeypatch.setattr(app, "_convert", lambda *args: runs.append(args))
    pack = tmp_path / "pack.zip"
    pack.write_bytes(b"pk")
    app.pack_var.set(str(pack))
    app.out_var.set(str(tmp_path))
    app.cover_var.set("https://example.org/cover.jpg")

    app._start()
    assert runs == [], "the run waits for the picture"

    for _ in range(100):
        app.root.update()
        app._drain()
        if runs:
            break
        time.sleep(0.05)

    assert runs, "the run went on once the link was a file"
    _source, _out_dir, cover, _force, card, _send_on = runs[0]
    assert Path(cover).read_bytes().startswith(b"\xff\xd8\xff")
    assert card is None, "no card was asked for"


def test_a_link_to_no_picture_says_so(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(covers, "link", lambda _url, _dest: None)
    app.cover_var.set("https://example.org/blank.gif")
    app._cover_typed()
    for _ in range(100):
        app._drain()
        if app.t("cover_link_failed") in app.log_view.get("1.0", "end"):
            break
        time.sleep(0.05)

    assert app.t("cover_link_failed") in app.log_view.get("1.0", "end")
    assert app.cover_var.get() == ""


def test_a_search_link_is_handed_to_the_desktop_s_own_opener(monkeypatch) -> None:
    """`webbrowser` searches a fixed list of program names and answers only True or
    False, so a machine whose opener answers to another name opens nothing and says
    nothing."""
    started: list[list[str]] = []

    class Opened:
        returncode = 0
        stderr = b""

    def run(args, **_flags):
        started.append(list(args))
        return Opened()

    monkeypatch.setattr(gui.sys, "platform", "linux")
    monkeypatch.setattr(gui.subprocess, "run", run)

    assert gui.open_url("https://duckduckgo.com/?q=x") is True
    assert started == [["xdg-open", "https://duckduckgo.com/?q=x"]]


def test_the_gnome_opener_is_asked_with_the_command_that_opens(monkeypatch) -> None:
    """`gio` is a tool with commands, not an opener: asked on its own it answers with its
    usage and exits, so the address has to be handed to its `open` command."""
    started: list[list[str]] = []

    class Opened:
        returncode = 0
        stderr = b""

    def run(args, **_flags):
        words = list(args)
        started.append(words)
        if words[0] == "xdg-open":
            raise FileNotFoundError("no xdg-open")
        return Opened()

    monkeypatch.setattr(gui.sys, "platform", "linux")
    monkeypatch.setattr(gui.subprocess, "run", run)

    assert gui.open_url("https://example.com") is True
    assert started == [["xdg-open", "https://example.com"], ["gio", "open", "https://example.com"]]


def test_an_opener_that_started_but_took_nothing_is_said(monkeypatch, caplog) -> None:
    """`xdg-open` stands on a Debian machine that has no browser configured for it: it
    starts, finds no way out and says so on its way back. A link that opened nothing must
    not answer as one that did."""

    class Opened:
        returncode = 1
        stderr = b"xdg-open: no method available for 'https://example.com'"

    monkeypatch.setattr(gui.sys, "platform", "linux")
    monkeypatch.setattr(gui.subprocess, "run", lambda *_args, **_flags: Opened())
    monkeypatch.setattr(gui.webbrowser, "open", lambda _url: False)

    with caplog.at_level(logging.ERROR):
        assert gui.open_url("https://example.com") is False

    assert "no method available" in caplog.text, "what the opener said is written where the user is looking"
    assert "https://example.com" in caplog.text, "and the address is kept so it can be typed somewhere"


def test_a_machine_with_no_opener_falls_back_to_webbrowser(monkeypatch) -> None:
    monkeypatch.setattr(gui.sys, "platform", "linux")

    def refuse(_args, **_flags):
        raise FileNotFoundError("no xdg-open")

    opened: list[str] = []
    monkeypatch.setattr(gui.subprocess, "run", refuse)
    monkeypatch.setattr(gui.webbrowser, "open", lambda url: opened.append(url) or True)

    assert gui.open_url("https://example.org") is True
    assert opened == ["https://example.org"]


def test_an_opener_that_finds_no_browser_says_so(monkeypatch, caplog) -> None:
    """`xdg-open` is on most Linux machines and still opens nothing where no browser is
    registered for it: the window has to say that, not report a link that opened."""

    class Refused:
        returncode = 2
        stderr = b"xdg-open: no method available for opening 'https://example.org'\n"

    monkeypatch.setattr(gui.sys, "platform", "linux")
    monkeypatch.setattr(gui.subprocess, "run", lambda _args, **_flags: Refused())
    monkeypatch.setattr(gui.webbrowser, "open", lambda _url: False)

    with caplog.at_level(logging.ERROR):
        assert gui.open_url("https://example.org") is False
    assert "no method available" in caplog.text


def test_the_search_writes_the_link_it_tried(app: gui.App, monkeypatch) -> None:
    """Where the machine opens nothing, the log still holds the link to open by hand."""
    monkeypatch.setattr(gui, "open_url", lambda _url: False)
    app.author_var.set("Rachel Corenblit")
    app.title_var.set("Wesh la fée")
    handler = gui.attach_log_handler(app)
    try:
        app._search_cover("ddg")
        app._drain()
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    shown = app.log_view.get("1.0", "end")
    assert "duckduckgo.com" in shown and "Wesh+la" in shown


def test_a_verbose_window_writes_the_command_lines_it_would_otherwise_hide(app: gui.App) -> None:
    """On Windows the window is the only place the app can write: no terminal beside it."""
    handler = gui.attach_log_handler(app, verbose=True)
    try:
        logging.getLogger("daisy2telmi").debug("running: ffmpeg -i s01.mp3 out.mp3")
        logging.getLogger("daisy2telmi").info("wrote 6 file(s)")
        app._drain()
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    shown = app.log_view.get("1.0", "end")
    assert "ffmpeg -i s01.mp3" in shown, "the detailed log arrives in the frame"
    assert "wrote 6 file(s)" in shown
    assert app.log_view.tag_ranges("detail"), "the detailed lines read as fine print"


def test_the_window_reads_the_converter_s_own_errors(app: gui.App) -> None:
    """The converter and the window log through the same logger, or a run that stops
    says nothing where the user is looking at it."""
    handler = gui.attach_log_handler(app)
    try:
        cli.log.error("%s: %s holds a story", cli.OVERWRITE, "story")
        app._drain()
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    assert app._errors, "the converter's error was counted"
    app._report(2)
    assert app._report_line.cget("text") == app.t("report_overwrite")


def test_a_launch_with_only_a_verbosity_flag_opens_the_window(monkeypatch) -> None:
    """`daisy-convertor --verbose` is the window, told to write everything it does."""
    opened: list[bool] = []
    monkeypatch.setattr(gui, "run_gui", lambda verbose=False: opened.append(verbose) or 0)
    assert cli.main(["--verbose"]) == 0
    assert opened == [True]


def test_a_second_pack_loses_the_parts_dropped_from_the_first(app: gui.App, tmp_path: Path) -> None:
    """A dropped part is a number in one book's part list. The next pack has its own
    list, and the same numbers would cut its opening away in silence."""
    for name in ("wesh.zip", "aiguille.zip"):
        (tmp_path / name).write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "wesh.zip"))
    app.dropped = {1, 2, 3}
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    assert app.dropped == set(), "a different book, different part numbers"

    app.dropped = {4}
    app.format_var.set("flam")
    assert app.dropped == {4}, "the same pack keeps what was dropped from it"


def test_a_second_pack_is_asked_for_before_it_takes_the_opened_one(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The cover picked, the parts left out and the level the book was cut at all belong to
    the pack that is open, and nothing carries over to the next one. So a second pack is
    asked for - and the same file chosen again is the same pack, so it is not."""
    for name in ("wesh.zip", "aiguille.zip"):
        (tmp_path / name).write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "wesh.zip"))
    app.dropped = {2}
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, text: asked.append(text) or True)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "aiguille.zip"))
    monkeypatch.setattr(app, "_find_cover", lambda: None)

    app._pick_pack_file()

    assert asked == [app.t("pack_replace").format(pack="wesh.zip")], "the question names the pack being dropped"
    assert app.pack_var.get() == str(tmp_path / "aiguille.zip")
    assert app.dropped == set(), "and what was set up for the first pack went with it"

    asked.clear()
    app._pick_pack_file()
    assert asked == [], "choosing the opened pack again is not a second pack"


def test_answering_no_leaves_the_opened_pack_and_everything_set_up_for_it(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    for name in ("wesh.zip", "aiguille.zip"):
        (tmp_path / name).write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "wesh.zip"))
    app.dropped = {2}
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _text: False)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "aiguille.zip"))
    monkeypatch.setattr(app, "_find_cover", lambda: None)

    app._pick_pack_file()

    assert app.pack_var.get() == str(tmp_path / "wesh.zip"), "the pack stayed where it was"
    assert app.dropped == {2}, "and so did the parts left out of it"


def test_the_window_still_opens_when_tkdnd_cannot_load(monkeypatch) -> None:
    """The package can install and still fail to load its library at runtime, which is
    what a Windows machine does at random. The window then browses without the drop."""

    class Broken:
        @staticmethod
        def Tk():
            raise RuntimeError("Unable to load tkdnd library.")

    monkeypatch.setattr(gui, "TkinterDnD", Broken)
    monkeypatch.setattr(gui, "DND_FILES", "{DND_FILES}")

    try:
        root = gui.make_root()
    except tk.TclError as exc:  # a runner with no display at all
        assert gui.DND_FILES is None and gui.TkinterDnD is None, "the fallback ran anyway"
        pytest.skip(f"Tk cannot draw the window: {exc}")
    try:
        assert not hasattr(root, "drop_target_register"), "the window fell back on plain Tk"
        assert gui.DND_FILES is None and gui.TkinterDnD is None
    finally:
        root.destroy()


def test_a_pack_dropped_on_the_window_is_asked_for_too(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """Dropping is the other way a pack arrives, and it replaces the opened one the same
    way, so it goes through the same question."""
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")

    class Event:
        data = "{/tmp/aiguille.zip}"

    (tmp_path / "wesh.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "wesh.zip"))
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, text: asked.append(text) or True)
    monkeypatch.setattr(app, "_find_cover", lambda: None)

    app._on_drop(Event())

    assert asked == [app.t("pack_replace").format(pack="wesh.zip")]
    assert app.pack_var.get() == "/tmp/aiguille.zip"


def _window_open(app: gui.App) -> bool:
    """Whether the window is still there. Destroying the root takes the whole Tcl
    interpreter with it, so asking a closed window is itself refused."""
    try:
        return bool(app.root.winfo_exists())
    except tk.TclError:
        return False


def test_closing_the_window_says_what_the_opened_pack_held(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The parts left out of a pack, the cover and the framing chosen for it exist only in
    this window. Closing it drops them, so it says so first - and answering no keeps the
    window open."""
    (tmp_path / "wesh.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "wesh.zip"))
    app.dropped = {2}
    asked: list[tuple[str, str]] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, text: asked.append((title, text)) or False)

    app._quit()

    assert asked == [(app.t("quit_title"), app.t("quit_pack").format(pack="wesh.zip"))]
    assert _window_open(app), "answering no keeps the window where it was"

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _text: True)
    app._quit()
    assert not _window_open(app), "answering yes closes it"


def test_closing_the_window_warns_about_jobs_no_file_holds(app: gui.App, tmp_path, monkeypatch) -> None:
    """A job outlives the window only in a file. A list that was never written to one is
    lost with it, so it is said - and a list a file holds is not a loss worth asking about."""
    _keep_two_jobs(app, tmp_path)
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, text: asked.append(text) or False)

    app._quit()

    assert asked == [app.t("quit_jobs").format(count=2)]
    assert _window_open(app)

    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path))
    app._save_jobs()
    asked.clear()
    app._quit()
    assert asked == [], "the saved list is on the disk, so nothing was asked"
    assert not _window_open(app)


def test_closing_a_window_that_holds_nothing_is_not_asked_for(app: gui.App, monkeypatch) -> None:
    def asked(*_args):
        raise AssertionError("an empty window loses nothing, so nothing should be asked")

    monkeypatch.setattr(gui.messagebox, "askokcancel", asked)
    app._quit()
    assert not _window_open(app)


def test_a_dialog_opens_where_the_pack_is(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(gui.Browser, "run", lambda self: opened.append(str(self.current)) or "")

    app._pick_pack_file()
    assert opened[0] == str(Path.home())

    app.pack_var.set(str(tmp_path / "Wesh.zip"))
    app._pick_pack_file()
    assert opened[1] == str(tmp_path)


def test_the_next_dialog_opens_where_the_last_one_ended(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The folder a file list was left in is kept in the config file, so a window
    reopened tomorrow starts where the user was looking."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    seen: list[str] = []

    def stub(self: gui.Browser) -> str:
        seen.append(str(self.current))
        self.current = elsewhere  # the list was left showing that folder
        return str(elsewhere / "pack.zip")

    monkeypatch.setattr(gui.Browser, "run", stub)

    app._pick_pack_file()
    assert seen == [str(Path.home())]

    app.pack_var.set("")
    app._pick_pack_file()
    assert seen[1] == str(elsewhere)

    reopened = gui.App(gui.make_root())
    try:
        reopened._pick_pack_file()
    finally:
        reopened.root.destroy()
    assert seen[2] == str(elsewhere), "the folder outlived the window that opened it"


def test_a_folder_that_went_away_is_not_reopened(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    gone = tmp_path / "moved-away"
    gone.mkdir()
    app.options["last_dir"] = str(gone)
    gone.rmdir()
    seen: list[str] = []
    monkeypatch.setattr(gui.Browser, "run", lambda self: seen.append(str(self.current)) or "")

    app._pick_pack_file()
    assert seen == [str(Path.home())]


@pytest.fixture()
def browser(app: gui.App, tmp_path: Path) -> gui.Browser:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "pack.zip").write_bytes(b"PK")
    (tmp_path / ".hidden").write_bytes(b"x")
    window = gui.Browser(app, title="test", folder=tmp_path, pick="file")
    try:
        yield window
    finally:
        if window.top.winfo_exists():
            window.top.destroy()


def _rows(window: gui.Browser) -> list[tuple[str, str]]:
    return [tuple(window.tree.item(row, "values")[:2]) for row in window.tree.get_children()]


def test_the_browser_lists_folders_before_files(browser: gui.Browser) -> None:
    assert _rows(browser) == [
        ("chapters", browser.app.t("kind_folder")),
        ("pack.zip", browser.app.t("kind_file")),
    ]


def test_a_filter_brings_the_hidden_ones_back(browser: gui.Browser) -> None:
    browser.filter_var.set("hidden")
    browser._list()
    assert [name for name, _kind in _rows(browser)] == [".hidden"]


def test_the_list_is_a_window_of_its_own_not_three_rows(browser: gui.Browser) -> None:
    """Tk's own dialog drew its list 90 pixels tall; the app asks for a window and
    gives the whole of it to the list."""
    assert browser.WIDTH >= 1000 and browser.HEIGHT >= 600
    assert browser.top.grid_rowconfigure(1)["weight"] == 1
    assert set(browser.tree.grid_info()["sticky"]) == set("nsew")


def test_the_file_list_marks_a_picked_row_in_the_same_blue(browser: gui.Browser) -> None:
    """The list carries a style of its own for its taller rows, so the blue has to
    reach the style the list actually uses, not only the plain Treeview."""
    style = ttk.Style(browser.app.root)
    name = browser.tree.cget("style")
    assert style.lookup(name, "background", ("selected",)) == gui.NAVY
    assert style.lookup(name, "foreground", ("selected",)) == "#ffffff"


def test_a_folder_is_walked_into_and_a_file_ends_the_window(browser: gui.Browser, tmp_path: Path) -> None:
    (tmp_path / "chapters" / "part.mp3").write_bytes(b"x")

    browser.tree.selection_set(browser.tree.get_children()[0])
    browser._pick_selected()
    assert browser.current == tmp_path / "chapters"
    assert browser.chosen is None, "walking into a folder is not a choice"

    browser.tree.selection_set(browser.tree.get_children()[0])
    browser._pick_selected()
    assert browser.chosen == str(tmp_path / "chapters" / "part.mp3")
    assert not browser.top.winfo_exists()


def _nav_button(window: gui.Browser, key: str) -> ttk.Button:
    wanted = window.app.t(key)
    found = [w for w in _walk(window.nav) if isinstance(w, ttk.Button) and w.cget("text") == wanted]
    assert len(found) == 1, f"the list window has {len(found)} {key} buttons"
    return found[0]


def test_the_two_nav_buttons_carry_a_mark_of_their_own(browser: gui.Browser) -> None:
    """The two sit beside a box of typed words, where the words alone say nothing:
    an arrow out of a folder, and a folder with a mark on it."""
    for key, glyph in (("browser_up", "up"), ("browser_new_folder", "newfolder")):
        button = _nav_button(browser, key)
        mark = browser.app._pick_marks[glyph]
        assert button.cget("image") == (str(mark),)
        assert str(button.cget("compound")) == "left", "the mark stands before the words"


def test_the_up_button_walks_back_to_the_folder_above(browser: gui.Browser, tmp_path: Path) -> None:
    browser._show(tmp_path / "chapters")
    browser._up()
    assert browser.current == tmp_path
    assert browser.path.get() == str(tmp_path), "the box follows the list"
    assert _rows(browser) == [
        ("chapters", browser.app.t("kind_folder")),
        ("pack.zip", browser.app.t("kind_file")),
    ]


def test_the_up_button_at_the_top_of_the_machine_stays_there(browser: gui.Browser) -> None:
    """A folder above the root is the root, so the button asks for the same list again
    rather than walking off the end of it."""
    browser._show(Path("/"))
    browser._up()
    assert browser.current == Path("/")
    assert browser.status.cget("text") == ""


def test_the_new_folder_button_makes_the_folder_and_walks_into_it(browser: gui.Browser, tmp_path: Path) -> None:
    button = _nav_button(browser, "browser_new_folder")
    button.invoke()
    assert browser.prompt is not None
    assert browser.prompt_entry.get() == browser.app.t("browser_new_folder"), "the box starts with its own words"

    browser.prompt_entry.delete(0, "end")
    browser.prompt_entry.insert(0, "tonight")
    browser._create_folder()

    assert (tmp_path / "tonight").is_dir()
    assert browser.current == tmp_path / "tonight"
    assert browser.prompt is None, "the box is put away once the folder is made"
    assert _rows(browser) == [], "a folder just made has nothing in it"


def test_pressing_the_new_folder_button_twice_keeps_one_box(browser: gui.Browser) -> None:
    _nav_button(browser, "browser_new_folder").invoke()
    _nav_button(browser, "browser_new_folder").invoke()
    prompts = [w for w in _walk(browser.nav) if isinstance(w, ttk.Entry) and w.master is browser.prompt]
    assert len(prompts) == 1


def test_a_folder_name_already_taken_says_so(browser: gui.Browser, tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir(exist_ok=True)
    browser._new_folder()
    browser.prompt_entry.delete(0, "end")
    browser.prompt_entry.insert(0, "chapters")
    browser._create_folder()

    assert browser.status.cget("text"), "the failure is said in the window"
    assert browser.current == tmp_path, "and the list stays where it was"
    assert browser.prompt_entry.get() == "chapters", "the name stays typed, so another one can be tried"


def test_the_folder_button_hands_back_the_folder_being_shown(app: gui.App, tmp_path: Path) -> None:
    window = gui.Browser(app, title="test", folder=tmp_path, pick="folder")
    try:
        window._accept()
        assert window.chosen == str(tmp_path)
    finally:
        if window.top.winfo_exists():
            window.top.destroy()


@pytest.fixture()
def save_browser(app: gui.App, tmp_path: Path) -> gui.Browser:
    (tmp_path / "pack.plain.pk").write_bytes(b"PK")
    window = gui.Browser(app, title="test", folder=tmp_path, pick="save", name="LHotel-Fantastique-2e710ecb.pk")
    try:
        yield window
    finally:
        if window.top.winfo_exists():
            window.top.destroy()


def test_the_save_window_hands_back_the_name_typed_under_the_folder_it_stands_in(save_browser: gui.Browser, tmp_path: Path) -> None:
    assert save_browser.name_entry.get() == "LHotel-Fantastique-2e710ecb.pk", "the name the card gave starts typed"
    assert save_browser.choose.cget("text") == save_browser.app.t("browser_save")

    save_browser.name_entry.delete(0, "end")
    save_browser.name_entry.insert(0, "Mon hotel")
    save_browser._accept()
    assert save_browser.chosen == str(tmp_path / "Mon hotel")
    assert not save_browser.top.winfo_exists()


def test_an_empty_name_is_refused_where_it_was_typed(save_browser: gui.Browser) -> None:
    save_browser.name_entry.delete(0, "end")
    save_browser._accept()
    assert save_browser.chosen is None, "nothing is written under a name nobody typed"
    assert save_browser.top.winfo_exists()
    assert save_browser.status.cget("text") == save_browser.app.t("browser_name_needed")


def test_a_row_picked_in_the_save_list_lends_its_name(save_browser: gui.Browser) -> None:
    """Walking the list to another folder is how a different save folder is chosen; a file
    on the way is a name worth keeping, not an answer to a window that asked for a name."""
    save_browser.tree.selection_set(save_browser.tree.get_children()[0])
    save_browser._pick_selected()
    assert save_browser.name_entry.get() == "pack.plain.pk"
    assert save_browser.chosen is None, "the name is offered, the window is not closed"


def test_the_save_window_still_walks_the_folder_it_saves_into(save_browser: gui.Browser, tmp_path: Path) -> None:
    (tmp_path / "Stories").mkdir()
    save_browser._show(tmp_path / "Stories")
    save_browser._accept()
    assert save_browser.chosen == str(tmp_path / "Stories" / "LHotel-Fantastique-2e710ecb.pk")


def test_the_last_line_asks_in_the_order_the_work_is_done(app: gui.App) -> None:
    """A look at the story before it is written, the settings, then the button that writes
    it, with the wheel at the line's right end. Whether an old story may be replaced reads
    on the line under, where it takes no room from the rest."""
    app.root.update()
    line = app.save_button.master
    columns = [
        int(w.grid_info()["column"]) for w in (app.test_button, app.options_button, app.save_button)
    ]
    assert columns == sorted(columns), "the line reads in the order the work is asked for"
    assert int(app.progress.grid_info()["column"]) > columns[-1], "the wheel stands at the line's right end"
    assert int(app.force_box.grid_info()["row"]) > int(app.save_button.grid_info()["row"]), (
        "the overwrite reads under the line it belongs to"
    )
    assert line.winfo_rooty() >= app.chapters_card.winfo_rooty() + app.chapters_card.winfo_height(), (
        "the line stands under the cards it follows"
    )


def test_conversion_log_lines_reach_the_window(app: gui.App) -> None:
    handler = gui.attach_log_handler(app)
    try:
        logging.getLogger("daisy2telmi").info("rendering s0")
        app._drain()
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)
    assert "INFO: rendering s0" in app.log_view.get("1.0", "end")


def test_a_round_ends_with_its_errors_written_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """The frame closes a round with the errors it made, and starts the next one empty."""

    def convert_with_trouble(*_args, **_kwargs):
        gui.log.error("could not draw m0.png")
        return 1

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", convert_with_trouble)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._append("ERROR: an older round's trouble")
    try:
        app._start()
        for _ in range(100):
            app._drain()
            if "REPORT:" in app.log_view.get("1.0", "end"):
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    shown = app.log_view.get("1.0", "end")
    assert "an older round's trouble" not in shown
    assert shown.count("ERROR: could not draw m0.png") == 2
    assert "REPORT: failed with exit code 1, 1 error(s)" in shown
    assert len(app.log_view.tag_ranges("error")) == 4, "both copies are drawn as errors"


def test_a_converter_that_crashes_still_closes_its_round(app: gui.App, tmp_path, monkeypatch) -> None:
    """A failure the converter does not name used to die in its thread: the bar kept
    turning and the frame stayed silent. It is written in red like any other error."""

    def crash(*_args, **_kwargs):
        raise TypeError("'int' object is not iterable")

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", crash)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    try:
        app._start()
        for _ in range(100):
            app._drain()
            if "REPORT:" in app.log_view.get("1.0", "end"):
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    shown = app.log_view.get("1.0", "end")
    assert "ERROR: TypeError: 'int' object is not iterable" in shown
    assert "REPORT: failed with exit code 1, 1 error(s)" in shown
    assert app.save_button.instate(["!disabled"]), "the bar stopped turning"


def test_a_clean_round_says_there_was_nothing_to_report(app: gui.App) -> None:
    app._append("INFO: rendering s0")
    app._report(0)
    assert "REPORT: done" in app.log_view.get("1.0", "end")
    assert not app.log_view.tag_ranges("error")


def test_the_journal_is_a_window_of_its_own_behind_a_button(app: gui.App) -> None:
    """The settings window has no room left for a page of log lines: the journal is asked for."""
    head = app._paths_line.master
    assert app.log_button.master in head.grid_slaves(), "its button stands at the top of the window"
    assert not app.log_window.winfo_viewable(), "the log window starts shut"

    app.log_button.invoke()
    app.root.update()
    assert app.log_window.winfo_viewable(), "its button opens it"
    assert app.log_view.master is app.log_window, "the log is not in the settings window"
    assert app.root.tk.call("wm", "protocol", app.log_window), "closing it only hides it"
    assert app.log_view.get("1.0", "end").strip(), "what it wrote before it opened is still there"


def test_the_button_names_the_window_it_opens(app: gui.App) -> None:
    """The button and the window carry the same word, and it says what the window holds:
    a journal of the run. The English one stopped saying just "Log"."""
    assert app.log_button.cget("text") == app.t("log") == app.log_window.title()
    assert i18n.UI["en"]["log"] == "Journal"


def _quiet_run(app: gui.App, tmp_path, monkeypatch) -> None:
    """A Save that reaches no converter at all: the round still opens and closes."""

    def quiet(*_args, **_kwargs):
        return 0

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", quiet)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    try:
        app._start()
        for _ in range(100):
            app._drain()
            if "REPORT:" in app.log_view.get("1.0", "end"):
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)
    return next(line for line in app.log_view.get("1.0", "end").splitlines() if line.startswith("$ "))


def test_the_journal_writes_the_command_that_runs_the_same_conversion(app: gui.App, tmp_path, monkeypatch) -> None:
    """The window's settings are the converter's flags: the line is written so it can be
    typed into a terminal, and a run repeated without the window."""
    app.format_var.set("lunii")
    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert str(tmp_path / "pack.zip") in typed
    assert str(tmp_path / "out") in typed
    assert "--format lunii" in typed
    assert app.log_view.tag_ranges("detail"), "the command is drawn as fine print"


def test_a_cover_the_window_picked_travels_on_the_command_line(app: gui.App, tmp_path, monkeypatch) -> None:
    own = tmp_path / "my cover.jpg"
    own.write_bytes(b"JPG")
    app.cover_var.set(str(own))
    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert f'--cover "{own}"' in typed, "the space is quoted, or the path arrives as two words"


def test_a_cover_the_window_found_is_asked_for_as_a_search(app: gui.App, tmp_path, monkeypatch) -> None:
    """A looked-up cover stands in a folder of its own that goes with the window. The
    command line asks for the same search, not for a file that will not be there."""
    app._cover_dir = tmp_path / "found"
    app._cover_dir.mkdir()
    (app._cover_dir / "cover-1.jpg").write_bytes(b"JPG")
    app.cover_var.set(str(app._cover_dir / "cover-1.jpg"))
    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert "--find-cover" in typed
    assert "cover-1.jpg" not in typed


def test_the_cover_a_pack_carries_is_not_asked_for_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """The Image box holds the story's own cover. The run asks for no cover, which is
    what lets the converter draw each card over the picture that part's card carries."""
    carried = tmp_path / "story" / "cover.png"
    carried.parent.mkdir()
    carried.write_bytes(b"PNG")
    app.cover_var.set(str(carried))
    app._own_cover = carried
    typed = _quiet_run(app, tmp_path, monkeypatch)
    assert "--cover" not in typed


def test_the_last_round_is_written_at_the_bottom_of_the_window(app: gui.App) -> None:
    """Two lines carry the answer, so a run is read without opening the log: how it ended,
    then the first thing that stopped it."""
    app._append("ERROR: no such pack: /tmp/never.zip")
    app._report(1)
    shown = app._report_line.cget("text")
    assert app.t("report_failed").format(errors=1) in shown
    assert "no such pack" in shown, "the second line says what stopped it"
    assert str(app._report_line.cget("foreground")) == gui.ALERT

    app._clear_log()
    app._report(0)
    assert app._report_line.cget("text") == app.t("report_done")
    assert str(app._report_line.cget("foreground")) == gui.INK


def test_an_overwrite_is_answered_by_the_two_lines_that_fix_it(app: gui.App) -> None:
    """The log keeps the folder and both ways out of it. The window's own line says only
    the tick, once, in the language the window is written in."""
    app._append(f"ERROR: {gui.OVERWRITE}: /stories/Rachel holds a story, so nothing was written.")
    app._report(2)
    shown = app._report_line.cget("text")
    assert shown == app.t("report_overwrite")
    assert shown.count("\n") == 1, "two lines, and nothing beside them"
    assert "/stories/Rachel" not in shown, "the folder is the log's to name"
    assert str(app._report_line.cget("foreground")) == gui.ALERT


def test_the_short_report_stands_at_the_bottom_right(app: gui.App) -> None:
    """Under the buttons and their wheel, at their right end: the answer to a run is read
    where the hand that started it is."""
    app._append("ERROR: no such pack: /tmp/never.zip")
    app._report(1)
    app.root.update()
    line, wheel = app._report_line, app.progress
    assert line.master is app._controls, "it stands on the buttons' own line"
    assert line.winfo_rooty() >= wheel.winfo_rooty() + wheel.winfo_height(), "under the buttons"
    assert line.winfo_rootx() + line.winfo_width() >= wheel.winfo_rootx() + wheel.winfo_width(), (
        "at their right end"
    )


def test_the_line_under_the_buttons_names_the_step_being_taken(app: gui.App, tmp_path, monkeypatch) -> None:
    """While a run is going the line beside the wheel holds the last thing the run said,
    so the wheel turning has a word attached to it."""

    def steps(*_args, **_kwargs):
        """A run that takes its time, so the window draws between its steps."""
        gui.log.info("reading the pack")
        time.sleep(0.3)
        gui.log.info("writing part 2 of 6")
        time.sleep(0.3)
        return 0

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", steps)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    seen: list[str] = []
    try:
        app._start()
        for _ in range(100):
            app._drain()
            text = app._report_line.cget("text")
            if text and (not seen or seen[-1] != text):
                seen.append(text)
            if "REPORT:" in app.log_view.get("1.0", "end"):
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    assert "reading the pack" in seen
    assert "writing part 2 of 6" in seen, "the line follows the run, step by step"
    assert not any(line.startswith("$ ") for line in seen), "the command the run was written as is not a step"
    assert app._report_line.cget("text") == app.t("report_done"), "the report takes the line back"


def test_the_step_line_ignores_the_journal_s_own_fine_print(app: gui.App) -> None:
    """One step wide: the command line and ffmpeg's own lines stay in the Journal, and a
    run that has closed writes no more steps."""
    app._running = True
    app._append("$ daisy2telmi /books/pack.zip /out --format telmi", counted=False)
    assert app._report_line.cget("text") == ""
    app._append("DEBUG: ffmpeg -i /books/pack.zip")
    assert app._report_line.cget("text") == "", "fine print is not a step"

    app._append("INFO: writing part 2 of 6")
    assert app._report_line.cget("text") == "writing part 2 of 6"

    app._append("ERROR: ffmpeg failed on part 3")
    assert app._report_line.cget("text") == "ffmpeg failed on part 3"
    assert str(app._report_line.cget("foreground")) == gui.ALERT

    app._running = False
    app._append("INFO: writing part 4 of 6")
    assert app._report_line.cget("text") == "ffmpeg failed on part 3", "a closed run writes no step"


def test_a_missing_pack_is_refused_before_any_work(app: gui.App) -> None:
    app.pack_var.set("/nonexistent/pack.zip")
    app.out_var.set("/tmp/daisy2telmi-never")
    app._start()
    app._drain()
    assert "no such pack" in app.log_view.get("1.0", "end")
    assert not Path("/tmp/daisy2telmi-never").exists()


def test_a_run_with_no_output_folder_picked_writes_into_home(app: gui.App, tmp_path, monkeypatch) -> None:
    """Nothing picked is not an error worth stopping a run for: the home folder takes it."""
    home = tmp_path / "home"
    monkeypatch.setattr(gui.Path, "home", lambda: home)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set("")

    app._start()
    app._drain()

    assert "choose an output folder" not in app.log_view.get("1.0", "end")
    assert app._paths_line.cget("text").endswith("home")


def test_a_missing_cover_is_refused_before_any_work(app: gui.App, tmp_path) -> None:
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.cover_var.set(str(tmp_path / "nope.png"))
    app._start()
    app._drain()
    assert "no such image" in app.log_view.get("1.0", "end")
    assert not (tmp_path / "out").exists()


def test_the_cover_reaches_the_converter(app: gui.App, tmp_path, monkeypatch) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)

    cover = tmp_path / "cover.png"
    cover.write_bytes(b"not really a png")
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.cover_var.set(str(cover))
    app._start()
    app._drain()

    assert seen[0][4] == cover
    app.cover_var.set("")
    seen.clear()
    app._start()
    app._drain()
    assert seen[0][4] is None


def test_a_dropped_path_becomes_the_pack(app: gui.App) -> None:
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")

    class Event:
        data = "{/tmp/some pack.zip}"  # tkdnd braces a path containing spaces

    app._on_drop(Event())
    assert app.pack_var.get() == "/tmp/some pack.zip"


def test_the_window_labels_follow_the_language(app: gui.App) -> None:
    app.language_var.set("fr")
    app._relabel()
    assert app._labels["save"].cget("text") == "Enregistrer le zip"
    assert app._labels["overwrite"].cget("text").startswith("Écraser")


def test_the_options_page_saves_what_it_shows(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    page = gui.Options(app)
    page.language_box.set("fr - Français")
    page.python_box.insert(0, "/opt/python")
    page._close()

    assert app.options["language"] == "fr"
    assert app.options["python"] == "/opt/python"
    saved = (tmp_path / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"language": "fr"' in saved
    assert app._labels["save"].cget("text") == "Enregistrer le zip"


def test_a_language_picked_over_the_machine_s_own_is_kept(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "system_language", lambda: "de")
    page = gui.Options(app)
    page.language_box.set("fr - Français")
    page._close()
    assert app.options["language_chosen"] is True
    assert settings.load()["language"] == "fr"


def test_the_machine_s_own_language_stays_free_to_change(app: gui.App, tmp_path, monkeypatch) -> None:
    """Leaving the language the machine reported is not a choice, so a machine that
    changes its language moves the window with it."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "system_language", lambda: "fr")
    page = gui.Options(app)
    page.language_box.set("fr - Français")
    page._close()
    assert app.options["language_chosen"] is False
    monkeypatch.setattr(settings, "system_language", lambda: "de")
    assert settings.load()["language"] == "de"


def test_closing_the_options_page_leaves_an_untouched_language_free(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    """A window left in English by a run that had not read the machine is not a choice.
    Up to 1.8.4 closing the Options page made it one, because the box disagreed with the
    machine's own language, and the window stayed English for good."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app.options["language"] = "en"
    monkeypatch.setattr(settings, "system_language", lambda: "fr")
    gui.Options(app)._close()

    assert app.options["language_chosen"] is False
    assert settings.load()["language"] == "fr", "and the next launch follows the machine again"


def test_every_option_sits_inside_the_page_frame(app: gui.App) -> None:
    """A box parented to the window instead of its frame is drawn outside the window."""
    options = gui.Options(app)
    assert len(options.top.winfo_children()) == 1, "the window holds one frame"
    pages = [
        (options, "language_box input_box output_box python_box".split()),
        (
            _speech_page(app),
            "engine_box voice_box speed_box expression_box "
            "device_box clip_box read_engine_box read_voice_box read_speed_box read_expression_box "
            "read_device_box read_clip_box".split(),
        ),
    ]
    for page, names in pages:
        inside, pending = set(), [page.grid]
        while pending:
            widget = pending.pop()
            inside.add(widget)
            pending.extend(widget.winfo_children())
        for name in names:
            box = getattr(page, name)
            assert box.master in inside, f"{page.__class__.__name__}.{name}"
        page.grid.destroy()


def test_the_voice_is_asked_beside_the_engine_it_belongs_to(app: gui.App) -> None:
    """The engine the cards speak with and the voice it reads with head the column that
    uses them, inside the Audio card's Advanced fold: the rest of the column configures
    that engine, so it is asked where it is used rather than above the fold."""
    page = app.speech
    app.audio_card.open_body()
    page.advanced.open_body()
    app.root.update()
    inside = set(_walk(app.audio_card))
    assert page.engine_box.master in inside and page.voice_box.master in inside
    assert page.voice_box.grid_info()["row"] == page.engine_box.grid_info()["row"] + 1
    assert page.cards_column is page.engine_box.master, "the engine heads the cards' column"
    assert app.t("speech_label") != app.t("opt_voice"), "the engine is not named after its voice"


def test_the_engine_folds_away_with_the_chapter_card_column(app: gui.App) -> None:
    """Only what a card says out loud stays in sight with the Audio card shut: the engine
    and the voice it reads with fold with the column they configure, and the line saying
    this book's language has no voice is read without opening anything."""
    head = app.audio_card.head
    assert app.announce_box.master is head and app.seconds_line.master is head
    assert app.voice_warning.master is head, "the missing voice is said where the card is shut"
    inside = _walk(app.speech.advanced.body)
    assert app.speech.cards_column in inside, "the column folds under the Advanced card"
    for box in (app.speech.engine_box, app.speech.voice_box):
        assert box in inside, f"{box.__class__.__name__} stays above the fold"
        assert box.master not in _walk(head), "it is not asked on the line that never folds"


def test_the_voice_is_a_voice_of_the_books_own_language(app: gui.App, tmp_path, monkeypatch) -> None:
    """A voice belongs to a language. The box starts at one of the language the book is read
    in, keeps no voice left over from another book, and says in red beside itself when the
    machine has none of that language."""
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)
    (tmp_path / "en_US-lessac-medium.onnx").write_bytes(b"")
    app.options["tts"] = "piper"
    app.options["language"] = "fr"
    app.options["voice"] = "en_US-lessac-medium"
    page = _speech_page(app)
    assert page.voice_box.get() == app.t("voice_default"), "the other language's voice is not kept"
    assert app.voice_warning.cget("text") == app.t("voice_missing").format(language="Français")

    (tmp_path / "fr_FR-simon-medium.onnx").write_bytes(b"")
    page._show_engine()
    assert page.voice_box.get() == "fr_FR-simon-medium"
    assert app.voice_warning.cget("text") == ""
    page._close()
    assert app.options["voice"] == "fr_FR-simon-medium"


def test_a_run_that_would_lose_its_voice_is_asked_first(app: gui.App, tmp_path, monkeypatch) -> None:
    """`auto` reads the cards with Piper when a Piper voice for the book's language is on
    the machine, and with the machine's plain voice when it is not. That second answer is
    asked for before the run, not reported after it: the story is the thing being written,
    and a voice is a download the window can still get."""
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)
    asked: list[tuple[str, str]] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda *answer: asked.append(answer) or False)
    app.options["tts"] = "auto"
    app.options["speech_language"] = "fr"

    assert app._voice_choice() is False
    assert asked == [(app.t("speech_title"), app.t("voice_needed").format(language="Français"))]
    assert app.t("voice_stopped").format(language="Français") in app.log_view.get("1.0", "end")

    asked.clear()
    (tmp_path / "fr_FR-upmc-medium.onnx").write_bytes(b"")
    assert app._voice_choice() is True
    assert asked == [], "a voice for this language is nothing to ask about"

    asked.clear()
    tmp_path.joinpath("fr_FR-upmc-medium.onnx").unlink()
    app.options["tts"] = "espeak"
    assert app._voice_choice() is True and asked == [], "an engine chosen by name is used as chosen"
    app.options["tts"] = "auto"
    app.options["announce"] = "off"
    assert app._voice_choice() is True and asked == [], "a card that says nothing needs no voice"


def test_the_audio_page_asks_for_the_engine_it_configures(app: gui.App) -> None:
    """The engine box starts on the engine the options hold, and the choice is read back
    from the box that heads the column it configures."""
    page = _speech_page(app, "auto")
    assert page.engine_box.get() == app.t("engine_auto")

    page.engine_box.set(app.engine_name("espeak"))
    page._choose_engine()
    assert app.options["tts"] == "espeak"
    page.grid.destroy()


def test_the_speech_page_saves_the_device_and_the_speed(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    page = _speech_page(app, "chatterbox")
    page.device_box.set("mps")
    page.speed_box.set(app.t("speed_fast"))
    page.clip_box.insert(0, "/tmp/voice.wav")
    page._close()

    assert app.options["tts"] == "chatterbox", "the page configures the engine, it does not change it"
    assert app.options["device"] == "mps"
    assert app.options["speed"] == "fast"
    assert app.options["clip"] == "/tmp/voice.wav"
    saved = (tmp_path / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"device": "mps"' in saved
    assert '"speed": "fast"' in saved


def test_the_window_starts_on_the_book_s_own_language(app: gui.App) -> None:
    assert app.story_language_box.get() == app.t("speech_auto")
    app._choose_story_language()
    assert app.options["speech_language"] is None
    assert app.announce().auto_language is True


def test_the_auto_line_names_the_language_the_pack_was_read_as(app: gui.App) -> None:
    """Auto is not left to be guessed at: it says which language it found."""
    app._took_pack(app._cover_job, 3, "Chapitre 1", "fr")
    assert app.story_language_box.get() == f"{app.t('speech_auto')} — Français"

    app._find_cover()
    assert app.story_language_box.get() == app.t("speech_auto")


def test_the_card_s_words_and_voices_are_rewritten_by_each_pack(app: gui.App) -> None:
    """The card's first line and the voice cards are drawn from the last book read, so a
    new book has to be written over them as soon as it is read."""
    app._took_pack(app._cover_job, 3, "第一", "zh")

    assert app.card_word() == gui.LANGUAGES["zh"].card
    assert app.card_text_box.cget("values")[0] == f"{gui.LANGUAGES['zh'].card.upper()} 1"
    assert app.speech.language().code == "zh"
    assert app.speech.try_box.get() == gui.LANGUAGES["zh"].chapter.format(n=1)
    assert app.speech.read_try_box.get() == gui.LANGUAGES["zh"].chapter.format(n=1)

    app._took_pack(app._cover_job, 3, "Chapitre 1", "fr")
    assert app.card_text_box.cget("values")[0] == f"{gui.LANGUAGES['fr'].card.upper()} 1"
    assert app.speech.try_box.get() == gui.LANGUAGES["fr"].chapter.format(n=1)


def test_a_typed_try_sample_survives_the_next_pack(app: gui.App) -> None:
    app.speech.try_box.delete(0, "end")
    app.speech.try_box.insert(0, "mon texte")

    app._took_pack(app._cover_job, 3, "Chapitre 1", "fr")

    assert app.speech.try_box.get() == "mon texte"
    assert app.speech.read_try_box.get() == gui.LANGUAGES["fr"].chapter.format(n=1)


def test_the_window_pins_a_language_over_the_book(app: gui.App, tmp_path) -> None:
    app.story_language_box.set("tr - Türkçe")
    app._choose_story_language()

    assert app.options["speech_language"] == "tr"
    assert app.announce().language == "tr"
    assert app.announce().auto_language is False
    saved = (tmp_path / "config" / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"speech_language": "tr"' in saved

    app.story_language_box.set(app.t("speech_auto"))
    app._choose_story_language()
    assert app.options["speech_language"] is None


def test_a_new_book_is_read_in_its_own_language(app: gui.App, tmp_path) -> None:
    """A language set for one book is not carried into the next one."""
    app.story_language_box.set("zh - 中文")
    app._choose_story_language()
    assert app.options["speech_language"] == "zh"

    app.pack_var.set(str(tmp_path / "wesh-la-fee.zip"))
    app._find_cover()
    assert app.options["speech_language"] is None
    assert app.story_language_box.get() == app.t("speech_auto")


def test_the_options_page_holds_the_folder_the_file_lists_open_in(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    packs = tmp_path / "packs"
    packs.mkdir()
    page = gui.Options(app)
    page.input_box.insert(0, str(packs))
    page._close()

    assert app.options["input_dir"] == str(packs)
    assert app._start_dir() == str(packs)


def test_a_folder_typed_in_the_options_page_moves_the_window_at_once(app: gui.App, tmp_path) -> None:
    """The window works on the folders this page names, so a folder typed here had to be
    closed over - and the app restarted - before the window used it."""
    packs = tmp_path / "packs"
    packs.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    page = gui.Options(app)
    _probed(page)

    page.input_box.focus_set()
    app.root.update()
    page.input_box.insert(0, str(packs))
    page.input_box.event_generate("<Return>")
    app.root.update()
    assert app.options["input_dir"] == str(packs), "the page is still open and the window knows"
    assert app._start_dir() == str(packs), "and the next file list opens there"

    page.output_box.focus_set()
    app.root.update()
    page.output_box.insert(0, str(out))
    page.output_box.event_generate("<Return>")
    app.root.update()
    assert app.options["output_dir"] == str(out)
    assert app._out_dir() == out
    assert app.out_var.get() == str(out)
    assert app._paths_line.cget("text").endswith("out"), "the line under the buttons says it too"
    assert settings.load()["output_dir"] == str(out)
    page.top.destroy()


def test_a_folder_picked_from_the_box_applies_without_closing_the_page(app: gui.App, tmp_path) -> None:
    new = tmp_path / "new"
    new.mkdir()
    old = tmp_path / "old"
    old.mkdir()
    app.options["output_dir"] = str(new)
    page = gui.Options(app)
    _probed(page)

    page.output_box.set(str(old))
    page.output_box.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert app.options["output_dir"] == str(old)
    assert app.out_var.get() == str(old)
    page.top.destroy()


def test_a_folder_left_with_the_box_applies_when_the_page_closes(app: gui.App, tmp_path) -> None:
    """A folder typed into a box and never left: the box never answered, so the page
    answers for it as it goes."""
    out = tmp_path / "out"
    out.mkdir()
    page = gui.Options(app)
    _probed(page)
    page.output_box.insert(0, str(out))
    page._close()
    assert app._out_dir() == out


def test_the_folder_boxes_offer_the_folders_they_held_before(app: gui.App, tmp_path) -> None:
    packs = tmp_path / "packs"
    packs.mkdir()
    books = tmp_path / "books"
    books.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    page = gui.Options(app)
    _probed(page)
    page.input_box.focus_set()
    app.root.update()
    for folder in (books, packs):
        page.input_box.delete(0, "end")
        page.input_box.insert(0, str(folder))
        page.input_box.event_generate("<Return>")
        app.root.update()
    page.output_box.focus_set()
    app.root.update()
    page.output_box.insert(0, str(out))
    page.output_box.event_generate("<Return>")
    app.root.update()
    page._close()

    again = gui.Options(app)
    _probed(again)
    assert list(again.input_box["values"]) == [str(packs), str(books)], "most recent first"
    assert list(again.output_box["values"]) == [str(out)], "the packs folder is no output folder"
    again.top.destroy()


def test_a_folder_worked_in_from_a_file_list_is_offered_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """The folder a file list was left in is where the user was working, so the box
    should be able to put the window there without the list being opened again."""
    packs = tmp_path / "packs"
    packs.mkdir()

    class List:
        def __init__(self, _app: gui.App, **_kwargs) -> None:
            self.current = packs

        def run(self) -> str:
            return str(packs)

    monkeypatch.setattr(gui, "Browser", List)
    monkeypatch.setattr(app, "_open_pack", lambda *_args: None)
    app._pick_pack_file()

    page = gui.Options(app)
    _probed(page)
    assert list(page.input_box["values"]) == [str(packs)]
    assert list(page.output_box["values"]) == [], "a pack folder is no output folder"
    page.top.destroy()


def test_the_options_window_s_own_close_button_applies_the_page(app: gui.App, tmp_path) -> None:
    """Tk's answer to a window's own button is to throw the window away, and everything
    typed in a box that had not been applied yet went with it."""
    packs = tmp_path / "packs"
    packs.mkdir()
    page = gui.Options(app)
    _probed(page)
    script = page.top.protocol("WM_DELETE_WINDOW")
    assert script, "the window's own button is answered"
    page.input_box.insert(0, str(packs))
    page.top.tk.eval(script)  # what that button runs
    assert app.options["input_dir"] == str(packs)
    assert not page.top.winfo_exists(), "and the window is gone, as the button means it to be"


def test_the_options_page_never_opens_past_the_screen(app: gui.App) -> None:
    """The page asks for more than a laptop screen is tall, and Tk cuts whatever hangs
    past the bottom of a window: its last row was off-screen and could not be reached."""
    page = gui.Options(app)
    _probed(page)
    _sized(page)
    room = page.top.winfo_screenheight() - 2 * gui.WINDOW_MARGIN
    assert page.top.winfo_height() <= room, "the window opens no taller than the screen"
    page.page_canvas.yview_moveto(1.0)
    app.root.update()
    edge = page.top.winfo_rooty() + page.top.winfo_height()
    assert page.close_button.winfo_rooty() >= page.top.winfo_rooty()
    assert page.close_button.winfo_rooty() + page.close_button.winfo_height() <= edge, "its last row is reached"
    page.top.destroy()


def test_the_options_page_reaches_its_last_row_with_the_wheel(app: gui.App) -> None:
    """A window shorter than the page has to reach the rest of it, the way the main
    window does: a bar at its edge and a notch anywhere on it."""
    page = gui.Options(app)
    _probed(page)
    _sized(page)
    page.top.geometry(f"{page.top.winfo_width()}x300")
    app.root.update()
    assert page.page_bar.winfo_manager() == "grid", "the bar stands when the page does not fit"
    assert page.page_canvas.yview()[1] < 1.0, "the short window has something below its edge"
    page.input_box.event_generate("<Button-5>", x=4, y=4)
    app.root.update()
    assert page.page_canvas.yview()[0] > 0.0, "a notch on a box moved the page"
    page.top.destroy()


def test_the_folders_hint_wraps_like_the_hints_beside_it(app: gui.App) -> None:
    """One hint label in the folders frame was left unwrapped, and the frame, the page and
    the window all took its width: the page asked for 798 px against a 1024 px screen."""
    page = gui.Options(app)
    _probed(page)
    assert page.folders_hint.cget("wraplength") == 380, "the same wrap as the three hints above it"
    # Tk runs a wrapped line a few px past the wrap it was given: the cover hint above
    # already asks for 384 against its own 380. Left unwrapped, this one made the frame
    # it sits in 774 px wide.
    assert page.folders_hint.winfo_reqwidth() <= 388
    page.top.destroy()


def _sized(page: gui.Settings) -> None:
    """Let the page size its own window: that happens a beat after its rows are laid out."""
    for _ in range(20):
        page.grid.update()
        time.sleep(0.01)


def test_a_file_list_opens_in_the_folder_named_in_the_options(app: gui.App, tmp_path) -> None:
    named = tmp_path / "packs"
    named.mkdir()
    app.options["input_dir"] = str(named)
    assert app._start_dir() == str(named)
    # The folder a file list was left in still wins, because the user was just there.
    app.options["last_dir"] = str(tmp_path)
    assert app._start_dir() == str(tmp_path)


def test_a_pack_opens_where_the_last_file_list_ended(app: gui.App, tmp_path, monkeypatch) -> None:
    """The folder named in the options is where the first list opens. Once a list has been
    used, every one opens where it last ended - the list that opens a pack included."""
    stories = tmp_path / "stories"
    stories.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    app.options["input_dir"] = str(stories)
    assert app._start_dir() == str(stories), "nothing has been opened yet, so the named folder starts it"

    app.options["last_dir"] = str(elsewhere)
    assert app._start_dir() == str(elsewhere), "after a list, the next one opens where that one ended"

    seen: list[Path] = []

    class _List:
        def __init__(self, _app: gui.App, *, folder: Path, **_kwargs) -> None:
            seen.append(folder)
            self.current = folder

        def run(self) -> str:
            return ""

    monkeypatch.setattr(gui, "Browser", _List)
    app._pick_pack_file()
    assert seen == [elsewhere], "opening a pack is a file list like every other one"


def test_the_options_page_asks_for_the_folder_it_does_not_have(app: gui.App, tmp_path) -> None:
    """An empty box is a question, so the page asks it instead of describing what it
    does with an empty one."""
    quiet = gui.Options(app)
    try:
        assert quiet.folders_hint.cget("text") == app.t("opt_input_unset")
    finally:
        quiet.top.destroy()

    app.options["input_dir"] = str(tmp_path)
    named = gui.Options(app)
    try:
        assert named.folders_hint.cget("text") == app.t("opt_input_hint")
    finally:
        named.top.destroy()


def test_the_window_names_the_folder_it_would_write_into(app: gui.App, tmp_path) -> None:
    """Nothing was picked, so the line under the buttons says where the story would go."""
    app.options["output_dir"] = str(tmp_path / "stories")
    reopened = gui.App(gui.make_root(), options=app.options)
    try:
        assert reopened._paths_line.cget("text").endswith("stories")
    finally:
        reopened.root.destroy()


def test_a_story_folder_that_will_not_be_given_up_says_so(app: gui.App, tmp_path, monkeypatch) -> None:
    """The reuse path copies the tested story straight into the output folder: a folder
    the machine holds is an overwrite that failed, and the window has to say it."""
    story = tmp_path / "story"
    story.mkdir()
    (story / "title.mp3").write_bytes(b"\xff\xfb")
    app._test_folder = story

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(tmp_path / "story" / "title.mp3"))

    monkeypatch.setattr(gui.shutil, "copy2", refuse)
    assert app._copy_tested(tmp_path / "out") is False
    line = app.log_view.get("1.0", "end")
    assert "Permission denied" in line
    assert "could not be overwritten" in line, "the failure is named as an overwrite"


def _settled(app: gui.App, button: ttk.Button) -> None:
    """A background job hands its button back through the page's queue."""
    for _ in range(300):
        app.root.update()
        if button.instate(["!disabled"]):
            return
        time.sleep(0.01)
    pytest.fail("the job never reported back")


def _probed(page: gui.Settings) -> None:
    """The page asks its engine off its own thread: wait for the newest answer."""
    for _ in range(300):
        page.grid.update()
        if page._answered == page._probe:
            return
        time.sleep(0.01)
    pytest.fail("the engine never answered")


def _speech_page(app: gui.App, engine: str | None = None) -> gui.Speech:
    """A speech panel of its own, so a test can name an engine without moving the
    window's own box: the engine box is built with the page, from the options it starts on.

    Its Advanced frame is taken back out of the window's card list, or a later language
    change would relabel widgets this test has already destroyed.
    """
    if engine is not None:
        app.options["tts"] = engine
    page = gui.Speech(app, app.audio_card.body)
    app.cards.remove(page.advanced)
    return page


def test_the_window_lists_the_engines_without_asking_which_are_installed(app: gui.App, monkeypatch) -> None:
    """The engine box shows names; asking costs a Python per candidate interpreter."""
    asked: list[str] = []
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: asked.append(name) or False)

    keys = gui.engine_keys()
    assert keys[0] == "auto" and keys[-1] == "off"
    assert gui.tts.CHATTERBOX in keys
    assert asked == []


def test_the_speech_page_asks_its_engine_off_the_window_thread(app: gui.App, monkeypatch) -> None:
    """Asked on the window's own thread, the page sits frozen until every answer is in."""
    threads: list[str] = []

    def slow(engine, language, any_language=False) -> list[str]:
        threads.append(threading.current_thread().name)
        return []

    monkeypatch.setattr(gui.tts, "voices", slow)
    app.options["tts"] = "chatterbox"
    page = _speech_page(app)
    _probed(page)

    assert threads, "the page did ask its engine"
    assert threading.main_thread().name not in threads, "the window kept moving while it asked"
    page.grid.destroy()


def _settled_window(app: gui.App, wanted, what: str) -> None:
    """The window drains its queue on its own timer: wait for the answer it is for."""
    for _ in range(300):
        app.root.update()
        if wanted():
            return
        time.sleep(0.01)
    pytest.fail(what)


def test_the_options_page_says_what_the_python_field_is_for(app: gui.App, monkeypatch) -> None:
    """The box is not a bare "Python": it is the one the speech engines are built in,
    and leaving it alone is the normal way."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: True)
    page = gui.Options(app)
    _probed(page)
    words = [w.cget("text") for w in _walk(page.top) if isinstance(w, ttk.Label)]
    assert app.t("opt_python") in words, "the field says what it holds"
    assert app.t("speech_hint") in words, "and the page says what leaving it empty does"
    page.top.destroy()


def test_the_options_page_can_install_each_engine(app: gui.App, monkeypatch) -> None:
    """A machine can be given the voice it wants before a story is opened."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    app.options["tts"] = "piper"
    page = gui.Options(app)
    _probed(page)
    buttons = [w.cget("text") for w in _walk(page.top) if isinstance(w, ttk.Button)]
    for engine in ("Piper", "Coqui TTS", "Chatterbox"):
        assert app.t("speech_install").format(engine=engine) in buttons
    assert page.engine_state.cget("text") == app.t("speech_missing").format(engine="Piper")
    page.top.destroy()


def test_an_engine_the_machine_already_has_is_marked_installed(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: name == gui.tts.CHATTERBOX)
    app.options["tts"] = "piper"
    page = gui.Options(app)
    _probed(page)
    buttons = [w.cget("text") for w in _walk(page.top) if isinstance(w, ttk.Button)]
    assert app.t("speech_installed").format(engine="Chatterbox") in buttons
    assert app.t("speech_install").format(engine="Chatterbox") not in buttons
    page.top.destroy()


def test_the_options_page_names_the_version_of_each_installed_engine(app: gui.App, monkeypatch) -> None:
    """An engine that is there has to say which version of it is."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: name in (gui.tts.PIPER, gui.tts.COQUI))
    monkeypatch.setattr(
        gui.tts, "package_version", lambda name, python=None: "1.4.2" if name == gui.tts.PIPER else None
    )
    # Coqui came from the machine, so the page has only what the app wrote when it
    # installed it; Piper answers with the version its Python holds.
    app.options["tts_versions"] = {"coqui": "2.7.7"}
    app.options["tts"] = "piper"
    page = gui.Options(app)
    _probed(page)
    buttons = [w.cget("text") for w in _walk(page.top) if isinstance(w, ttk.Button)]
    assert app.t("speech_installed").format(engine="Piper 1.4.2") in buttons
    assert app.t("speech_installed").format(engine="Coqui TTS 2.7.7") in buttons
    assert app.t("speech_installed").format(engine="Chatterbox") not in buttons, "nothing to mark for a missing engine"
    assert page.engine_state.cget("text") == app.t("speech_found").format(engine="Piper 1.4.2")
    page.top.destroy()


def test_an_install_records_the_version_of_the_engine_it_installed(app: gui.App, monkeypatch) -> None:
    saved: list[dict] = []
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "install_engine", lambda engine, python=None, lang=None: "/opt/venv/bin/python")
    monkeypatch.setattr(gui.tts, "package_version", lambda name, python=None: "1.4.2")
    monkeypatch.setattr(gui.settings, "save", lambda options: saved.append(dict(options)))
    app.options["python"] = None
    app._install_answers(gui.tts.PIPER, "fr", "installing piper")
    assert app.options["python"] is None, "the environment the app built is not written into the Python option"
    assert app.options["tts_versions"] == {"piper": "1.4.2"}
    assert saved and saved[-1]["tts_versions"] == {"piper": "1.4.2"}, "the version is written to the settings file"


def test_the_options_page_installs_the_engine_its_button_names(app: gui.App, monkeypatch) -> None:
    installed: list[str] = []
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(
        gui.tts, "install_engine",
        lambda engine, python=None, lang=None: installed.append(engine) or "/opt/venv/bin/python",
    )
    app.options["tts"] = "auto"
    app.options["python"] = None
    page = gui.Options(app)
    _probed(page)
    page.install_buttons[gui.tts.CHATTERBOX].invoke()

    for _ in range(300):
        page.grid.update()
        if installed:
            break
        time.sleep(0.01)
    assert installed == [gui.tts.CHATTERBOX]
    assert page.python_box.get() == "", "the box keeps the person's own answer: an environment the app built is not one"
    page.top.destroy()


def test_the_options_page_does_not_offer_its_own_environment_as_a_python(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    """A path an older version wrote into the Python option is one of the app's own
    environments. It is no base for the next install, and leaving it in the box asks the
    cover tools to be built from a voice's environment."""
    monkeypatch.setattr(gui.settings, "data_dir", lambda: tmp_path)
    app.options["python"] = str(gui.settings.cover_env() / "bin/python")
    page = gui.Options(app)
    _probed(page)
    assert page.python_box.get() == "", "the app's own environment is not shown as a Python to build with"
    page.top.destroy()


def test_the_options_page_has_nothing_to_install_for_a_system_engine(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    app.options["tts"] = "espeak"
    page = gui.Options(app)
    _probed(page)
    assert page.engine_state.cget("text") == app.t("speech_builtin")
    page.top.destroy()


def test_an_engine_with_no_python_on_the_machine_says_where_to_get_one(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "has_python", lambda python=None: False)
    app.options["tts"] = "piper"
    page = gui.Options(app)
    _probed(page)
    assert page.engine_state.cget("text") == app.t("speech_no_python")
    assert page.python_button.winfo_viewable(), "the page offers the way to get one"
    page.top.destroy()


def test_a_machine_with_a_python_keeps_the_get_python_button_out(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "has_python", lambda python=None: True)
    app.options["tts"] = "piper"
    page = gui.Options(app)
    _probed(page)
    assert page.engine_state.cget("text") == app.t("speech_missing").format(engine="Piper")
    assert not page.python_button.winfo_viewable()
    page.top.destroy()


def test_a_cover_page_whose_probe_dies_still_answers(app: gui.App, monkeypatch) -> None:
    """A probe thread that dies with the event unposted leaves the page silent and
    the Install button disabled: the answer has to come back even when asking fails."""

    def fail(python=None):
        raise OSError(2, "No such file or directory", "/usr/bin/python3")

    monkeypatch.setattr(gui.ombres, "status", fail)
    page = gui.Options(app)
    for _ in range(300):
        page.grid.update()
        if page.cover_state.cget("text"):
            break
        time.sleep(0.01)
    else:
        pytest.fail("the cover page never answered")
    assert page.cover_button.cget("state") == "!disabled"
    page.top.destroy()


def test_a_cover_install_that_dies_says_why_and_gives_the_button_back(app: gui.App, monkeypatch) -> None:
    def fail(python=None):
        raise RuntimeError("the cover models cannot be fetched")

    monkeypatch.setattr(gui.ombres, "available", lambda: False)
    monkeypatch.setattr(gui.ombres, "install", fail)
    monkeypatch.setattr(gui.ombres, "status", lambda python=None: (False, None, True))
    page = gui.Options(app)
    page._cover_install(app.t("cover_installing"), None)
    for _ in range(300):
        page.grid.update()
        app._drain()
        if page.cover_state.cget("text"):
            break
        time.sleep(0.01)
    else:
        pytest.fail("the install never reported back")
    assert "cannot be fetched" in app.log_view.get("1.0", "end")
    assert page.cover_button.cget("state") == "!disabled"
    page.top.destroy()


def test_an_auto_cover_that_dies_gives_the_button_back_and_says_why(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    source, dest = tmp_path / "source.png", tmp_path / "ombres.png"
    monkeypatch.setattr(gui.ombres, "available", lambda: True)

    def fail(source, dest, values=None):
        raise RuntimeError("the cover models cannot start")

    monkeypatch.setattr(gui.ombres, "make_cover", fail)
    app._covers = {0: str(tmp_path / "first-ombres.png")}
    app._variant = 1
    app._ai_running = True
    app._show_cover_steps()
    handler = gui.attach_log_handler(app)
    try:
        app._ai_answers(source, dest, app.t("cover_installing"), {})
        app._drain()
        assert app.ai_cover_button.instate(["!disabled"]), "the button comes back"
        assert "cannot start" in app.log_view.get("1.0", "end"), "and the journal says why"
        assert app.cover_back_button.instate(["!disabled"]), "a cover drawn before the failure is kept"
    finally:
        gui.log.removeHandler(handler)


def test_the_next_cover_asks_for_a_different_one_and_keeps_the_ones_already_drawn(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """The models answer one picture the same way every time, so a second cover comes
    from a different set of values. Each answer is kept, so the best-looking one is
    chosen between covers already seen rather than by asking again and losing the first.
    """
    source = tmp_path / "cover.png"
    source.write_bytes(b"not really a png")
    asked: list[dict] = []

    def draw(variant: int, values: dict | None = None) -> None:
        asked.append(app.cover_params(values))
        app._variant = variant
        app._took_ai_cover(str(ombres.drawn(source, variant)))

    monkeypatch.setattr(app, "_draw_cover", draw)
    base = app.cover_params()
    app.cover_var.set(str(source))
    app._ai_cover()

    assert asked == [base], "the first cover is drawn with the values as they stand"
    assert app.cover_next_button.instate(["!disabled"]), "there is a second cover to try"
    assert app.cover_back_button.instate(["disabled"]), "and nothing behind the first one"

    app._cover_step(1)
    assert len(asked) == 2, "the second try asks the pipeline something different"
    assert asked[1] == {**base, "paint_blend": 0.45}
    assert app.cover_var.get().endswith(f"cover{ombres.SUFFIX}2.png")
    assert app.cover_back_button.instate(["!disabled"]), "the first cover is still there to go back to"

    app._cover_step(-1)
    assert len(asked) == 2, "stepping back onto a cover already drawn asks the models nothing"
    assert app.cover_var.get().endswith(f"cover{ombres.SUFFIX}.png")

    for _ in range(len(ombres.variants()) - 1):
        app._cover_step(1)
    assert app.cover_next_button.instate(["disabled"]), "there is nothing past the last try"


def test_a_cover_chosen_in_the_users_place_starts_a_new_chain_of_tries(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """A cover the models drew fills the Image box; a cover the user picks does not
    belong to the chain, so the tries start over from it."""
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    drawn: list[Path] = []

    def draw(variant: int, values: dict | None = None) -> None:
        drawn.append(ombres.drawn(app._cover_from, variant))
        app._variant = variant
        app._took_ai_cover(str(drawn[-1]))

    monkeypatch.setattr(app, "_draw_cover", draw)
    app.cover_var.set(str(first))
    app._ai_cover()
    app._cover_step(1)
    assert app._cover_from == first, "both tries were drawn from the same picture"

    app.cover_var.set(str(second))
    assert app._covers == {}, "the new cover has no tries of its own yet"
    app._ai_cover()
    assert app._cover_from == second, "and the next one is drawn from it"
    assert app._variant == 0, "back at the first try"


def test_keeping_the_packs_cover_shuts_the_covers_to_choose_from(app: gui.App) -> None:
    """The two step buttons belong to the row that redraws the cover: a pack whose own
    cover is kept as it is has nothing redrawn, so nothing to step over."""
    app._covers = {0: "/x/cover-ombres.png", 1: "/x/cover-ombres2.png"}
    app._variant = 1

    app.cover_original_var.set(True)
    app._show_crop_knobs()
    assert app.cover_back_button.instate(["disabled"]), "the row is shut, these with it"
    assert app.cover_next_button.instate(["disabled"])

    app.cover_original_var.set(False)
    app._show_crop_knobs()
    assert app.cover_back_button.instate(["!disabled"]), "the covers drawn from the crop are there again"
    assert app.cover_next_button.instate(["!disabled"])


def test_a_step_taken_while_a_cover_is_being_drawn_leaves_the_try_where_it_is(app: gui.App) -> None:
    """The cover on its way belongs to the try that asked for it. A step taken before it
    lands would file it under the try the click named, and the answer would be lost."""
    app._ai_running = True
    app._covers = {0: "/x/cover-ombres.png"}
    app._variant = 0
    app._show_cover_steps()

    app._cover_step(1)

    assert app._variant == 0, "the try does not move until a cover is drawn from it"
    assert app._covers == {0: "/x/cover-ombres.png"}, "and nothing is filed under the try it moved to"
    assert app.cover_next_button.instate(["disabled"]), "the step is not offered while a cover is on its way"
    assert app.cover_back_button.instate(["disabled"]), "nor the step back"


def test_picking_an_engine_the_machine_lacks_asks_to_install_it(app: gui.App, monkeypatch) -> None:
    installed: list[tuple[str, str | None, str]] = []
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(
        gui.tts,
        "install_engine",
        lambda engine, python=None, lang=None: installed.append((engine, python, lang)) or "/opt/venv/bin/python",
    )
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, text: asked.append(text) or True)
    app.options["tts"] = "auto"
    app.options["python"] = "/opt/python"
    app.speech.engine_box.set(app.engine_name(gui.tts.PIPER))
    app.speech._choose_engine()

    _settled_window(app, lambda: asked, "the window never asked about the engine")
    assert gui.tts.LABELS[gui.tts.PIPER] in asked[0]
    _settled_window(app, lambda: installed, "the install never ran")
    assert installed[0][:2] == ("piper", "/opt/python")
    assert installed[0][2], "the language in use is named, so its voice downloads first"


def test_an_install_leaves_the_python_option_to_the_person(app: gui.App, monkeypatch) -> None:
    """The interpreter an install built is not written into the Python option. That value
    is the base of every environment the app builds - the cover tools' among them - and
    an environment the app made for one voice is not a base for another."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "install_engine", lambda engine, python=None, lang=None: "/opt/venv/bin/python")
    monkeypatch.setattr(gui.tts, "package_version", lambda name, python=None: "1.4.2")
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, text: True)
    app.options["tts"] = "auto"
    app.options["python"] = None
    app.speech.engine_box.set(app.engine_name(gui.tts.PIPER))
    app.speech._choose_engine()

    _settled_window(app, lambda: app.options.get("tts_versions"), "the install never reported anything")
    assert app.options["python"] is None, "the app's own environment is not recorded as a base"


def test_declining_the_install_leaves_the_engine_chosen(app: gui.App, monkeypatch) -> None:
    installed: list = []
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "install_engine", lambda *args, **kwargs: installed.append(args))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, text: False)
    app.options["tts"] = "auto"
    app.speech.engine_box.set(app.engine_name(gui.tts.CHATTERBOX))
    app.speech._choose_engine()

    _settled_window(app, lambda: "not installed" in app.log_view.get("1.0", "end"), "the window said nothing")
    assert app.options["tts"] == gui.tts.CHATTERBOX
    assert installed == []


def test_a_failing_install_is_reported(app: gui.App, monkeypatch, caplog) -> None:
    def refuse(engine, python=None, lang=None):
        raise gui.tts.TtsError("no network")

    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)
    monkeypatch.setattr(gui.tts, "install_engine", refuse)
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, text: True)
    app.options["tts"] = "auto"
    app.speech.engine_box.set(app.engine_name(gui.tts.COQUI))
    app.speech._choose_engine()

    for _ in range(300):
        app.root.update()
        if "no network" in caplog.text:
            return
        time.sleep(0.01)
    pytest.fail("the failed install was never reported")


def test_the_speech_page_names_the_engine_it_configures_and_offers_no_other(app: gui.App) -> None:
    """The engine the cards speak with heads the column that configures it, and the panel
    holds no selector besides the ones it answers for. The reading column names the engine
    the book's own text gets, which is the only other one asked here."""
    page = _speech_page(app, gui.tts.CHATTERBOX)
    _probed(page)
    own = {
        box
        for box in (
            page.engine_box, page.voice_box, page.speed_box, page.expression_box, page.device_box,
            page.clip_box, page.download_box, page.read_engine_box, page.read_voice_box,
            page.read_speed_box, page.read_expression_box, page.read_device_box, page.read_clip_box,
        )
    }
    for box in _walk(page.grid):
        if isinstance(box, ttk.Combobox):
            assert box in own, "the panel holds a selector of its own"
    assert page.engine_box.master is page.cards_column, "the engine heads the cards' column"
    assert page.engine_box.grid_info()["row"] < page.speed_box.grid_info()["row"]
    page.grid.destroy()


def test_the_get_python_button_opens_the_downloads_page(app: gui.App, monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(gui, "open_url", opened.append)
    app.options["tts"] = "piper"
    page = gui.Options(app)
    page._get_python()
    assert opened == [gui.PYTHON_URL]
    page.top.destroy()


def test_an_engine_that_is_not_installed_is_offered_before_the_cards_are_made(
    app: gui.App, monkeypatch
) -> None:
    """The neural engines are not inside the app: the user says whether one may be
    downloaded, and Cancel takes the machine's own voice."""
    app.options["tts"] = "chatterbox"
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: False)

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)
    assert app._speech() == ("chatterbox", True)

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: False)
    assert app._speech() == (gui.tts.AUTO, False)


def test_an_installed_engine_is_used_without_asking(app: gui.App, monkeypatch) -> None:
    app.options["tts"] = "piper"
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: True)
    monkeypatch.setattr(
        gui.messagebox, "askokcancel", lambda *args: pytest.fail("asked about an installed engine")
    )
    assert app._speech() == ("piper", False)


def test_the_speech_page_greys_out_the_rows_the_engine_cannot_answer_for(app: gui.App) -> None:
    page = _speech_page(app, "piper")
    assert str(page.speed_box.cget("state")) == "readonly"
    assert str(page.clip_box.cget("state")) == "disabled"

    page = _speech_page(app, "espeak")
    assert str(page.download_box.cget("state")) == "disabled"

    page = _speech_page(app, "chatterbox")
    assert str(page.clip_box.cget("state")) == "normal"
    assert str(page.device_box.cget("state")) == "readonly"


def test_the_speech_page_has_one_page_for_the_cards_and_one_for_the_book(app: gui.App) -> None:
    page = _speech_page(app)
    assert page.advanced.cget("text") == app.t("speech_advanced")
    assert [page.cards_head.cget("text"), page.reading_head.cget("text")] == [
        app.t("speech_tab_cards"),
        app.t("speech_tab_reading"),
    ]
    assert page.advanced.master is page.grid
    assert int(page.cards_column.grid_info()["column"]) < int(page.reading_column.grid_info()["column"])
    page.grid.destroy()


def test_the_two_audio_columns_stand_side_by_side(app: gui.App) -> None:
    """The two columns answer the same questions about two readings of one book, so they
    stand beside each other and are read across, not scrolled down."""
    page = app.speech
    app.root.geometry("1300x700")
    app.audio_card.toggle()
    page.advanced.toggle()
    app.root.update()
    assert page.cards_column.winfo_rooty() == page.reading_column.winfo_rooty()
    assert page.cards_column.winfo_rootx() < page.reading_column.winfo_rootx()
    assert abs(page.cards_column.winfo_width() - page.reading_column.winfo_width()) <= 8
    total = page.cards_column.winfo_width() + page.reading_column.winfo_width()
    assert total > page.advanced.body.winfo_width() - 60


def test_the_advanced_frame_folds_inside_the_audio_card(app: gui.App) -> None:
    """The audio settings are part of the Audio card, so nothing covers the screen it
    was opened from - and the two columns fold under the one button of one frame."""
    page = app.speech
    assert page.grid.master is app.speech_frame
    assert app.speech_frame.master is app.audio_card.body
    assert page.advanced.master is page.grid

    app.audio_card.toggle()
    app.root.update()
    assert not page.advanced.body.winfo_ismapped(), "the frame is shut until it is opened"

    page.advanced._press()
    app.root.update()
    assert page.advanced.body.winfo_ismapped()
    assert page.cards_column.winfo_ismapped()
    assert page.reading_column.winfo_ismapped()

    page.advanced._press()
    app.root.update()
    assert not page.advanced.body.winfo_ismapped()
    assert not page.cards_column.winfo_ismapped()
    assert not page.reading_column.winfo_ismapped()


def test_a_box_in_the_two_cards_answers_as_it_changes(app: gui.App, tmp_path, monkeypatch) -> None:
    """These cards have no Close button left to commit them with: what a box says is
    the answer the story gets written with."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    page = _speech_page(app, "chatterbox")
    page.device_box.set("mps")
    page.device_box.event_generate("<<ComboboxSelected>>")
    page.read_speed_box.set(app.t("speed_fast"))
    page.read_speed_box.event_generate("<<ComboboxSelected>>")
    page.clip_box.insert(0, "/tmp/voice.wav")
    page._commit()  # a typed box commits on Return or FocusOut, which this screen has no keyboard for
    page.grid.update()

    assert app.options["device"] == "mps"
    assert app.options["read_speed"] == "fast"
    assert app.options["clip"] == "/tmp/voice.wav"
    saved = (tmp_path / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"device": "mps"' in saved
    assert '"read_speed": "fast"' in saved
    assert '"clip": "/tmp/voice.wav"' in saved
    page.grid.destroy()


def test_the_engine_box_greys_the_two_cards_as_it_changes(app: gui.App, monkeypatch) -> None:
    """The engine box heads the column it configures, so the rows follow it there and then
    instead of waiting for a window to be reopened."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: True)
    monkeypatch.setattr(gui.tts, "voices", lambda *args, **kwargs: [])
    app.options["tts"] = gui.tts.PIPER
    app.speech.engine_box.set(app.engine_name(gui.tts.PIPER))
    app.speech._choose_engine()
    assert str(app.speech.clip_box.cget("state")) == "disabled"

    app.speech.engine_box.set(app.engine_name(gui.tts.CHATTERBOX))
    app.speech._choose_engine()
    assert app.options["tts"] == gui.tts.CHATTERBOX
    assert str(app.speech.clip_box.cget("state")) == "normal"
    assert str(app.speech.read_clip_box.cget("state")) == "normal"
    assert str(app.speech.device_box.cget("state")) == "readonly"


def test_the_reading_page_copies_the_cards_settings_row_for_row(app: gui.App) -> None:
    """The book is read with the cards' settings, until one is changed on this page."""
    app.options["tts"] = "piper"
    page = _speech_page(app)
    same = app.t("speech_same_as_cards")
    boxes = (
        page.read_engine_box, page.read_voice_box, page.read_speed_box,
        page.read_expression_box, page.read_device_box,
    )
    assert [box.get() for box in boxes] == [same] * 5
    assert page.read_clip_box.get() == ""

    page._close()
    keys = ("read_tts", "read_voice", "read_speed", "read_expression", "read_device", "read_clip")
    assert [app.options[key] for key in keys] == [None] * 6


def test_the_reading_page_saves_its_own_settings(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: True)
    app.options["tts"] = "chatterbox"

    page = _speech_page(app)
    page.read_speed_box.set(app.t("speed_fast"))
    page.read_expression_box.set(app.t("expression_expressive"))
    page.read_device_box.set("cpu")
    page.read_clip_box.insert(0, "/tmp/reader.wav")
    page._close()

    keys = ("read_voice", "read_speed", "read_expression", "read_device", "read_clip")
    assert [app.options[key] for key in keys] == [None, "fast", "expressive", "cpu", "/tmp/reader.wav"]
    saved = (tmp_path / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"read_speed": "fast"' in saved
    assert '"read_device": "cpu"' in saved
    assert '"read_clip": "/tmp/reader.wav"' in saved


def test_the_book_is_read_with_an_engine_of_its_own(app: gui.App, tmp_path, monkeypatch) -> None:
    """A page of prose can be spoken by another engine than the one that says the card's
    few words. The reading column asks for its own, starting at the cards' answer, and
    greys its own rows: the cards keep theirs."""
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)
    (tmp_path / "en_US-lessac-medium.onnx").write_bytes(b"")
    app.options["tts"] = "piper"
    page = _speech_page(app)
    assert page.read_engine_box.get() == app.t("speech_same_as_cards")
    assert str(page.read_clip_box.cget("state")) == "disabled"
    assert page.read_voice_keys == [None, "en_US-lessac-medium"]

    page.read_engine_box.set(app.engine_name(gui.tts.CHATTERBOX))
    page.read_engine_box.event_generate("<<ComboboxSelected>>")
    _probed(page)
    assert app.options["read_tts"] == gui.tts.CHATTERBOX
    assert str(page.read_clip_box.cget("state")) == "normal", "the engine the book is read with has a clip"
    assert str(page.clip_box.cget("state")) == "disabled", "the cards keep their engine's rows"
    assert page.read_voice_keys == [None, gui.tts.CHATTERBOX_MODEL], "a Piper model is not a Chatterbox model"
    assert page.voice_keys == [None, "en_US-lessac-medium"]

    page._close()
    assert app.options["read_tts"] == gui.tts.CHATTERBOX
    assert app.options["read_voice"] is None


def test_the_window_hands_its_reading_column_to_the_story(app: gui.App) -> None:
    """The reading column is not decoration: every box in it is what the book gets
    spoken with, the same five the command line passes."""
    app.options["read_tts"] = "chatterbox"
    app.options["read_voice"] = gui.tts.CHATTERBOX_MODEL
    app.options["read_clip"] = "/tmp/reader.wav"
    app.options["read_device"] = "cpu"
    app.options["read_speed"] = "fast"
    app.options["read_expression"] = "expressive"
    assert app.announce().reading() == (
        "chatterbox", gui.tts.CHATTERBOX_MODEL, "/tmp/reader.wav", "cpu", "fast", "expressive"
    )


def test_the_voice_lists_hold_the_voices_installed_for_another_language(app: gui.App, tmp_path, monkeypatch) -> None:
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "en_US-lessac-medium.onnx").write_text("")
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: voices)
    app.options["language"] = "fr"
    app.options["tts"] = "piper"

    page = _speech_page(app)
    assert "en_US-lessac-medium" in page.voice_keys


def test_the_reading_rows_follow_the_engine(app: gui.App) -> None:
    page = _speech_page(app, "piper")
    assert str(page.read_speed_box.cget("state")) == "readonly"
    assert str(page.read_device_box.cget("state")) == "disabled"
    assert str(page.read_clip_box.cget("state")) == "disabled"

    page = _speech_page(app, "chatterbox")
    assert str(page.read_device_box.cget("state")) == "readonly"
    assert str(page.read_expression_box.cget("state")) == "readonly"
    assert str(page.read_clip_box.cget("state")) == "normal"

    page = _speech_page(app, "command")
    assert str(page.read_speed_box.cget("state")) == "disabled"
    assert str(page.read_clip_box.cget("state")) == "disabled"


def test_the_expressiveness_row_follows_the_engine(app: gui.App) -> None:
    page = _speech_page(app, "piper")
    assert str(page.expression_box.cget("state")) == "disabled"

    page = _speech_page(app, "chatterbox")
    assert str(page.expression_box.cget("state")) == "readonly"
    assert list(page.expression_box.cget("values")) == [app.t("expression_natural"), app.t("expression_expressive")]
    assert page.expression_box.get() == app.t("expression_natural")


def test_the_cards_page_saves_the_expressiveness(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app.options["tts"] = "chatterbox"
    page = _speech_page(app)
    page.expression_box.set(app.t("expression_expressive"))
    page._close()

    assert app.options["expression"] == "expressive"
    saved = (tmp_path / "daisy2telmi" / "config.json").read_text(encoding="utf-8")
    assert '"expression": "expressive"' in saved


def test_the_chatterbox_voice_box_lists_the_model_it_installed(app: gui.App, monkeypatch) -> None:
    """Chatterbox reads every language with one model and no names beside it: the box
    has to list that model, or the voice an install fetched looks like it never arrived."""
    monkeypatch.setattr(gui.tts, "available", lambda name, python=None: True)
    app.options["tts"] = "chatterbox"
    page = _speech_page(app)
    _probed(page)
    assert gui.tts.CHATTERBOX_MODEL in page.voice_keys


def test_the_voice_list_follows_the_engine_and_language(app: gui.App) -> None:
    app.options["language"] = "fr"
    app.options["tts"] = "espeak"
    espeak = next(e for e in gui.tts.engines() if e.name == "espeak")
    if not espeak.found:
        pytest.skip("no espeak-ng on this machine")
    page = _speech_page(app)
    _probed(page)
    assert any("French" in name or "fr" in name for name in page.voice_box.cget("values"))


def test_the_voice_box_lists_the_voices_the_language_still_lacks(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)
    (tmp_path / "en_US-lessac-medium.onnx").write_bytes(b"")
    app.options["tts"] = "piper"
    page = _speech_page(app)
    assert "en_US-lessac-medium" not in list(page.download_box.cget("values"))
    assert any(name.startswith("en_US-") for name in page.download_box.cget("values"))
    assert "en_US-lessac-medium" in [page._label_text(k) for k in page.voice_keys]


def test_installing_a_voice_adds_it_to_the_voice_list(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gui.tts.settings, "speech_voices", lambda: tmp_path)

    def fake(voice: str, python: str | None = None, engine: str = gui.tts.PIPER) -> Path:
        path = tmp_path / f"{voice}.onnx"
        path.write_bytes(b"")
        return path

    monkeypatch.setattr(gui.tts, "download_voice", fake)
    app.options["tts"] = "piper"
    page = _speech_page(app)
    page.download_box.set("en_US-amy-medium")
    page._download_voice()
    _settled(app, page.download_button)
    assert "en_US-amy-medium" in [page._label_text(k) for k in page.voice_keys]


def test_the_neural_engines_have_a_model_to_install(app: gui.App) -> None:
    """Coqui and Chatterbox carry their weights outside the app: the page has to name
    the one to fetch, or the download only happens in the middle of a conversion."""
    for engine in (gui.tts.COQUI, gui.tts.CHATTERBOX):
        app.options["tts"] = engine
        page = _speech_page(app)
        assert str(page.download_box.cget("state")) == "readonly", engine
        assert list(page.download_box.cget("values")), f"{engine} offers nothing to install"
        page.grid.destroy()


def test_installing_a_model_names_the_engine_it_is_for(app: gui.App, monkeypatch) -> None:
    asked: list[tuple[str, str]] = []

    def fake(voice: str, python: str | None = None, engine: str = gui.tts.PIPER) -> None:
        asked.append((voice, engine))

    monkeypatch.setattr(gui.tts, "download_voice", fake)
    app.options["tts"] = gui.tts.CHATTERBOX
    page = _speech_page(app)
    page._download_voice()
    _settled(app, page.download_button)
    assert asked == [(gui.tts.CHATTERBOX_MODEL, gui.tts.CHATTERBOX)]


def test_the_try_box_speaks_its_text_and_plays_it_back(app: gui.App, monkeypatch) -> None:
    spoken: list[tuple[str, str]] = []

    def fake(phrase: str, lang_code: str, dest: Path, *rest) -> None:
        dest.write_bytes(b"")
        spoken.append((phrase, lang_code))

    played: list[Path] = []
    monkeypatch.setattr(gui.tts, "synthesize", fake)
    monkeypatch.setattr(gui.chapters, "open_preview", lambda path, resume=0.0: played.append(path))
    app.options["tts"] = "espeak"
    app.language_var.set("fr")
    app.options["language"] = "fr"
    page = _speech_page(app)
    assert page.try_box.get() == "Chapitre 1", "the box starts with the card's own words"

    page.try_box.delete(0, "end")
    page.try_box.insert(0, "Le lapin")
    page._try_voice()
    _settled(app, page.try_button)
    assert spoken == [("Le lapin", "fr")]
    assert played and played[0].name == "try.mp3"
    page._close()
    assert not page._try_folder.exists(), "the sample clip goes with the window"


def test_the_reading_try_box_speaks_with_the_reading_settings(app: gui.App, monkeypatch) -> None:
    """Each page's sample is spoken with its own page's settings."""
    spoken: list[tuple] = []

    def fake(phrase: str, lang_code: str, dest: Path, engine, voice, command, python, clip, device, speed, expression) -> None:
        dest.write_bytes(b"")
        spoken.append((voice, device, speed, expression))

    monkeypatch.setattr(gui.tts, "synthesize", fake)
    monkeypatch.setattr(gui.chapters, "open_preview", lambda path, resume=0.0: None)
    app.options["tts"] = "piper"
    page = _speech_page(app)

    # A voice the cards chose, so "Same as the cards" has an answer to fall back on
    # whatever this machine happens to have installed.
    page.voice_keys = [None, "cards-voice"]
    page.voice_box.configure(values=[page._label_text(k) for k in page.voice_keys])
    page.voice_box.set(page._label_text("cards-voice"))

    page.read_speed_box.set(app.t("speed_fast"))
    page.read_device_box.set("cpu")
    page.read_try_box.delete(0, "end")
    page.read_try_box.insert(0, "Le lapin")
    page._try_reading()
    _settled(app, page.read_try_button)
    assert spoken == [("cards-voice", "cpu", "fast", "natural")], "the cards' answer is kept where nothing was chosen"
    page._close()


def test_every_card_pattern_is_offered_in_the_language_of_the_window(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    shown = list(app.announce_box.cget("values"))
    assert shown == [app.t(gui.ANNOUNCE_KEYS[mode]) for mode in gui.ANNOUNCE_MODES]

    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("number_title")])
    app._choose_announce()
    assert app.options["announce"] == "number_title"
    assert app.announce().phrase(1, 3, "Le lapin") == "1. Le lapin"

    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("chapter_of")])
    app._choose_announce()
    assert app.options["announce"] == "chapter_of"
    assert app.announce().phrase(2, 7, "Le lapin") == "Chapter 2 of 7"


def test_the_extract_length_is_put_away_when_no_card_plays_an_extract(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert app.seconds_line.grid_info() == {}, "the window opens on a card that says its title"

    shown = list(app.announce_box.cget("values"))
    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("snippet")])
    app._choose_announce()
    assert app.seconds_line.grid_info(), "a card that plays an opening is asked how long it plays it"
    assert app.options["announce"] == "snippet"

    # A playlist has no card to play an opening on: its interlude is always spoken.
    app.format_var.set("mp3")
    app._show_announce()
    assert app.seconds_line.grid_info() == {}

    app.format_var.set("telmi")
    app._show_announce()
    assert app.seconds_line.grid_info(), "and it comes back where it stood"


def test_the_extract_length_is_asked_inside_the_sentence_that_asks_for_it(app: gui.App) -> None:
    """Not a field named above its box: the number is one of the words of the line."""
    assert app.seconds_box.master is app.seconds_line
    assert app.seconds_line.pack_slaves() == [
        app._labels["card_extract_first"],
        app.seconds_box,
        app._labels["card_extract_of"],
    ]


def test_the_card_audio_length_is_typed_in_seconds(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    shown = list(app.announce_box.cget("values"))
    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("snippet")])
    app._choose_announce()
    app.seconds_box.delete(0, "end")
    app.seconds_box.insert(0, "2,5")
    app._type_seconds()
    assert app.options["card_seconds"] == 2.5
    assert app.announce().seconds == 2.5


def test_a_card_audio_length_that_cannot_be_read_keeps_the_default(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    shown = list(app.announce_box.cget("values"))
    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("snippet")])
    app._choose_announce()
    app.seconds_box.delete(0, "end")
    app.seconds_box.insert(0, "as fast as you can")
    app._type_seconds()
    assert app.options["card_seconds"] == gui.settings.DEFAULTS["card_seconds"]

    app.seconds_box.delete(0, "end")
    app.seconds_box.insert(0, "900")
    app._type_seconds()
    assert app.options["card_seconds"] == gui.CARD_SECONDS_LIMITS[1]


def test_the_announcement_setting_reaches_the_converter(app: gui.App) -> None:
    app.options.update({"announce": "chapter", "tts": "off", "language": "de"})
    announce = app.announce()
    assert announce.mode == "chapter"
    assert announce.engine == "off"
    assert announce.phrase(2) == "Kapitel 2"


def test_the_card_test_stands_beside_the_card_audio_box(app: gui.App) -> None:
    shown = list(app.announce_box.cget("values"))
    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("snippet")])
    app._choose_announce()
    box = app.announce_box.grid_info()
    button = app.announce_try_button.grid_info()
    seconds = app.seconds_line.grid_info()
    assert button["row"] == box["row"]
    assert int(button["column"]) == int(box["column"]) + 1
    assert seconds["row"] == box["row"], "how long a card plays its opening is asked on the same line"
    assert int(seconds["column"]) == int(button["column"]) + 1


def test_the_card_test_goes_away_for_a_silent_card(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    shown = list(app.announce_box.cget("values"))
    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("off")])
    app._choose_announce()
    assert app.announce_try_button.instate(["disabled"])

    app.announce_box.set(shown[gui.ANNOUNCE_MODES.index("number_of")])
    app._choose_announce()
    assert app.announce_try_button.instate(["!disabled"])


def test_the_card_test_asks_for_a_pack_first(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    said: list[str] = []
    monkeypatch.setattr(app, "_append", said.append)
    app._try_announce()
    assert any("choose a DAISY pack first" in line for line in said)
    assert app.announce_try_button.instate(["!disabled"])


def test_the_card_test_speaks_a_card_of_the_opened_book(app: gui.App, three_chapters, monkeypatch, tmp_path) -> None:
    spoken: list[tuple[str, str]] = []
    played: list[Path] = []

    def speak(phrase, code, dest, **kwargs):
        spoken.append((phrase, code))
        Path(dest).write_bytes(b"mp3")

    monkeypatch.setattr(gui.tts, "synthesize", speak)
    monkeypatch.setattr(gui.chapters, "open_preview", lambda path, resume=0.0: played.append(path))
    app.options.update({"announce": "number_of", "language": "en", "speech_language": "en"})
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.dropped = {1, 3}
    app._try_announce()

    _settled_window(app, lambda: played, "the card never played")
    assert spoken == [("2 of 3", "en")]
    assert played[0].is_file()
    assert app.announce_try_button.instate(["!disabled"])


def test_the_card_test_plays_the_opening_of_a_chapter(app: gui.App, three_chapters, monkeypatch, tmp_path) -> None:
    cut: list[tuple[tuple, float]] = []
    played: list[Path] = []

    def render(segments, dest, limit=None):
        cut.append((segments, limit))
        Path(dest).write_bytes(b"mp3")
        return "encoded"

    monkeypatch.setattr(gui.audio, "render", render)
    monkeypatch.setattr(gui.chapters, "open_preview", lambda path, resume=0.0: played.append(path))
    app.options.update({"announce": "snippet", "card_seconds": 2.5})
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app._try_announce()

    _settled_window(app, lambda: played, "the card never played")
    assert len(cut) == 1
    assert cut[0][1] == 2.5
    assert len(cut[0][0]) == 1


def test_the_card_test_plays_the_sound_the_pack_card_carries(
    app: gui.App, monkeypatch, tmp_path
) -> None:
    """A pack whose own cards speak carries that sound, and its card keeps it: the test
    plays what the machine would play instead of speaking a sentence over it."""
    own = tmp_path / "c1.mp3"
    own.write_bytes(b"the pack's own card sound")
    book = Book(
        "Wesh la fee",
        tuple(
            Chapter(
                name,
                (AudioSegment(tmp_path / f"{name}.mp3"),),
                card_audio=own if name == "Deux" else None,
            )
            for name in ("Un", "Deux", "Trois")
        ),
    )
    monkeypatch.setattr(gui, "open_pack", lambda path: contextlib.nullcontext(DaisyPack(root=tmp_path)))
    monkeypatch.setattr(gui, "extract", lambda pack, level="chapter": book)
    monkeypatch.setattr(
        gui.tts, "synthesize", lambda *args, **kwargs: pytest.fail("the card was spoken again")
    )

    heard: list[Path] = []
    played: list[Path] = []

    def render(segments, dest, limit=None):
        heard.append(segments[0].src)
        Path(dest).write_bytes(segments[0].src.read_bytes())
        return "joined"

    monkeypatch.setattr(gui.audio, "render", render)
    monkeypatch.setattr(gui.chapters, "open_preview", lambda path, resume=0.0: played.append(path))
    app.options.update({"announce": "number_of", "language": "en", "speech_language": "en"})
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.dropped = {1, 3}
    app._try_announce()

    _settled_window(app, lambda: played, "the card never played")
    assert heard == [own]
    assert played[0].read_bytes() == own.read_bytes()


@pytest.fixture()
def three_chapters(app: gui.App, monkeypatch, tmp_path) -> Book:
    """A pack whose chapters are already known, so the window needs no real pack."""
    book = Book(
        "Wesh la fee",
        tuple(
            Chapter(name, (AudioSegment(tmp_path / f"{name}.mp3"),))
            for name in ("Un", "Deux", "Trois")
        ),
    )
    monkeypatch.setattr(gui, "open_pack", lambda path: contextlib.nullcontext(DaisyPack(root=tmp_path)))
    monkeypatch.setattr(gui, "extract", lambda pack, level="chapter": book)
    monkeypatch.setattr(gui.audio, "duration", lambda src: 12.5)
    return book


def _read_pack(app: gui.App, pack: Path) -> None:
    """Read a pack the way the window does when a book is picked, on this thread."""
    app.pack_var.set(str(pack))
    app._cover_asked = "pack"
    app._cover_lookup(pack, app._cover_job, app._cover_dest(app._cover_job), typed=True)
    app._drain()


def test_the_cut_levels_wait_until_the_pack_has_been_read(app: gui.App) -> None:
    assert app.cut_box.instate(["disabled"]), "no book read yet, so no level offered"


def test_a_pack_with_one_outline_level_offers_only_the_cut_it_can_give(
    app: gui.App, three_chapters, tmp_path
) -> None:
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cut_levels == ["chapter"]
    assert list(app.cut_box.cget("values")) == [app.t("cut_chapter")]
    assert app.cut_box.instate(["!disabled"])


def test_a_pack_that_will_not_give_up_its_pictures_still_gives_up_its_chapters(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    """The pictures are something the book comes with, so a copy that fails must not
    throw the book away: the window would say it read nothing at all."""

    def no_pictures(_self, _root, _at, _named=None):
        raise OSError("no room left on that folder")

    monkeypatch.setattr(gui.App, "_pack_pictures", no_pictures)
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cut_levels == ["chapter"], "the book was read, only its pictures were lost"
    assert app.cover_var.get() == "", "and the window has no cover to show"


def _lif_card(size: int) -> bytes:
    """A Flam card picture: a colour that changes on every pixel, which is what the
    format has to hold and what keeps it bigger than a spacer."""
    picture = Image.new("RGBA", (size, size))
    picture.putdata(
        [(x * 7 % 256, y * 5 % 256, (x + y) * 3 % 256, 255) for y in range(size) for x in range(size)]
    )
    return lif.encode(picture)


def test_a_flam_backups_own_cards_are_drawn_before_the_window_shows_them(app: gui.App, tmp_path) -> None:
    """A Flam story holds its cover and its cards as `.lif`, which ffmpeg, Tk and the crop
    frame read nothing of. Each is redrawn as a PNG on the way into the folder the window
    keeps, so the cover the story names is a picture and its cards are counted as its own."""
    root = tmp_path / "story"
    (root / "img").mkdir(parents=True)
    for name in ("title", "m0", "m1"):
        (root / "img" / f"{name}.lif").write_bytes(_lif_card(48))
    cover = app._pack_pictures(root, tmp_path / "at", root / "img" / "title.lif")
    assert cover is not None, "the cover the story names was read"
    assert cover.suffix == ".png", "and it is a picture the preview can open"
    assert cover.read_bytes()[:4] == b"\x89PNG"
    drawn = sorted(entry.name for entry in app._picture_dir.rglob("*") if entry.is_file())
    assert drawn == ["m0.png", "m1.png", "title.png"], "the cards beside it are pictures too"
    assert app._picture_count == 3, "so the pack counts as one carrying a card per part"


def test_a_card_that_will_not_decode_leaves_the_pack_sitting(app: gui.App, tmp_path) -> None:
    """One unreadable card is not a reason to lose the pictures beside it: the window
    keeps the book and the cards it can draw."""
    root = tmp_path / "story"
    (root / "img").mkdir(parents=True)
    (root / "img" / "title.lif").write_bytes(_lif_card(48))
    (root / "img" / "broken.lif").write_bytes(b"liff" + b"\x00" * 900)
    cover = app._pack_pictures(root, tmp_path / "at", root / "img" / "title.lif")
    assert cover is not None and cover.suffix == ".png", "the readable card was drawn"
    assert app._picture_count == 1, "and the unreadable one is not counted among them"


def test_a_deeper_outline_offers_every_level_it_adds_parts_to(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    def by_level(pack, level: str = "chapter"):
        if level == "chapter":
            return three_chapters
        count = 6 if level == "paragraph" else 20
        return Book(
            "Wesh la fee",
            tuple(Chapter(f"p{n}", (AudioSegment(tmp_path / f"s{n}.mp3"),)) for n in range(count)),
        )

    monkeypatch.setattr(gui, "extract", by_level)
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cut_levels == ["chapter", "paragraph", "sentence"]
    assert list(app.cut_box.cget("values")) == [app.t(f"cut_{level}") for level in gui.CUT_LEVELS]


def test_a_saved_level_the_pack_cannot_cut_falls_back(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    app.cut = "sentence"
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cut == "chapter"
    assert app.cut_box.get() == app.t("cut_chapter")


def test_a_level_the_pack_skips_falls_back_to_the_coarser_side(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    """A book with no paragraph layer, saved at paragraphs: opening it at the
    sentence level is a cut nobody asked for and a thousand rows nobody wants."""
    app.cut = "paragraph"

    def by_level(pack, level: str = "chapter"):
        if level != "sentence":
            return three_chapters
        return Book(
            "Wesh la fee",
            tuple(Chapter(f"s{n}", (AudioSegment(tmp_path / f"s{n}.mp3"),)) for n in range(20)),
        )

    monkeypatch.setattr(gui, "extract", by_level)
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cut == "chapter"
    assert app.cut_box.get() == app.t("cut_chapter")


def test_a_pack_that_will_not_be_read_says_so(app: gui.App, three_chapters, monkeypatch, tmp_path) -> None:
    """The cut levels stay shut until the pack has been read, so a read that failed
    with nothing to say looked like a book with no chapters in it."""
    def unreadable(pack, level: str = "chapter") -> Book:
        raise DaisyPackError("no outline")

    monkeypatch.setattr(gui, "extract", unreadable)
    _read_pack(app, tmp_path / "pack.zip")
    page = gui.ChapterList(app, tmp_path / "pack.zip", app.root)
    page._drain()

    assert "no outline" in page.status.cget("text")
    assert app.cut_box.instate(["disabled"])


def test_the_chapter_window_lists_the_chapters(app: gui.App, three_chapters) -> None:
    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._measure()
    page._drain()

    assert [page.rows.set(iid, "length") for iid in page.rows.get_children()] == ["0:12"] * 3
    assert [box.get() for box in page.keep] == [True, True, True]
    assert page.info[1].title == "Deux"


def test_the_parts_are_drawn_rather_than_built(app: gui.App, three_chapters, monkeypatch) -> None:
    """A book cut to the sentence level has hundreds of parts. One widget per row
    runs X out of pixmaps and kills the app, so the list must stay one widget."""
    many = Book(
        "Wesh la fee",
        tuple(Chapter(f"Phrase {n}", ()) for n in range(1000)),
    )
    monkeypatch.setattr(gui, "extract", lambda pack, level="chapter": many)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)

    assert len(page.rows.get_children()) == 1000
    assert page.rows.winfo_children() == []


def test_clicking_a_row_s_tick_leaves_it_out(app: gui.App, three_chapters) -> None:
    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._toggle(1)

    assert page.keep[1].get() is False
    assert page.rows.set("1", "keep") == "☐"
    assert app.dropped == {2}, "the tick answers at once: the card has no Close button"
    page._close()
    assert app.dropped == {2}


def _two_packs(tmp_path: Path) -> tuple[Path, Path]:
    """Two books the window can be pointed at, so the second one is a new pack."""
    packs = [tmp_path / name for name in ("premiere.zip", "seconde.zip")]
    for pack in packs:
        pack.write_bytes(b"PK")
    return packs[0], packs[1]


def test_a_new_story_starts_with_every_part_kept(app: gui.App, three_chapters, tmp_path) -> None:
    """The parts left out were counted in one book: the numbers mean nothing in
    another, whether the card was shut before it was opened or not."""
    first, second = _two_packs(tmp_path)
    _read_pack(app, first)
    app._open_chapters()
    app.chapter_list._toggle(1)
    app.chapter_list._toggle(2)
    app._close_chapters()
    assert app.dropped == {2, 3}

    _read_pack(app, second)
    assert app.dropped == set()

    app._open_chapters()
    assert [box.get() for box in app.chapter_list.keep] == [True, True, True]


def test_the_chapters_card_follows_the_pack_the_window_just_opened(
    app: gui.App, three_chapters, tmp_path
) -> None:
    """The card is not shut by opening another pack, so its rows are the one place
    the window still shows the book it no longer holds."""
    first, second = _two_packs(tmp_path)
    _read_pack(app, first)
    app._open_chapters()
    app.chapter_list._toggle(1)
    app.chapter_list._toggle(2)
    assert app.dropped == {2, 3}

    _read_pack(app, second)
    page = app.chapter_list
    assert page is not None, "the card stays open across a new pack"
    assert [page.rows.set(iid, "keep") for iid in page.rows.get_children()] == ["☒"] * 3
    assert app.dropped == set()


def test_a_card_shut_after_a_new_pack_leaves_the_old_book_s_ticks_with_it(
    app: gui.App, three_chapters, tmp_path
) -> None:
    """Shutting the card writes its ticks into the window. A card still drawing the
    book the window no longer holds would write that book's numbers into the new one."""
    first, second = _two_packs(tmp_path)
    _read_pack(app, first)
    app._open_chapters()
    app.chapter_list._toggle(1)
    app.chapter_list._toggle(2)

    _read_pack(app, second)
    app._close_chapters()
    assert app.dropped == set()

    app._open_chapters()
    assert [box.get() for box in app.chapter_list.keep] == [True, True, True]


def _playback(app: gui.App, monkeypatch, tmp_path) -> list:
    """Let the chapters window play without ffmpeg or a speaker, and keep what it
    started: the window can only offer Stop for a player it owns."""
    started: list[_Player] = []

    def render(info, chapter, out):
        return tmp_path / f"{info.number}.mp3"

    def open_preview(path):
        player = _Player(path)
        started.append(player)
        return player

    monkeypatch.setattr(gui.chapters, "render_preview", render)
    monkeypatch.setattr(gui.chapters, "open_preview", open_preview)
    return started


def test_listening_to_a_part_says_so_in_its_own_window(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    started = _playback(app, monkeypatch, tmp_path)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._play(1)
    assert page.play_button.instate(["disabled"]), "the part is still being rendered"
    page._drain()

    assert [p.path for p in started] == [tmp_path / "2.mp3"]
    assert page.status.cget("text") == app.t("chapters_playing").format(n=2)
    assert page.play_button.cget("text") == app.t("chapters_stop")
    page._close()


def test_the_button_stops_the_part_that_is_playing(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    started = _playback(app, monkeypatch, tmp_path)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._play(0)
    page._drain()
    page._play_or_stop()

    assert started[0].stopped is True
    assert page.play_button.cget("text") == app.t("chapters_play")
    assert page.status.cget("text") == ""
    page._close()


def test_a_second_part_stops_the_one_before_it(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    started = _playback(app, monkeypatch, tmp_path)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._play(0)
    page._drain()
    page._play(1)
    page._drain()

    assert [p.path for p in started] == [tmp_path / "1.mp3", tmp_path / "2.mp3"]
    assert started[0].stopped is True, "two parts over each other is not what a click means"
    assert started[1].stopped is False
    page._close()


def test_a_part_that_ran_to_its_end_gives_the_button_back(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    started = _playback(app, monkeypatch, tmp_path)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._play(0)
    page._drain()
    assert page.play_button.cget("text") == app.t("chapters_stop")

    started[0].ended = True
    page._drain()
    assert page.play_button.cget("text") == app.t("chapters_play")
    page._close()


def test_closing_the_window_stops_the_part_that_was_playing(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    started = _playback(app, monkeypatch, tmp_path)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._play(0)
    page._drain()
    page._close()

    assert started[0].stopped is True


class _Player:
    """The part of a player the chapters window uses: is it still playing, and stop it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.stopped = False
        self.ended = False

    def poll(self) -> int | None:
        return 0 if self.ended else None

    def terminate(self) -> None:
        self.stopped = True
        self.ended = True

    def wait(self, timeout: float) -> None:
        return None

    def kill(self) -> None:
        raise AssertionError("terminate already worked")


def test_a_part_that_will_not_play_says_why_under_the_cursor(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    def refuse(info, chapter, out):
        raise gui.chapters.ChapterError("no audio for that part")

    monkeypatch.setattr(gui.chapters, "render_preview", refuse)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._render(page.info[0], page.book.chapters[0])
    page._drain()

    assert "no audio for that part" in page.status.cget("text")
    assert page.play_button.instate(["!disabled"])


def test_unchecking_a_chapter_leaves_it_out_of_the_story(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page.keep[1].set(False)
    page._close()
    assert app.dropped == {2}, "the pack being chosen does not undo what was dropped from it"

    app._start()
    app._drain()
    assert seen[0][5] == "2"


def test_keeping_every_chapter_sends_no_selection(app: gui.App, three_chapters, monkeypatch, tmp_path) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)

    gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)._close()

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][5] is None


def test_choosing_a_cut_level_redraws_the_parts(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    """Part numbers from one level mean nothing at another, so the list is rebuilt."""
    sentences = Book(
        "Wesh la fee",
        tuple(Chapter(f"Phrase {n}", (AudioSegment(tmp_path / f"s{n}.mp3"),)) for n in (1, 2)),
    )
    monkeypatch.setattr(
        gui, "extract", lambda pack, level="chapter": three_chapters if level == "chapter" else sentences
    )

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    assert [box.get() for box in page.keep] == [True, True, True]
    page.keep[0].set(False)

    app._choose_cut("sentence")
    assert [box.get() for box in page.keep] == [True, True]
    assert page.info[1].title == "Phrase 2"
    assert app.dropped == set()
    assert app.cut == "sentence"
    assert page.cut == "sentence", "the list open under the box follows the level it chose"


def test_the_chosen_cut_level_reaches_the_conversion(
    app: gui.App, three_chapters, monkeypatch, tmp_path
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    app._choose_cut("paragraph")
    page._close()
    assert app.options["cut"] == "paragraph"

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][6] == "paragraph"


def test_the_chosen_crop_reaches_the_conversion(app: gui.App, monkeypatch, tmp_path) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.crop_var.set("top")
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][8] == "top"


def test_the_chosen_format_reaches_the_conversion(app: gui.App, monkeypatch, tmp_path) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("lunii")
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][7] == "lunii"


def test_the_window_offers_every_machine(app: gui.App) -> None:
    assert app.format_box["values"] == ("Telmi", "Lunii", "Flam", "Merlin (beta)", "MP3 playlist", "DAISY")


def test_only_the_machines_with_a_choice_ask_for_an_archive(app: gui.App) -> None:
    """The two Lunii exports and the two Flam exports hold the same story, so the second
    box appears only where the machine really has a choice to make: two archives to pick
    between, or one archive and the card the story is written onto."""
    app.root.update_idletasks()
    for machine in cli.MACHINES:
        app.format_var.set(cli.MACHINE_FORMATS[machine][0])
        app._show_archives()
        app.root.update_idletasks()
        archives = app.archive_box.grid_info() and app.archive_box["values"]
        expected = [app.t(f"fmt_{fmt.replace('-', '_')}") for fmt in cli.MACHINE_FORMATS[machine]]
        if machine in gui.CARD_DEVICES:
            expected.append(app.t(f"fmt_send_{machine}"))
        if len(expected) < 2:
            assert not archives, f"{machine} writes one archive and has no card, so there is nothing to choose"
        else:
            assert archives == tuple(expected), "a card machine is offered the run that writes onto it"


def test_the_machine_box_hands_the_machine_the_archive_it_is_usually_given(app: gui.App) -> None:
    names = list(app.format_box["values"])

    app.format_box.set(names[cli.MACHINES.index("flam")])
    app._choose_machine()
    assert app.format_var.get() == "flam"

    app.archive_box.set(app.t("fmt_flam_pk"))
    app._choose_archive()
    assert app.format_var.get() == "flam-pk"

    app.format_box.set(names[cli.MACHINES.index("telmi")])
    app._choose_machine()
    assert app.format_var.get() == "telmi", "and the machine box follows the archive back"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_button_names_the_card_it_writes(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])
    app.root.update_idletasks()

    for fmt in ("telmi", machine, "merlin"):
        app.format_var.set(fmt)
        app._show_save()
        assert app.save_button.cget("text") == app.t("save"), f"{fmt} writes a file"
        assert app._card_mount is None

    app.format_var.set(f"{machine}-pk")
    app._show_save()
    assert app.save_button.cget("text") == app.t("save"), "an archive is a file, and a file is saved"
    assert app._card_mount is None

    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert app.save_button.cget("text") == app.t(f"fmt_send_{machine}")
    assert app._report_line.cget("text") == app.t(f"{machine}_not_mounted"), "and the line says it has nothing to send to"

    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [tmp_path / machine.upper()])
    app._show_save()
    assert app.save_button.cget("text") == app.t(f"fmt_send_{machine}")
    assert app._card_mount == tmp_path / machine.upper()
    assert app._report_line.cget("text") == "", "and the reason it could not run is gone"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_window_mounts_the_card_when_sending_is_asked_for(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """The card sitting in the machine is mounted before the run, not during it.

    The command line mounts what it finds unmounted; the window only looked, so the
    button said Send over a card the machine had but had not mounted.
    """
    card = tmp_path / machine.upper()
    asked: list[str] = []
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "auto_mount", lambda: asked.append(machine) or [card])

    app.format_var.set(f"{machine}-pk")
    app._show_save()
    assert app._card_mount is None
    assert not asked, "an archive is a file, and a file needs no card"

    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert asked == [machine], "and asking to send is what asks for the mount"
    assert app._card_mount == card
    assert app.save_button.cget("text") == app.t(f"fmt_send_{machine}")
    assert app._report_line.cget("text") == "", "and the card is there before anything is run"


def _merlin_card(root: Path) -> Path:
    """A mounted Merlin card: the one menu file the device reads, and its files beside it."""
    card = root / "MERLIN"
    card.mkdir()
    menu = merlin.Playlist()
    book = menu.folder(menu.add(0, merlin.KIND_ROOT, "Root").id, "Contes")
    menu.audio(book.id, "Partie 1", "11111111-1111-4111-8111-111111111111")
    menu.write(card / merlin.PLAYLIST)
    return card


def test_the_merlin_machine_offers_the_card_and_the_archive(app: gui.App, monkeypatch, tmp_path) -> None:
    """Merlin has one archive, so the second box exists only because the card is offered beside it."""
    monkeypatch.setattr(gui.merlin_device, "mount_roots", lambda: [])
    app.format_var.set("merlin")
    app._show_archives()
    assert list(app.archive_box["values"]) == [app.t("fmt_merlin"), app.t("fmt_send_merlin")]

    app.archive_box.set(app.t("fmt_merlin"))
    app._choose_archive()
    assert app.format_var.get() == "merlin"
    assert app._send_to is None
    assert app.save_button.cget("text") == app.t("save"), "an archive is a file, and a file is saved"


def test_the_button_names_the_merlin_card_it_writes(app: gui.App, monkeypatch, tmp_path) -> None:
    card = _merlin_card(tmp_path)
    stick = tmp_path / "USB"
    stick.mkdir()
    monkeypatch.setattr(gui.merlin_device, "mount_roots", lambda: [stick, card])
    app.root.update_idletasks()

    app.format_var.set("merlin")
    app._show_archives()
    app.archive_box.set(app.t("fmt_send_merlin"))
    app._choose_archive()
    assert app.save_button.cget("text") == app.t("fmt_send_merlin")
    assert app._card_mount == card, "the disk carrying a readable playlist.bin is the one found"
    assert app._report_line.cget("text") == ""


def test_the_button_that_says_send_writes_the_story_on_the_merlin_card(
    app: gui.App, monkeypatch, tmp_path
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)
    card = _merlin_card(tmp_path)
    monkeypatch.setattr(gui.merlin_device, "mount_roots", lambda: [card])

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set("merlin")
    app._show_archives()
    app.archive_box.set(app.t("fmt_send_merlin"))
    app._choose_archive()
    assert app.save_button.cget("text") == app.t("fmt_send_merlin")

    app._start()
    app._drain()

    assert seen[0][0][7] == "merlin"
    assert seen[0][1]["install"] == tmp_path / "MERLIN"
    assert seen[0][1]["install_on"] == "merlin"
    journal = app.log_view.get("1.0", "end")
    assert "--install-merlin" in journal, "the journal says the same run on the command line"


def test_the_options_page_holds_the_merlin_s_folder(app: gui.App, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    card = _merlin_card(tmp_path)
    page = gui.Options(app)
    page.merlin_box.insert(0, str(card))
    page._close()

    assert app.options["merlin_mount"] == str(card)
    app.format_var.set("merlin")
    app._show_archives()
    app.archive_box.set(app.t("fmt_send_merlin"))
    app._choose_archive()
    assert app._card_mount == card, "and the named folder is taken only because its menu is readable"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_button_that_says_send_writes_the_story_on_the_card(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [tmp_path / machine.upper()])

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert app.save_button.cget("text") == app.t(f"fmt_send_{machine}")

    app._start()
    app._drain()

    assert seen[0][0][7] == f"{machine}-pk"
    assert seen[0][1]["install"] == tmp_path / machine.upper(), "the card the button found is the card the run writes on"
    assert seen[0][1]["install_on"] == machine
    journal = app.log_view.get("1.0", "end")
    assert f"--install-{machine}" in journal, "the journal says the same run on the command line"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_mount_this_user_cannot_read_does_not_stop_the_send(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """Debian mounts the EFI partition at `/boot/efi`, readable by its owner alone, and
    answers a request for a card's file inside it with a refusal rather than an absence.
    The mount table holds it first: the refusal ended the search before the card that was
    really mounted, and the button did nothing at all, without a word in the journal."""
    device = gui.CARD_DEVICES[machine]
    card = tmp_path / machine.upper()
    card.mkdir()
    (card / (device.MDF_FILE if machine == "flam" else device.MD_FILE)).write_bytes(b"")
    if machine == "lunii":
        (card / device.INDEX_FILE).write_bytes(b"")
    efi = tmp_path / "efi"
    efi.mkdir()
    real = Path.is_file

    def refused(self: Path) -> bool:
        if self.parent == efi:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    seen: list = []
    monkeypatch.setattr(Path, "is_file", refused)
    monkeypatch.setattr(device, "mount_roots", lambda: [efi, card])
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(kwargs) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()

    assert app._card_mount == card, "the card behind the refused folder is still the one found"
    assert app.save_button.cget("text") == app.t(f"fmt_send_{machine}")

    app._start()
    app._drain()
    assert seen and seen[0]["install"] == card, "and the button that says Send still sends"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_card_box_offers_the_two_archives_and_the_sending(app: gui.App, machine: str) -> None:
    """The third name is not an archive: it is the run that writes onto the device. The
    window offers it beside the two files because the two files are never read by it."""
    app.format_var.set(machine)
    app._show_archives()
    assert list(app.archive_box["values"]) == [
        app.t(f"fmt_{machine}"),
        app.t(f"fmt_{machine}_pk"),
        app.t(f"fmt_send_{machine}"),
    ]


@pytest.mark.parametrize("fmt", ["lunii", "lunii-pk", "flam", "flam-pk", "daisy2", "daisy3"])
def test_the_window_opens_on_the_archive_it_last_wrote(app: gui.App, fmt: str) -> None:
    """The second box is filled while the window is still being built, so it reads the
    archive the last run chose before anything else on the screen exists."""
    reopened = gui.App(gui.make_root(), options={**app.options, "format": fmt})
    try:
        assert reopened.format_var.get() == fmt
        assert reopened.archive_box.get() == reopened.t(f"fmt_{fmt.replace('-', '_')}")
    finally:
        reopened.root.destroy()


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_two_card_archives_stay_archives_when_the_box_is_chosen(app: gui.App, machine: str) -> None:
    app.root.update_idletasks()
    for name, fmt in ((app.t(f"fmt_{machine}"), machine), (app.t(f"fmt_{machine}_pk"), f"{machine}-pk")):
        app.format_var.set(machine)
        app._show_archives()
        app.archive_box.set(name)
        app._choose_archive()
        assert app.format_var.get() == fmt
        assert not app._send_to

    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert app._send_to == machine, "the third name is the one that sends"
    assert app.format_var.get() == f"{machine}-pk", "and it sends the layout the device keeps"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_send_with_nothing_mounted_refuses_the_run(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """Writing the pack beside a plugged-in card is the failure this window caused once:
    the story looked sent and the device never saw it. So the run is refused, in words."""
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(args) or 0)
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    app._start()
    app._drain()

    assert not seen, "no converter runs: there is no device to write on"
    assert not (tmp_path / "out").exists(), "and nothing is written beside it either"
    assert app._report_line.cget("text") == app.t(f"{machine}_not_mounted")
    assert str(app._report_line.cget("foreground")) == gui.ALERT


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_card_plugged_in_after_the_window_opened_is_still_found(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """The folder the box was filled with is not the device of right now: the mount is
    looked for again when the button is pressed."""
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert app._card_mount is None

    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [tmp_path / machine.upper()])
    app._start()
    app._drain()

    assert seen, "the run went ahead"
    assert seen[0][1]["install"] == tmp_path / machine.upper()


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_options_page_keeps_the_folder_the_card_is_mounted_under(
    app: gui.App, tmp_path, machine: str
) -> None:
    """A machine that mounts its disks where the app cannot walk is asked once."""
    box = f"{machine}_box"
    app.options[f"{machine}_mount"] = str(tmp_path / "media" / "user" / machine.upper())
    page = gui.Options(app)
    try:
        assert getattr(page, box).get() == str(tmp_path / "media" / "user" / machine.upper())
        getattr(page, box).delete(0, "end")
        getattr(page, box).insert(0, str(tmp_path / "run" / "media" / machine.upper()))
        page._close()
    finally:
        with contextlib.suppress(tk.TclError):
            page.top.destroy()
    assert app.options[f"{machine}_mount"] == str(tmp_path / "run" / "media" / machine.upper())
    saved = json.loads(settings.config_path().read_text(encoding="utf-8"))
    assert saved[f"{machine}_mount"] == str(tmp_path / "run" / "media" / machine.upper())


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_card_folder_named_in_options_is_used_when_the_machine_finds_none(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])
    card = tmp_path / "media" / "user" / machine.upper()
    card.mkdir(parents=True)
    if machine == "flam":
        (card / ".mdf").write_bytes(b"\x01\x00")
    else:
        (card / ".md").write_bytes(b"\x01\x00" + bytes(510))
        (card / ".pi").write_bytes(b"")
    app.options[f"{machine}_mount"] = str(card)

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    assert app._card_mount == card, "the folder typed in Options answers for the machine"

    app._start()
    app._drain()
    assert seen and seen[0][1]["install"] == card


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_folder_named_in_options_that_holds_no_keys_is_not_sent_to(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """A wrong folder is not a card: writing a story into it is the failure the box is here to avoid."""
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.CARD_DEVICES[machine], "find_mounts", lambda: [])
    (tmp_path / "OTHER").mkdir()
    app.options[f"{machine}_mount"] = str(tmp_path / "OTHER")

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set(f"{machine}-pk")
    app.archive_box.set(app.t(f"fmt_send_{machine}"))
    app._choose_archive()
    app._start()
    app._drain()

    assert not seen, "nothing was run"
    assert not (tmp_path / "out").exists(), "the pack was not written beside the folder either"
    assert app._report_line.cget("text") == app.t(f"{machine}_not_mounted")
    assert str(app._report_line.cget("foreground")) == gui.ALERT


def _two_stories(machine: str) -> list:
    """Two stories as the card's own module names them: one with a title, one without."""
    module = gui.CARD_DEVICES[machine]
    if machine == "flam":
        return [
            module.Story("daaa7c6b-1111-2222-3333-444444444444", "L'épreuve du Flam", 1_048_576, "converter"),
            module.Story("9a36cccd-1111-2222-3333-444444444444", "", 900, "flam"),
        ]
    return [
        module.Story("daaa7c6b-1111-2222-3333-444444444444", "DAAA7C6B", 1_048_576, "L'épreuve du Lunii", "lunii"),
        module.Story("9a36cccd-1111-2222-3333-444444444444", "9A36CCCD", 900),
    ]


def _device_error(machine: str):
    return gui.flam_device.FlamDeviceError if machine == "flam" else gui.lunii_device.LuniiDeviceError


def _stories_window(app: gui.App, monkeypatch, tmp_path, machine: str, stories: list | None = None):
    """The stories window, opened over a card that answers with `stories`."""
    module = gui.CARD_DEVICES[machine]
    card = tmp_path / machine.upper()
    card.mkdir(exist_ok=True)
    monkeypatch.setattr(module, "find_mounts", lambda: [card])
    monkeypatch.setattr(
        module, "stories", lambda _root, _language=None: _two_stories(machine) if stories is None else stories
    )
    monkeypatch.setattr(module, "free_space", lambda _root: 4 * 1024 * 1024)
    app.format_var.set(machine)
    app._show_formats()
    app._open_stories()
    page = app.stories_windows[machine]
    _listed(page)
    return page


def _plugged(app: gui.App, monkeypatch, tmp_path, **cards: Path) -> None:
    """The story tellers this machine has plugged in: `flam=` / `lunii=` folders, or nothing.

    The machine's own mount command is answered here too, so a test cannot be reached by a
    drive the machine running it really has plugged in.
    """
    for machine in gui.CARD_STORIES:
        card = cards.get(machine)
        module = gui.CARD_DEVICES[machine]
        monkeypatch.setattr(module, "find_mounts", lambda card=card: [card] if card is not None else [])
        monkeypatch.setattr(module, "auto_mount", lambda: [])
        monkeypatch.setattr(module, "stories", lambda _root, _language=None: [])
        monkeypatch.setattr(module, "free_space", lambda _root: 0)


def _listed(page) -> None:
    """Wait for the card read the window started on its own thread to come back."""
    for _ in range(200):
        page._drain()
        if not page._reading:
            return
        time.sleep(0.05)
    raise AssertionError("the card never answered with its list")


def _card_pack(path: Path, machine: str) -> Path:
    """A real archive holding what a story for `machine` must hold."""
    with zipfile.ZipFile(path, "w") as archive:
        for name in gui.CARD_DEVICES[machine].REQUIRED:
            archive.writestr(name, b"x")
    return path


def test_the_stories_button_always_stands_under_the_pack_button(app: gui.App) -> None:
    """Opening a story teller is asked for in one place, and is always asked for.

    The archive box says which file the window would write, not which teller is plugged in,
    so greying the button off it greyed it for no reason - at startup, and for every export
    that is a file.
    """
    assert app.stories_button.master is app._picks, "it stands with the button that opens a pack"
    assert app.stories_windows == {}, "the window exists only once it is asked for"
    app.root.update()
    assert app.stories_button.winfo_rooty() > app.pack_button.winfo_rooty(), "under it, not beside it"
    assert app.stories_button.winfo_rootx() == app.pack_button.winfo_rootx(), "and on its left edge"
    for machine, archives in gui.MACHINE_FORMATS.items():
        for fmt in archives:
            app.format_var.set(fmt)
            app._show_formats()
            assert app.stories_button.grid_info(), f"{fmt} still shows the button"
            assert app.stories_button.instate(["!disabled"]), f"{fmt} can still be asked for a teller"


def test_the_story_teller_button_carries_the_apps_own_mark(app: gui.App) -> None:
    """The button opens a machine, not a file, so it carries the app's own mark."""
    mark = app._pick_marks["teller"]
    assert mark is not None, "the app's own mark is shipped at the size the button draws it"
    assert (mark.width(), mark.height()) == (app._pick_mark_size,) * 2
    assert app.stories_button.cget("image") == (str(mark),)
    assert str(app.stories_button.cget("compound")) == "left", "the same button style as the pack's"


def test_the_stories_button_opens_the_teller_that_is_plugged_in(app: gui.App, monkeypatch, tmp_path) -> None:
    """The chosen archive is a file, which says nothing about what is plugged in: the teller
    that is really there is the one the button opens, whatever the export was chosen for."""
    flam = tmp_path / "FLAM"
    flam.mkdir()
    _plugged(app, monkeypatch, tmp_path, flam=flam)
    app.format_var.set("telmi")
    app._show_formats()

    app._open_stories()
    app.root.update()
    page = app.stories_windows["flam"]
    _listed(page)
    assert page.machine == "flam", "the Flam was found although a Telmi was chosen"
    assert page.mount == flam


def test_two_tellers_are_asked_about_and_named_by_their_folder(app: gui.App, monkeypatch, tmp_path) -> None:
    flam, lunii = tmp_path / "FLAM", tmp_path / "LUNII"
    flam.mkdir()
    lunii.mkdir()
    _plugged(app, monkeypatch, tmp_path, flam=flam, lunii=lunii)
    app.format_var.set("telmi")
    app._show_formats()

    app._open_stories()
    app.root.update()
    pick = app.stories_pick
    assert pick is not None and pick.window.winfo_viewable(), "the window asks instead of guessing"
    assert app.stories_windows == {}, "no list is opened before the answer"
    assert pick.line.cget("text") == app.t("stories_which")
    assert pick.folders["flam"].cget("text") == str(flam), "each teller is named by where it was found"
    assert pick.folders["lunii"].cget("text") == str(lunii)

    pick._open("lunii")
    _listed(app.stories_windows["lunii"])
    assert app.stories_pick is None, "the choice is over once it is made"


def test_nothing_plugged_in_says_so_rather_than_opening_an_empty_list(app: gui.App, monkeypatch, tmp_path) -> None:
    _plugged(app, monkeypatch, tmp_path)
    app.format_var.set("flam")
    app._show_formats()

    app._open_stories()
    app.root.update()
    assert app.stories_windows == {}, "an empty Flam list is not an answer"
    pick = app.stories_pick
    assert pick.line.cget("text") == app.t("stories_no_teller")
    assert pick.folders["flam"].cget("text") == ""


@pytest.mark.parametrize("platform, asked", [("linux", True), ("darwin", False)])
def test_only_linux_is_asked_to_mount(
    app: gui.App, monkeypatch, tmp_path, platform: str, asked: bool
) -> None:
    """Windows and macOS mount what is plugged in by themselves; Linux leaves it to be mounted."""
    monkeypatch.setattr(gui.sys, "platform", platform)
    _plugged(app, monkeypatch, tmp_path)
    app.format_var.set("telmi")
    app._show_formats()
    app._open_stories()
    app.root.update()
    assert (app.stories_pick.mount_button is not None) is asked


def test_mounting_from_the_choice_opens_the_teller_it_found(app: gui.App, monkeypatch, tmp_path) -> None:
    """A teller plugged in after the window opened is had by its own Mount button."""
    monkeypatch.setattr(gui.sys, "platform", "linux")
    flam = tmp_path / "FLAM"
    flam.mkdir()
    _plugged(app, monkeypatch, tmp_path)
    app.format_var.set("telmi")
    app._show_formats()
    app._open_stories()
    app.root.update()
    pick = app.stories_pick
    assert pick.mount_button is not None

    monkeypatch.setattr(gui.CARD_DEVICES["flam"], "auto_mount", lambda: [flam])
    pick._mount()
    _listed(app.stories_windows["flam"])
    assert app.stories_pick is None, "one teller found is not a question any more"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_stories_window_lists_each_story_the_card_holds(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    assert page.window.winfo_viewable(), "its button opens it"
    rows = page.rows.get_children()
    assert len(rows) == 2
    titled, nameless = _two_stories(machine)
    origins = {"flam": ("origin_converter", "origin_flam"), "lunii": ("origin_lunii", "origin_unknown")}[machine]
    assert page.rows.item(rows[0], "values") == ("☒", titled.title, app.t(origins[0]), titled.uuid, "1.0 MB")
    assert page.rows.item(rows[1], "values") == (
        "☒",
        app.t("story_name_unknown"),
        app.t(origins[1]),
        nameless.uuid,
        "900 B",
    )
    assert page.space_line.cget("text") == app.t("stories_space").format(
        card=tmp_path / machine.upper(), size="4.0 MB"
    )
    assert str(page.space_line.cget("foreground")) == gui.INK

    app._open_stories()
    _listed(page)
    assert len(page.rows.get_children()) == 2, "opening it twice does not draw the list twice"
    assert page.window.winfo_viewable()


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_stories_window_says_why_it_holds_no_line(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    monkeypatch.setattr(module, "find_mounts", lambda: [])
    app.format_var.set(machine)
    app._show_formats()
    app._show_stories_for(machine)
    app.root.update()
    page = app.stories_windows[machine]
    assert not page.rows.get_children()
    assert page.space_line.cget("text") == app.t(f"{machine}_not_mounted")
    assert str(page.space_line.cget("foreground")) == gui.ALERT

    card = tmp_path / machine.upper()
    card.mkdir()
    monkeypatch.setattr(module, "find_mounts", lambda: [card])
    monkeypatch.setattr(module, "stories", lambda _root, _language=None: [])
    page.refresh()
    _listed(page)
    assert page.space_line.cget("text") == app.t("stories_empty").format(machine=app.t(f"machine_{machine}"))
    assert str(page.space_line.cget("foreground")) == gui.ALERT

    monkeypatch.setattr(
        module,
        "stories",
        lambda _root, _language=None: (_ for _ in ()).throw(_device_error(machine)("no keys here")),
    )
    page.refresh()
    _listed(page)
    assert page.space_line.cget("text") == "no keys here"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_ticked_stories_are_the_ones_saved(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    written: list[str] = []
    monkeypatch.setattr(
        module, "backup", lambda _card, uuid, _dest, _name="": written.append(str(uuid)) or Path("p.pk")
    )
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories" / "pack.pk"))

    page._toggle(1)
    assert page.rows.item(page.rows.get_children()[1], "values")[0] == "☐"
    assert [story.uuid for story in page._chosen()] == ["daaa7c6b-1111-2222-3333-444444444444"]

    page._save()
    _settled(app, page.send_button)
    assert written == ["daaa7c6b-1111-2222-3333-444444444444"], "only the ticked line was read off the card"
    assert app.t("stories_saved").format(n=1, path=tmp_path / "Stories") in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_saving_no_story_says_so(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    written: list[str] = []
    monkeypatch.setattr(
        module, "backup", lambda _card, uuid, _dest, _name="": written.append(str(uuid)) or Path("p.pk")
    )
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "backup"))

    page._toggle(0)
    page._toggle(1)
    page._save()
    assert written == []
    assert app.t("stories_none") in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_tick_under_the_list_ticks_every_line_at_once(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    written: list[str] = []
    monkeypatch.setattr(
        module, "backup", lambda _card, uuid, _dest, _name="": written.append(str(uuid)) or Path("p.pk")
    )
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories"))
    marks = lambda: [page.rows.item(row, "values")[0] for row in page.rows.get_children()]

    assert page.all_var.get(), "a card holding stories starts with every line ticked"
    page.all_var.set(False)
    page._set_all()
    assert marks() == ["☐", "☐"]
    assert page._chosen() == []
    page._save()
    assert written == [], "nothing ticked is nothing saved"

    page.all_var.set(True)
    page._set_all()
    assert marks() == ["☒", "☒"]
    page._save()
    _settled(app, page.send_button)
    assert len(written) == 2, "the tick saved every line on the card"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_tick_all_keeps_step_with_the_lines(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    page._toggle(0)
    assert not page.all_var.get(), "one line left out is not every line"
    page._toggle(0)
    assert page.all_var.get(), "the last line back ticks the tick again"


def test_the_save_button_names_what_it_saves(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    assert page.save_button.cget("text") == "Save selected", "it saves the ticked lines, not every pack"
    assert page.all_button.cget("text") == "All"
    assert page.all_button.master is page.save_button.master, "the tick stands in the same row as the buttons"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_saving_one_story_asks_for_a_name_under_the_folder_it_goes_in(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    story = _two_stories(machine)[0]
    asked: list[tuple] = []
    monkeypatch.setattr(
        app,
        "_browse",
        lambda *args, **kwargs: asked.append((args, kwargs)) or str(tmp_path / "Stories" / "Mon hotel.plain.pk"),
    )
    written: list[tuple] = []
    monkeypatch.setattr(
        module, "backup", lambda _card, uuid, dest, name="": written.append((str(uuid), str(dest), name)) or Path("p.pk")
    )

    page._toggle(1)
    page._save()
    _settled(app, page.send_button)
    assert asked[0][0][2] == "save", "one story is asked for a file, not a folder"
    assert asked[0][1]["name"] == module.save_name(story), "the name it offers is the one the card suggests"
    assert written == [(story.uuid, str(tmp_path / "Stories"), "Mon hotel.plain.pk")]


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_saving_several_stories_still_asks_for_a_folder(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    asked: list[tuple] = []
    monkeypatch.setattr(app, "_browse", lambda *args, **kwargs: asked.append((args, kwargs)) or str(tmp_path / "Stories"))
    monkeypatch.setattr(module, "backup", lambda *_args, **_kwargs: Path("p.pk"))

    page._save()
    _settled(app, page.send_button)
    assert asked[0][0][2] == "folder"
    assert "name" not in asked[0][1], "several stories keep the names the card gave them"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_window_says_under_the_list_what_it_wrote(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    monkeypatch.setattr(module, "backup", lambda *_args, **_kwargs: Path("p.pk"))
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories"))

    page._save()
    _settled(app, page.send_button)
    assert page.space_line.cget("text") == app.t("stories_saved").format(n=2, path=tmp_path / "Stories")
    assert str(page.space_line.cget("foreground")) == gui.INK


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_fault_no_one_named_still_answers_and_hands_the_buttons_back(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """A fault the card modules never named - on a card nobody here has seen - must not
    end the job with greyed buttons and no word said."""
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories"))
    monkeypatch.setattr(
        module, "backup", lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("no keys here"))
    )

    page._save()
    _settled(app, page.send_button)
    assert page.space_line.cget("text") == "ValueError: no keys here"
    assert str(page.space_line.cget("foreground")) == gui.ALERT
    assert "ValueError: no keys here" in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_backing_up_the_whole_card_is_asked_first(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    asked: list[tuple[str, str]] = []
    written: list[str] = []
    monkeypatch.setattr(
        module, "backup", lambda _card, uuid, _dest, _name="": written.append(str(uuid)) or Path("p.pk")
    )
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "backup"))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: asked.append((title, body)) or False)

    page._backup_all()
    assert asked == [(app.t(f"stories_backup_{machine}"), app.t("stories_backup_ask").format(
        n=2, machine=app.t(f"machine_{machine}")))]
    assert written == [], "answering no writes nothing"

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)
    page._backup_all()
    _settled(app, page.send_button)
    assert len(written) == 2, "answering yes reads every story on the card"
    assert app.t("stories_saved").format(n=2, path=tmp_path / "backup") in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_story_that_cannot_be_read_does_not_stop_the_others(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)

    def half(card, uuid, _dest, _name=""):
        if str(uuid).startswith("9a36"):
            raise _device_error(machine)("no keys here")
        return Path("p.pk")

    monkeypatch.setattr(module, "backup", half)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "backup"))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)
    page._backup_all()
    _settled(app, page.send_button)
    shown = app.log_view.get("1.0", "end")
    assert f"ERROR: {_two_stories(machine)[1].name}: no keys here" in shown
    assert app.t("stories_saved").format(n=1, path=tmp_path / "backup") in shown
    assert page.space_line.cget("text") == f"{_two_stories(machine)[1].name}: no keys here", (
        "the story that failed is what the window the user is looking at says"
    )
    assert str(page.space_line.cget("foreground")) == gui.ALERT


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_stories_window_opens_as_tall_as_the_screen_lets_it(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """A card holds dozens of stories and this window exists to read them: it opens tall,
    and never taller than the screen it is on."""
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    app.root.update()
    room = page.window.winfo_screenheight() - 2 * gui.WINDOW_MARGIN
    assert page.window.winfo_height() == min(gui.CardStories.HEIGHT, room)
    assert page.window.winfo_width() == gui.CardStories.WIDTH
    one = page.rows.bbox(page.rows.get_children()[0])[3]
    assert page.rows.winfo_height() >= 15 * one, "the list has room for fifteen stories, not the two this card holds"


def test_a_short_screen_keeps_the_stories_window_on_it(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    monkeypatch.setattr(page.window, "winfo_screenheight", lambda: 500)
    assert page._open_height() == 500 - 2 * gui.WINDOW_MARGIN
    monkeypatch.setattr(page.window, "winfo_screenheight", lambda: 300)
    assert page._open_height() == gui.CardStories.MIN_HEIGHT, "never shorter than a usable list either"


def test_the_delete_button_stands_at_the_end_of_the_footer(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    page.window.update()
    assert page.delete_button.cget("text") == app.t("stories_delete")
    assert page.delete_button.cget("style") != page.send_button.cget("style"), (
        "the accent belongs to the button that puts a story on the card, not this one"
    )
    assert page.delete_button.winfo_rootx() > page.send_button.winfo_rootx()
    assert page.progress.winfo_rootx() > page.delete_button.winfo_rootx(), "the wheel still closes the row"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_deleting_a_story_is_asked_first(app: gui.App, monkeypatch, tmp_path, machine: str) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    asked: list[tuple[str, str]] = []
    gone: list[str] = []
    monkeypatch.setattr(module, "delete", lambda _card, uuid: gone.append(str(uuid)))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: asked.append((title, body)) or False)

    page._delete()
    assert asked == [
        (
            app.t("stories_delete"),
            app.t("stories_delete_ask").format(n=2, machine=app.t(f"machine_{machine}")),
        )
    ], "the question names how many stories and which card"
    assert gone == [], "answering no takes nothing off the card"

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)
    page._delete()
    _settled(app, page.delete_button)
    _listed(page)
    assert gone == [str(story.uuid) for story in _two_stories(machine)]
    answer = app.t("stories_deleted").format(n=2, machine=app.t(f"machine_{machine}"))
    assert answer in app.log_view.get("1.0", "end")
    assert page.space_line.cget("text") == answer
    assert page.delete_button.instate(["!disabled"]), "the button came back from the job"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_list_is_read_again_after_a_story_is_deleted(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """What the card holds is the list: a story taken off it leaves the window on the same
    re-read that adds one."""
    module = gui.CARD_DEVICES[machine]
    held = _two_stories(machine)
    page = _stories_window(app, monkeypatch, tmp_path, machine, stories=held)
    assert len(page.rows.get_children()) == 2
    page.all_var.set(False)
    page._set_all()
    page._toggle(0)
    monkeypatch.setattr(
        module,
        "delete",
        lambda _card, uuid: held.remove(next(story for story in held if str(story.uuid) == str(uuid))),
    )
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)

    page._delete()
    _settled(app, page.delete_button)
    _listed(page)

    assert len(page.rows.get_children()) == 1
    assert [str(story.uuid) for story in held] == [_two_stories(machine)[1].uuid]


def test_deleting_nothing_says_so_and_never_asks(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    page.all_var.set(False)
    page._set_all()
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, body: asked.append(body) or True)

    page._delete()

    assert asked == [], "nothing is ticked, so nothing is asked about"
    assert page.space_line.cget("text") == app.t("stories_none")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_story_the_card_cannot_lose_does_not_stop_the_others(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    gone: list[str] = []

    def half(_card, uuid):
        if str(uuid).startswith("9a36"):
            raise _device_error(machine)("the card will not let go")
        gone.append(str(uuid))

    monkeypatch.setattr(module, "delete", half)
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda title, body: True)

    page._delete()
    _settled(app, page.delete_button)
    _listed(page)

    shown = app.log_view.get("1.0", "end")
    failed = _two_stories(machine)[1]
    assert f"ERROR: {failed.name}: the card will not let go" in shown
    assert app.t("stories_deleted").format(n=1, machine=app.t(f"machine_{machine}")) in shown
    assert page.space_line.cget("text") == f"{failed.name}: the card will not let go"
    assert str(page.space_line.cget("foreground")) == gui.ALERT
    assert gone == [str(_two_stories(machine)[0].uuid)]


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_pack_written_for_the_other_machine_is_refused(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    other = "lunii" if machine == "flam" else "flam"
    pack = _card_pack(tmp_path / f"story.{other}.pk", other)
    sent: list[Path] = []
    monkeypatch.setattr(module, "install", lambda p, _device, _card: sent.append(p) or Path("SENT"))
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(pack))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _text: False)

    page._send()
    assert sent == [], "the card was never written to"
    assert app.jobs == [], "and the offer to convert it was answered no"
    shown = app.log_view.get("1.0", "end")
    assert f"ERROR: {app.t('stories_wrong_format').format(pack=pack.name, machine=app.t(f'machine_{machine}'))}" in shown


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_refused_story_is_offered_to_the_jobs_list_aimed_at_the_card(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """A story written for the other card is a story to convert, so the window offers it
    to the jobs list aimed at the card that refused it, instead of sending it back to the
    folder it came from."""
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    other = "lunii" if machine == "flam" else "flam"
    pack = _card_pack(tmp_path / f"story.{other}.pk", other)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(pack))
    monkeypatch.setattr(app, "_out_dir", lambda: tmp_path / "out")
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, text: asked.append(text) or True)

    page._send()

    assert asked == [
        app.t("stories_send_job").format(pack=pack.name, machine=app.t(f"machine_{machine}"))
    ], "the offer names the story and the card it would be converted for"
    assert app.jobs == [
        jobs.Job(pack=pack, out=tmp_path / "out", fmt=gui.MACHINE_FORMATS[machine][-1], install_on=machine)
    ], "the job writes the archive that card reads, and sends it to that card"
    assert app.t("jobs_added").format(pack=pack.name) in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_pack_the_card_can_take_goes_onto_it(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    pack = _card_pack(tmp_path / f"story.{machine}.pk", machine)
    sent: list[tuple[Path, object, Path]] = []
    monkeypatch.setattr(module, "install", lambda p, device, card: sent.append((p, device, card)) or Path("SENT"))
    monkeypatch.setattr(module, "read_mdf" if machine == "flam" else "read_md", lambda _path: "KEYS")
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(pack))

    page._send()
    _settled(app, page.send_button)
    assert sent == [(pack, "KEYS", tmp_path / machine.upper())]
    assert app.t("stories_sent").format(name="SENT") in app.log_view.get("1.0", "end")
    assert len(page.rows.get_children()) == 2, "the list was read again off the card"


def _dropped(*paths: Path) -> types.SimpleNamespace:
    """A tkdnd drop event: the list arrives as braced paths separated by spaces."""
    return types.SimpleNamespace(data=" ".join("{" + str(path) + "}" for path in paths))


def _blocked(release: threading.Event):
    """A card that answers only when the test lets it, so the job can be looked at."""

    def slow(*_args):
        release.wait(10)
        return Path("p.pk")

    return slow


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_wheel_turns_while_the_card_is_worked_on(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    assert not page.progress.turning, "an idle window has a wheel standing still"

    release = threading.Event()
    monkeypatch.setattr(module, "backup", _blocked(release))
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories"))

    page._save()
    for _ in range(200):
        app.root.update()
        if page.progress.turning:
            break
        time.sleep(0.01)
    assert page.progress.turning, "the wheel turns while the card is being read"
    assert page.save_button.instate(["disabled"])

    release.set()
    _settled(app, page.send_button)
    assert not page.progress.turning, "and it stops when the job is done"


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_wheel_turns_while_the_card_list_is_read(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    """The list is the card read whole: every story folder walked, each one named."""
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    assert not page.progress.turning, "an idle window has a wheel standing still"

    release = threading.Event()
    stories = _two_stories(machine)

    def slow(*_args):
        release.wait(10)
        return stories

    monkeypatch.setattr(module, "stories", slow)

    page.refresh()
    assert page.progress.turning, "the wheel turns while the card is being read"
    assert page.save_button.instate(["disabled"])

    release.set()
    _listed(page)
    assert not page.progress.turning, "and it stops when the list is there"
    assert len(page.rows.get_children()) == 2


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_line_under_the_list_names_the_story_being_saved(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    titled = _two_stories(machine)[0]

    release = threading.Event()

    def slow(_card, uuid, _dest, _name=""):
        if str(uuid) == titled.uuid:
            release.wait(10)
        return Path("p.pk")

    monkeypatch.setattr(module, "backup", slow)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories"))

    page._save()
    wanted = app.t("stories_saving").format(story=titled.name, n=1, total=2)
    _settled_window(app, lambda: page.space_line.cget("text") == wanted, "the window never said what it was on")
    release.set()
    _settled(app, page.send_button)
    assert page.space_line.cget("text") == app.t("stories_saved").format(n=2, path=tmp_path / "Stories")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_saving_one_story_says_only_that_story_is_being_saved(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    story = _two_stories(machine)[0]
    release = threading.Event()
    monkeypatch.setattr(module, "backup", _blocked(release))
    monkeypatch.setattr(
        app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "Stories" / "Mon hotel.plain.pk")
    )

    page._toggle(1)
    page._save()
    wanted = app.t("stories_saving_one").format(story=story.name)
    _settled_window(app, lambda: page.space_line.cget("text") == wanted, "the window never said what it was saving")
    release.set()
    _settled(app, page.send_button)


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_the_journal_names_every_pack_the_card_copy_wrote(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    monkeypatch.setattr(module, "backup", lambda _c, uuid, _d, _n="": Path(f"{str(uuid)[:8]}.pk"))
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "backup"))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _body: True)

    page._backup_all()
    _settled(app, page.send_button)
    shown = app.log_view.get("1.0", "end")
    for story in _two_stories(machine):
        assert app.t("stories_saved_one").format(pack=f"{story.uuid[:8]}.pk") in shown
    assert app.t("stories_saved").format(n=2, path=tmp_path / "backup") in shown


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_pack_dropped_on_the_list_goes_onto_the_card(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    pack = _card_pack(tmp_path / f"story.{machine}.pk", machine)
    sent: list[Path] = []
    monkeypatch.setattr(module, "install", lambda p, _device, _card: sent.append(p) or Path("SENT"))
    monkeypatch.setattr(module, "read_mdf" if machine == "flam" else "read_md", lambda _path: "KEYS")

    page._on_drop(_dropped(pack))
    _settled(app, page.send_button)
    assert sent == [pack], "the drop sends the pack the button would have sent"
    assert app.t("stories_sent").format(name="SENT") in app.log_view.get("1.0", "end")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_several_packs_dropped_at_once_go_onto_the_card_one_after_the_other(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    first = _card_pack(tmp_path / f"a.{machine}.pk", machine)
    second = _card_pack(tmp_path / f"b.{machine}.pk", machine)
    installs: list[str] = []

    def install(pack: Path, _device, _card) -> Path:
        installs.append(pack.name)
        return Path(f"SENT{len(installs)}")

    monkeypatch.setattr(module, "install", install)
    monkeypatch.setattr(module, "read_mdf" if machine == "flam" else "read_md", lambda _path: "KEYS")

    page._on_drop(_dropped(first, second))
    _settled(app, page.send_button)
    assert installs == [first.name, second.name]
    shown = app.log_view.get("1.0", "end")
    assert app.t("stories_sent").format(name="SENT1") in shown
    assert app.t("stories_sent").format(name="SENT2") in shown
    assert page.space_line.cget("text") == app.t("stories_sent_many").format(n=2)


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_pack_dropped_on_the_wrong_card_is_refused(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    other = "lunii" if machine == "flam" else "flam"
    pack = _card_pack(tmp_path / f"story.{other}.pk", other)
    sent: list[Path] = []
    monkeypatch.setattr(module, "install", lambda p, _device, _card: sent.append(p) or Path("SENT"))
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _body: False)

    page._on_drop(_dropped(pack))
    assert sent == [], "the card was never written to"
    refused = app.t("stories_wrong_format").format(pack=pack.name, machine=app.t(f"machine_{machine}"))
    assert f"ERROR: {refused}" in app.log_view.get("1.0", "end")
    assert page.space_line.cget("text") == refused


def test_the_stories_window_takes_a_dropped_pack_and_says_so(app: gui.App, monkeypatch, tmp_path) -> None:
    if gui.DND_FILES is None:
        pytest.skip("tkinterdnd2 not installed")
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    assert page.window.tk.call("bind", page.window._w, "<<Drop>>"), "the window listens for a drop"
    assert page.drop_line.cget("text") == app.t("stories_drop")
    app.language_var.set("fr")
    app._relabel()
    assert page.drop_line.cget("text") == i18n.text("fr", "stories_drop")


@pytest.mark.parametrize("machine", ["flam", "lunii"])
def test_a_card_pulled_out_while_the_window_is_open_is_said_so(
    app: gui.App, monkeypatch, tmp_path, machine: str
) -> None:
    module = gui.CARD_DEVICES[machine]
    page = _stories_window(app, monkeypatch, tmp_path, machine)
    monkeypatch.setattr(module, "find_mounts", lambda: [])
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / "backup"))
    page._save()
    assert not page.rows.get_children(), "the list was read again and found nothing"
    assert f"ERROR: {app.t(f'{machine}_not_mounted')}" in app.log_view.get("1.0", "end")


def test_the_stories_window_follows_the_language(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    app.language_var.set("fr")
    app._relabel()
    _listed(page)
    assert page.window.title() == i18n.text("fr", "stories_window")
    assert page.window.title() != i18n.text("fr", "stories_list"), "the window is named, the button asks for it"
    assert page.rows.heading("name")["text"] == i18n.text("fr", "stories_name")
    assert page.rows.heading("origin")["text"] == i18n.text("fr", "stories_origin")
    assert page.rows.heading("size")["text"] == i18n.text("fr", "stories_size")
    assert page.all_button.cget("text") == i18n.text("fr", "stories_all")
    assert page.save_button.cget("text") == i18n.text("fr", "stories_save")
    assert page.backup_button.cget("text") == i18n.text("fr", "stories_backup_flam")
    assert page.delete_button.cget("text") == i18n.text("fr", "stories_delete")
    assert page.space_line.cget("text") == i18n.text("fr", "stories_space").format(
        card=tmp_path / "FLAM", size="4.0 MB"
    )


def test_the_stories_window_is_rebuilt_when_the_machine_changes(app: gui.App, monkeypatch, tmp_path) -> None:
    flam = _stories_window(app, monkeypatch, tmp_path, "flam")
    flam.window.withdraw()
    lunii = _stories_window(app, monkeypatch, tmp_path, "lunii")
    assert lunii is not flam, "a Lunii list is not a Flam list"
    assert lunii.machine == "lunii"
    assert lunii.rows.get_children(), "and it read the Lunii, not the Flam"
    app.format_var.set("flam")
    app._show_formats()
    app._open_stories()
    app.root.update()
    assert app.stories_windows["flam"] is flam, "one window per machine, not one per click"
    assert flam.window.winfo_viewable(), "and the Flam window came back where it stood"


def test_the_stories_list_asks_the_card_for_the_window_language(app: gui.App, monkeypatch, tmp_path) -> None:
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    asked: list = []

    def stories(_root, language=None):
        asked.append(language)
        return _two_stories("flam")

    monkeypatch.setattr(gui.CARD_DEVICES["flam"], "stories", stories)
    app.language_var.set("fr")
    page.refresh()
    _listed(page)
    assert asked == ["fr"]


def test_the_story_names_follow_the_window_language(app: gui.App, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(gui.settings, "data_dir", lambda: tmp_path / "cache")
    gui.story_names._write(
        {"daaa7c6b-1111-2222-3333-444444444444": {"title": "Treasure", "locales": {"fr_FR": "Le trésor"}}}
    )
    page = _stories_window(app, monkeypatch, tmp_path, "flam")
    monkeypatch.setattr(
        gui.CARD_DEVICES["flam"],
        "stories",
        lambda _root, language=None: [
            gui.flam_device.Story(story.uuid, gui.story_names.title(story.uuid, language), story.bytes)
            for story in _two_stories("flam")
        ],
    )

    page.refresh()
    _listed(page)
    assert page.rows.item(page.rows.get_children()[0], "values")[1] == "Treasure"
    app.language_var.set("fr")
    page.relabel()
    _listed(page)
    assert page.rows.item(page.rows.get_children()[0], "values")[1] == "Le trésor"
    assert page.rows.item(page.rows.get_children()[1], "values")[1] == app.t("story_name_unknown")


def test_the_options_page_says_no_story_name_has_been_read(app: gui.App) -> None:
    page = gui.Options(app)
    page.grid.update()
    assert page.names_state.cget("text") == app.t("story_names_none")
    assert page.names_button.winfo_viewable(), "the page offers the button that reads them again"
    page.top.destroy()


def test_the_options_page_counts_the_names_the_machine_keeps(app: gui.App, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(gui.settings, "data_dir", lambda: tmp_path)
    gui.story_names._write({"a": {"title": "One"}, "b": {"title": "Two"}})
    written = gui.story_names.count()[1][:10]
    page = gui.Options(app)
    assert page.names_state.cget("text") == app.t("story_names_count").format(names=2, written=written)
    page.top.destroy()


def test_the_story_names_button_reads_both_lists_and_says_what_it_found(
    app: gui.App, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(gui.settings, "data_dir", lambda: tmp_path)
    monkeypatch.setitem(gui.story_names.FETCHERS, "official", lambda: {"u-1": {"title": "One"}})
    monkeypatch.setitem(gui.story_names.FETCHERS, "community", lambda: {"u-2": {"title": "Two"}})
    page = gui.Options(app)

    page._update_story_names()
    assert page.names_button.cget("text") == app.t("story_names_updating")
    _settled(app, page.names_button)
    assert app.t("story_names_found").format(official=1, community=1) in app.log_view.get("1.0", "end")
    assert page.names_state.cget("text") == app.t("story_names_count").format(
        names=2, written=gui.story_names.count()[1][:10]
    )
    page.top.destroy()


def test_the_window_reports_the_names_it_fetched_at_start(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.story_names, "ensure", lambda: {"official": 3, "community": 4})
    found = app.t("story_names_found").format(official=3, community=4)
    app._fetch_story_names()
    _settled_window(app, lambda: found in app.log_view.get("1.0", "end"), "the fetch never reported")


def test_an_mp3_pack_hides_the_picture_and_the_emulator(app: gui.App) -> None:
    """A plain player is given no cards, so the window has nothing to draw, nothing to
    preview, no cover to place and no card to letter."""
    app.root.update_idletasks()
    app.format_var.set("mp3")
    app._show_cover()
    assert not app.display_card.grid_info(), "the whole section has nothing to show for it"
    assert not app.crop_preview.grid_info(), "the picture frame and its knobs have nothing to show"
    assert not app.cover_card.grid_info(), "the pack carries no picture, so there is no cover to place"
    assert not app.osd_card.grid_info(), "and no card to letter"
    assert app.test_button.instate(["disabled"]), "there is no story to test"
    app.format_var.set("telmi")
    app._show_cover()
    app.root.update_idletasks()
    assert app.display_card.grid_info(), "and the section comes back for a story-teller"
    assert app.crop_preview.grid_info(), "with its frame"
    assert app.cover_card.grid_info(), "the cover and the card text under it"
    assert app.osd_card.grid_info()
    assert app.test_button.instate(["!disabled"])


def test_a_daisy_pack_hides_the_picture_and_the_emulator(app: gui.App) -> None:
    """A DAISY player reads the book off its own table of contents, so the window has
    no card to draw for it; the book's audio is still spoken where the pack has none,
    so the pattern stays in reach."""
    app.root.update_idletasks()
    app.format_var.set("daisy2")
    app._show_cover()
    assert not app.display_card.grid_info(), "the pack is read by the player's own outline"
    assert not app.crop_preview.grid_info(), "there is no screen to fit a cover into"
    assert app.test_button.instate(["disabled"]), "there is no story to test"
    app.options["announce"] = "snippet"
    app._show_announce()
    assert app.announce_box.instate(["!disabled"]), "a book with no audio is spoken"
    assert app.seconds_line.grid_info() == {}, "and there is no card to open on an extract"


def test_a_merlin_keeps_its_pictures_and_has_no_story_to_test(app: gui.App) -> None:
    """A Merlin export cuts its pictures to 128x128 and keeps its cover, so the Display
    section stays for it. Its story is a flat folder of audio whose menu lives in
    `playlist.bin`, which holds no graph for the drawn player to walk."""
    app.root.update_idletasks()
    app.format_var.set("merlin")
    app._show_cover()
    app.root.update_idletasks()
    assert app.display_card.grid_info(), "a Merlin card has pictures to fit"
    assert app.crop_preview.grid_info(), "with a screen to fit them into"
    assert app.cover_card.grid_info(), "and a cover of its own"
    assert app.osd_card.grid_info()
    assert app.test_button.instate(["disabled"]), "its export holds no story graph to play"


def test_the_negative_is_offered_for_the_grey_screen_only(app: gui.App) -> None:
    """A colour screen has nothing to turn inside out, so it is not shown a box for it."""
    assert app.negative_box not in app.crop_side.pack_slaves(), "a colour player has no negative to tick"
    assert app.negative_hint not in app.crop_side.pack_slaves(), "nor a sentence explaining one"
    app.format_var.set("lunii")
    app._show_negative()
    app.root.update()
    assert app.negative_box in app.crop_side.pack_slaves(), "the B/W Lunii can be read the other way round"
    assert app.negative_hint in app.crop_side.pack_slaves()
    assert app.negative_box.instate(["!disabled"])
    assert app.negative_box.winfo_rooty() > app.cover_search_button.winfo_rooty(), (
        "under the two words a search is made from"
    )
    app.format_var.set("lunii-pk")
    app._show_negative()
    assert app.negative_box not in app.crop_side.pack_slaves(), "a Commercial PK keeps its colours"


def test_the_cover_tools_are_offered_for_the_grey_screen_only(app: gui.App) -> None:
    """The models redraw a picture in three tones on black, which is a grey Lunii card's
    own look: a colour output has nothing for them to draw."""
    assert app.ai_cover_frame not in app.crop_side.pack_slaves(), "a colour player has no cover to redraw"
    assert app.ai_cover_hint not in app.crop_side.pack_slaves()
    app.format_var.set("lunii")
    app._show_cover_tools()
    app.root.update()
    assert app.ai_cover_frame in app.crop_side.pack_slaves(), "the grey card is the one they draw for"
    assert app.ai_cover_hint in app.crop_side.pack_slaves()
    assert app.ai_advanced_button.winfo_rooty() == app.ai_cover_button.winfo_rooty()
    assert app.ai_advanced_button.winfo_rootx() > app.ai_cover_button.winfo_rootx(), (
        "Advanced stands beside the button whose job it tunes"
    )
    app.format_var.set("lunii-pk")
    app._show_cover_tools()
    assert app.ai_cover_frame not in app.crop_side.pack_slaves(), "a Commercial PK keeps its colours"


@pytest.fixture()
def advanced(app: gui.App) -> gui.CoverAdvanced:
    window = gui.CoverAdvanced(app)
    try:
        yield window
    finally:
        if window.top.winfo_exists():
            window.top.destroy()


def _button(window: gui.CoverAdvanced, text: str) -> ttk.Button:
    for widget in _walk(window.grid):
        if isinstance(widget, ttk.Button) and widget.cget("text") == text:
            return widget
    raise AssertionError(f"the page has no {text!r} button")


def test_the_advanced_page_holds_one_slider_per_value_over_its_own_range(advanced: gui.CoverAdvanced) -> None:
    assert set(advanced.scales) == set(ombres.PARAMS)
    for name, param in ombres.PARAMS.items():
        scale = advanced.scales[name]
        assert (scale.cget("from"), scale.cget("to")) == (param.low, param.high)
        assert scale.get() == param.default
        assert advanced.numbers[name].cget("text") == (str(int(param.default)) if param.whole else f"{param.default:g}")


def test_a_slider_answers_on_the_step_its_value_moves_by(advanced: gui.CoverAdvanced) -> None:
    """A ttk.Scale stops anywhere along its line; the pipeline is given the step."""
    advanced.scales["blur"].set(1.3)
    advanced.scales["outline"].set(3.4)
    assert advanced.chosen()["blur"] == 1.5
    assert advanced.chosen()["outline"] == 3


def test_apply_changes_redraws_the_cover_with_the_values_as_they_stand(
    advanced: gui.CoverAdvanced, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A knob is answered by the picture it changes, not by a guess."""
    asked: list[dict] = []
    monkeypatch.setattr(advanced.app, "_ai_cover", lambda values=None: asked.append(values))
    advanced.scales["blur"].set(3.0)
    advanced.paint_var.set(False)
    _button(advanced, advanced.app.t("cover_apply")).invoke()

    assert asked == [dict(ombres.params(), blur=3.0, **{ombres.PAINT: False})]
    assert advanced.app.options["cover_params"] == asked[0]
    assert advanced.app.options["cover_scenes"] is False


def test_the_advanced_page_puts_every_value_back_where_it_started(
    advanced: gui.CoverAdvanced, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A knob dragged too far is not worth closing the page for: one button puts every
    value back on the one the pipeline was tested with, and redraws with it."""
    asked: list = []
    monkeypatch.setattr(advanced.app, "_ai_cover", lambda values=None: asked.append(values))
    advanced.scales["blur"].set(4.5)
    advanced.scales["outline"].set(9)
    advanced.paint_var.set(False)
    _button(advanced, advanced.app.t("cover_reset")).invoke()

    assert advanced.chosen() == ombres.params()
    assert advanced.numbers["blur"].cget("text") == "1"
    assert advanced.numbers["outline"].cget("text") == "3"
    assert advanced.app.options["cover_params"] == ombres.params()
    assert asked == [ombres.params()]


def test_the_second_tick_stands_only_for_a_pack_that_carries_its_own_pictures(app: gui.App) -> None:
    """A story built from a book draws every card over the cover this page already redrew,
    so it is not asked whether that cover should be redrawn a second time."""

    def ticks(page: gui.CoverAdvanced) -> set[str]:
        return {w.cget("text") for w in _walk(page.grid) if isinstance(w, ttk.Checkbutton)}

    plain = gui.CoverAdvanced(app)
    try:
        assert ticks(plain) == {app.t("cover_paint")}, "a book has no picture of its own per part"
    finally:
        plain.top.destroy()

    app._own_scenes = True
    scenes = gui.CoverAdvanced(app)
    try:
        assert ticks(scenes) == {app.t("cover_paint"), app.t("cover_scenes")}
        assert scenes.scenes_var.get() is False
    finally:
        scenes.top.destroy()


def test_the_card_s_words_are_greyed_for_the_card_that_draws_the_number_alone(app: gui.App) -> None:
    """A Lunii card carries the part's number alone, so every field that letters it is
    an answer with nothing to answer for."""
    app.format_var.set("lunii")
    app._show_card_text()
    assert app.card_text_box.instate(["disabled"]), "a Lunii card draws no word beside its number"
    assert app.card_title_box.instate(["disabled"]), "nor the part's own title"
    assert app.card_number_at_box.instate(["disabled"]), "and no lettered line to place"
    assert app.card_title_at_box.instate(["disabled"])
    assert str(app._labels["card_text_label"].cget("foreground")) == gui.MUTED
    assert str(app._labels["card_at_label"].cget("foreground")) == gui.MUTED

    app.format_var.set("telmi")
    app._show_card_text()
    assert app.card_text_box.instate(["!disabled"]), "a Telmi card letters its own lines"
    assert app.card_number_at_box.instate(["!disabled"])
    assert str(app._labels["card_text_label"].cget("foreground")) == gui.INK
    assert str(app._labels["card_at_label"].cget("foreground")) == gui.INK


def test_the_crop_knobs_stand_beside_the_frame(app: gui.App) -> None:
    """The choice is made on the picture, so what changes it sits next to it: the three
    things a drag cannot do, how far in, how wide, and how far apart the greys are."""
    app.root.update()
    frame, side = app.crop_frame, app.crop_side
    gap = side.winfo_x() - (frame.winfo_x() + frame.winfo_width())
    assert 0 <= gap <= 24, "the knobs stand next to the frame, not in the next column over"
    assert side.winfo_y() == frame.winfo_y(), "the top of the frame is where they start"
    assert app.crop_zoom_in.master.master is side, "the zoom stands on it"
    assert app.crop_aspect_in.master.master is side, "and the shape row on its own line under it"
    assert app.crop_aspect_in.winfo_rooty() > app.crop_zoom_in.winfo_rooty()
    assert app.crop_aspect_out.winfo_rootx() == app.crop_zoom_out.winfo_rootx()
    assert app.crop_aspect_in.winfo_rootx() == app.crop_zoom_in.winfo_rootx(), (
        "the two rows share their columns, so the buttons stand in one line"
    )
    assert app.contrast_box.master.master.master is side, "and the contrast too"
    assert app.luminosity_box.master.master is app.contrast_box.master.master, (
        "the luminosity stands on the same line as the contrast"
    )
    assert app.luminosity_box.winfo_rooty() == app.contrast_box.winfo_rooty()
    assert app.luminosity_box.winfo_rootx() > app.contrast_box.winfo_rootx()
    assert app.negative_box.master is side, "the inversion stands with the knobs that change the picture"
    typed = [w for w in _walk(app.crop_zoom_out.master) if isinstance(w, (ttk.Entry, ttk.Spinbox))]
    assert typed == [], "both knob rows are stepped, and neither number is typed into"
    assert app.crop_zoom_out.winfo_rootx() < app.crop_zoom_label.winfo_rootx() < app.crop_zoom_in.winfo_rootx(), (
        "the number stands between the two steps that reach it"
    )
    assert app.crop_zoom_label.winfo_rootx() == app.crop_aspect_label.winfo_rootx(), (
        "the zoom number is written where the shape number is"
    )
    beside = {w for w in _walk(side) if isinstance(w, (ttk.Button, ttk.Checkbutton))}
    assert beside == {
        app.crop_zoom_out,
        app.crop_zoom_in,
        app.crop_aspect_out,
        app.crop_aspect_in,
        app.osd_box,
        app.cover_search_button,
        app.negative_box,
        app.ai_cover_button,
        app.cover_back_button,
        app.cover_next_button,
        app.ai_advanced_button,
        app.cover_original_box,
    }, "the keep-the-pictures tick, the two zoom steps, the two shape steps, the OSD tick, " \
       "the search the two words feed, the inversion and the cover tools stand there"
    assert app.cover_search_button.master.master is side, "the words and their button stand on the same column"
    assert app.cover_audio_original_box.master is app.audio_card.head, (
        "the keep-the-sounds tick moved to the card whose answer it empties"
    )


def test_the_window_asks_about_the_audio_the_screen_and_the_parts_in_three_cards(app: gui.App) -> None:
    """Three cards, because the three questions are different: what a card says, what
    the teller's screen shows, and which parts of the book the story is made of."""
    main = [app.audio_card, app.display_card, app.chapters_card]
    assert [card.key for card in main] == ["page_audio", "page_display", "chapters"]
    assert [card.cget("text") for card in main] == [
        app.t("page_audio"),
        app.t("page_display"),
        app.t("chapters"),
    ]
    assert all(card.master is app.audio_card.master for card in main), "the three stand in one column"
    assert [app.cover_card.key, app.osd_card.key] == ["cover_section", "card_text_section"]
    assert app.cover_card.master is app.display_card.body, "the cover folds under the Display card"
    assert app.osd_card.master is app.display_card.body, "and so does the card's lettering"

    def card_of(widget) -> str:
        while widget is not app.root:
            for name in ("audio_card", "display_card", "chapters_card"):
                if widget is getattr(app, name):
                    return name.removesuffix("_card")
            widget = widget.master
        return "outside"

    for name in ("announce_box", "seconds_box"):
        assert card_of(getattr(app, name)) == "audio", f"{name} is an audio choice"
    assert card_of(app.speech.engine_box) == "audio", "the engine is an audio choice"
    for name in ("crop_frame", "contrast_box", "cover_entry_box", "card_text_box", "negative_box"):
        assert card_of(getattr(app, name)) == "display", f"{name} is a display choice"
    for name in ("cut_box", "chapters_table", "autoplay_box", "pause_box"):
        assert card_of(getattr(app, name)) == "chapters", f"{name} is a chapter choice"
    assert card_of(app.format_box) == "outside", "the machine the story is for is not one of the three"


def test_the_play_settings_stand_on_the_chapter_line(app: gui.App) -> None:
    """Autoplay and the pause say how the parts play one after the other, so they stand
    with the cut, on the line the card keeps in sight when it is folded."""
    head = app.chapters_card.head
    for name in ("cut_box", "autoplay_box", "pause_box"):
        assert getattr(app, name).master is head, f"{name} stands on the line that never folds"
    rows = {str(box.grid_info()["row"]) for box in (app.cut_box, app.autoplay_box, app.pause_box)}
    assert rows == {"1"}, "one line, beside one another"


def test_the_parts_are_drawn_inside_the_chapters_card(
    app: gui.App, three_chapters, tmp_path
) -> None:
    """Opening the chapters card draws the table in the card itself, and shutting it
    gives up the pack and the part it was listening to."""
    pack = tmp_path / "pack.zip"
    pack.write_bytes(b"")
    app.pack_var.set(str(pack))

    app.chapters_card.toggle()
    page = app.chapter_list
    assert page is not None, "opening the card reads the pack"
    assert page.frame.master is app.chapters_table
    assert app.chapters_table.master is app.chapters_card.body, "the table is in the card, not a window"
    assert page.rows.grid_info(), "the table stands in the card's body"

    hint = app._labels["chapters_hint"]
    assert int(hint.grid_info()["row"]) > int(app.chapters_table.grid_info()["row"]), (
        "the help reads under the table it is about"
    )

    app.chapters_card.toggle()
    assert app.chapter_list is None, "shutting the card gives the pack up"
    assert not page.frame.winfo_exists(), "and the table with it"


def test_a_card_folds_away_under_its_own_title(app: gui.App) -> None:
    """The window opens with every section shut, so the whole window fits the screen it
    opens on; a section's fields are there, only hidden under the line that names it."""
    card = app.audio_card
    assert not card.open and card.body.winfo_manager() == "", "the window opens with the cards shut"
    assert card.mark.cget("text") == "+"

    card.toggle()
    assert card.body.winfo_manager() == "pack", "the fields under the title are shown"
    assert card.mark.cget("text") == "−"

    card.toggle()
    assert card.body.winfo_manager() == "", "and folded away again"


def test_the_fold_button_is_a_bordered_button(app: gui.App) -> None:
    """The mark is aimed at, so it is a button with a border of its own and not a
    character written into the card's title."""
    mark = app.audio_card.mark
    assert mark.grid_info(), "it stands at the end of the card's own line"
    assert mark.cget("style") == "Fold.TButton"

    def themed(option: str) -> str:
        return str(app.root.tk.call("ttk::style", "configure", "Fold.TButton", option))

    assert themed("-relief") == "solid", "the mark has a contour of its own"
    assert int(themed("-borderwidth")) == 1
    assert app.audio_card.cget("text") == app.t("page_audio"), "the title carries no mark"


def test_the_title_band_is_what_opens_a_card(app: gui.App) -> None:
    app.audio_card.event_generate("<Button-1>")
    assert app.audio_card.open, "the line that names the section is the thing you press"
    app.audio_card.event_generate("<Button-1>")
    assert not app.audio_card.open


def test_a_field_inside_an_open_card_does_not_fold_it(app: gui.App) -> None:
    """A click on one of the card's own fields is a click on the field."""
    app.audio_card.open_body()
    app.speech.advanced.open_body()
    app.root.update()
    app.speech.engine_box.event_generate("<Button-1>")
    assert app.audio_card.open


def test_opening_a_card_keeps_the_other_cards_open(app: gui.App) -> None:
    """Two sections open at once is what the window is for: nothing the user opened is
    folded away to make room for the one they are opening now."""
    app.audio_card.open_body()
    app.chapters_card.open_body()

    app.display_card.toggle()

    assert app.display_card.open and app.audio_card.open and app.chapters_card.open


def test_sections_taller_than_the_screen_are_scrolled_not_cut(app: gui.App, monkeypatch) -> None:
    """The window stops at the edge of the screen and the sections move inside it. A
    window taller than the screen loses the buttons at its bottom, and on Windows 10 it
    cannot be dragged far enough up to bring them back."""
    asked: list[str] = []
    monkeypatch.setattr(app.root, "geometry", lambda spec="": asked.append(spec))
    monkeypatch.setattr(app._cards, "winfo_reqheight", lambda: 4000)

    app._fit_window()

    width, height = asked[-1].split("+")[0].split("x")
    assert int(height) <= app.root.winfo_screenheight(), "the window never hangs past an edge"
    assert int(width) <= app.root.winfo_screenwidth()
    assert app._cards_bar.winfo_manager() == "grid", "what does not fit is reached with the bar"


def test_the_bar_stands_only_when_the_sections_do_not_fit(app: gui.App) -> None:
    """A bar with nothing to reach is a strip of the window doing nothing."""
    app.root.update()
    assert app._cards_bar.winfo_manager() != "grid"


def test_the_bar_is_wide_enough_to_grab(app: gui.App) -> None:
    """clam draws a scrollbar exactly as thick as its arrows, and its own arrows are
    12 px: a 13 px bar on the edge of the window is easy to miss and hard to catch."""
    app._show_cards_bar(True)
    app.root.update()
    assert app._cards_bar.winfo_reqwidth() >= 1.5 * 13, "the bar is the thin one clam draws by default"


def test_the_whole_window_stands_on_the_scrollable_body(app: gui.App) -> None:
    """The top line, the three sections and the last line are one thing the wheel moves:
    a window shorter than what it carries reaches its last line by scrolling, instead of
    leaving some of the window out of the scroll and out of reach."""
    for widget in (app._head, app.audio_card, app.display_card, app.chapters_card, app.save_button):
        body = widget
        while body is not app.root and body is not app._cards_canvas:
            body = body.master
        assert body is app._cards_canvas, f"{widget!r} does not stand on the scrollable body"


def test_a_window_dragged_shorter_than_its_content_gets_the_bar_back(app: gui.App) -> None:
    """A window opened tall with its sections shut has nothing to reach, so it has no bar.
    Opened up and then dragged short, the same window has to reach the rest of what it
    carries: the size the user gave it stands, and the bar answers for the rest."""
    app.root.update()
    assert app._cards_bar.winfo_manager() != "grid"

    _open_every_card(app)
    _layout_settled(app)
    app.root.geometry(f"{app.root.winfo_width()}x{gui.MIN_HEIGHT}+0+0")
    app.root.update()

    assert app._cards_bar.winfo_manager() == "grid", "the short window never got a way down"
    assert app._cards_canvas.yview()[1] < 1.0, "its last line is still below the bottom edge"


def _open_every_card(app: gui.App) -> None:
    """All three sections open: together they are taller than the window, so there is
    something for the wheel to reach."""
    for card in (app.audio_card, app.display_card, app.chapters_card):
        if not card.open:
            card.toggle()
    app.root.update()


def test_the_wheel_moves_the_sections(app: gui.App) -> None:
    """One notch of the wheel moves the sections, wherever on them it lands. macOS
    reports a notch as 1 unit, Windows as 120, and X11 as buttons 4 and 5."""
    _open_every_card(app)
    before = app._cards_canvas.yview()[0]
    for notch in (
        types.SimpleNamespace(delta=-1, num=0),
        types.SimpleNamespace(delta=-120, num=0),
        types.SimpleNamespace(delta=0, num=5),
    ):
        app._wheel_cards(notch)
    app.root.update()
    assert app._cards_canvas.yview()[0] > before, "a notch on each platform moves it down"

    for notch in (
        types.SimpleNamespace(delta=1, num=0),
        types.SimpleNamespace(delta=120, num=0),
        types.SimpleNamespace(delta=0, num=4),
    ):
        app._wheel_cards(notch)
    app.root.update()
    assert app._cards_canvas.yview()[0] == before, "and back up again"


def test_the_wheel_on_the_cover_zooms_it_and_moves_nothing(app: gui.App) -> None:
    """The picture is the one thing the wheel is meant to change under the pointer: a
    notch on it is not a notch on the section it stands in."""
    _open_every_card(app)
    app._set_crop_zoom(0.5)
    app.root.update()
    zoomed = app._crop_zoom_value
    app.crop_frame.event_generate(
        "<Button-5>", x=app.crop_frame.winfo_width() // 2, y=app.crop_frame.winfo_height() // 2
    )
    app.root.update()
    assert app._crop_zoom_value != zoomed, "the cover changed size"
    assert app._cards_canvas.yview()[0] == 0.0, "the sections did not move"


def test_the_wheel_moves_the_window_from_the_things_standing_on_it(app: gui.App) -> None:
    """Almost all of the window is cards and their fields, not the canvas behind them:
    a notch on any of them has to move the window, or only the bar reaches its last line."""
    _open_every_card(app)
    app.root.geometry(f"{app.root.winfo_width()}x{gui.MIN_HEIGHT}+0+0")
    app.root.update()
    assert app._cards_canvas.yview()[1] < 1.0, "the short window has something below its edge"

    for widget in (app.chapters_card, app.crop_zoom_label):
        widget.event_generate("<Button-5>", x=4, y=4)
        app.root.update()

    assert app._cards_canvas.yview()[0] > 0.0, "a notch on a card or a field moved the window"


def test_a_notch_on_a_widget_the_wheel_already_moves_leaves_the_window_still(app: gui.App) -> None:
    """The log, a list and a slider take the wheel for themselves: a notch on one of them
    is spent there, and the window does not move as well."""
    _open_every_card(app)
    app.root.geometry(f"{app.root.winfo_width()}x{gui.MIN_HEIGHT}+0+0")
    app.root.update()

    for widget in (app.log_view, app.contrast_box):
        widget.event_generate("<Button-5>", x=4, y=4)
        app.root.update()

    assert app._cards_canvas.yview()[0] == 0.0, "the notch was spent on the widget under it"


def test_the_window_is_dragged_by_the_space_around_its_fields(app: gui.App, monkeypatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(app.root, "geometry", lambda spec="": asked.append(spec))

    app._paths_line.event_generate("<ButtonPress-1>", rootx=320, rooty=180)
    app._paths_line.event_generate("<B1-Motion>", rootx=320, rooty=180)
    app._paths_line.event_generate("<ButtonRelease-1>")

    assert asked and asked[-1].startswith("+"), "the line under the buttons is a handle"

    asked.clear()
    app.save_button.event_generate("<ButtonPress-1>", rootx=320, rooty=180)
    app.save_button.event_generate("<B1-Motion>", rootx=320, rooty=180)
    assert not asked, "a button is pressed, not held"


def test_the_window_is_dragged_past_the_top_of_the_screen(app: gui.App, monkeypatch) -> None:
    """The screen's own bar sits at y=0, so a window taller than the screen can never
    show what hangs above it. Its top edge is allowed past the top, keeping a strip on
    the screen to be taken hold of again."""
    app.root.geometry("1300x700")
    app.root.update()
    height = app.root.winfo_height()

    asked: list[str] = []
    monkeypatch.setattr(app.root, "geometry", lambda spec="": asked.append(spec))

    app._drag = (0, 0)
    app._move_drag(types.SimpleNamespace(x_root=0, y_root=120))
    assert int(asked[-1].split("+")[-1]) == 120, "a window moved down stays where it was put"

    app._move_drag(types.SimpleNamespace(x_root=0, y_root=-4000))
    y = int(asked[-1].split("+")[-1])
    assert y < 0, "the top edge goes above the top of the screen"
    assert y == app.DRAG_KEEP - height, "and a strip of the window stays on the screen"


def test_a_wheel_that_is_not_turning_draws_nothing(app: gui.App) -> None:
    """An idle wheel was a half-drawn arc standing in the corner permanently."""
    assert app.progress.find_all() == ()

    app.progress.start()
    assert app.progress.find_all(), "a turning wheel draws itself"
    app.progress.stop()
    assert app.progress.find_all() == (), "and stops drawing when the work is done"


def test_the_wheel_stands_as_tall_as_the_button_it_answers(app: gui.App) -> None:
    app.root.update()
    assert app.progress.winfo_height() >= app.save_button.winfo_height()
    assert app.progress.winfo_y() >= app.save_button.winfo_y()
    assert app.progress.winfo_width() >= app.progress.winfo_reqwidth(), "the wheel is not squeezed away"


def test_the_work_button_is_the_size_of_the_buttons_beside_it(app: gui.App) -> None:
    """Three buttons of three sizes in one row read as three different kinds of thing.
    The button that writes the story is told apart by its colour, not by being bigger."""
    app.root.update()
    heights = [app.test_button.winfo_height(), app.options_button.winfo_height(), app.save_button.winfo_height()]
    widths = [app.test_button.winfo_width(), app.options_button.winfo_width(), app.save_button.winfo_width()]
    assert max(heights) - min(heights) <= 2, "the three stand at one height"
    assert max(widths) - min(widths) <= 2, "and at one width"


def test_a_narrow_window_shrinks_the_gap_not_the_buttons(app: gui.App, monkeypatch) -> None:
    """The line that writes the story is the widest thing in the window. On a screen
    narrower than it asks for, the empty room before the wheel is what gives ground: the
    buttons and the wheel are what the user aims at, so they keep their size."""
    app.root.geometry("1300x700")
    app.root.update()
    wide = app.progress.winfo_rootx() - (app.save_button.winfo_rootx() + app.save_button.winfo_width())
    monkeypatch.setattr(app.root, "winfo_screenwidth", lambda: 900)
    app._fit_window()
    app.root.update()
    assert app.root.winfo_width() <= 900
    for name in ("test_button", "options_button", "save_button", "progress"):
        widget = getattr(app, name)
        assert widget.winfo_width() >= widget.winfo_reqwidth(), f"{name} keeps its size"
    narrow = app.progress.winfo_rootx() - (app.save_button.winfo_rootx() + app.save_button.winfo_width())
    assert narrow < wide, "the room before the wheel is what gives ground"


def test_a_small_screen_gives_the_buttons_their_own_line(app: gui.App, monkeypatch) -> None:
    """The top line carries the title card, the pick buttons and the story language. On a
    screen narrower than the line asks for, the buttons take a line of their own under the
    card: the card keeps the width its words need, and nothing the user aims at is pushed
    out of the window."""
    monkeypatch.setattr(app.root, "winfo_screenwidth", lambda: 1024)
    app._fit_window()
    app.root.update()
    assert app.bar.winfo_width() >= gui.BAR_MIN_WIDTH, "the card keeps its mark and its controls"
    picks = app._labels["browse_zip"].master
    for widget in (picks, app.story_language_box, app.log_button):
        assert widget.winfo_width() >= widget.winfo_reqwidth(), f"{widget.winfo_class()} keeps its size"
    assert picks.winfo_rooty() >= app.bar.winfo_rooty() + app.bar.winfo_height(), (
        "the buttons stand under the card, not over it"
    )
    assert picks.winfo_rootx() + picks.winfo_width() <= app.root.winfo_rootx() + app.root.winfo_width(), (
        "the buttons stay inside the window"
    )


def test_the_card_is_lettered_on_two_lines(app: gui.App) -> None:
    """The line the card shows first, then the line under it: the number out of the
    total, and the part's own name when it has one."""
    assert app.card_text_box.get() == app.card_text_names()[1], "the first line counts the parts"
    assert app.card_title_box.get() == app.card_title_names()[1], "the second line is the title"

    app.card_text_box.set(app.card_text_names()[0])
    app._choose_card_text()
    app.card_title_box.set(app.card_title_names()[0])
    app._choose_card_title()
    assert app.options["card_total"] is False
    assert app.options["card_title"] is False


def test_the_chapter_name_can_be_lettered_twice_as_big(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """The tick beside the Display text boxes doubles the name, on the card and on the
    preview, and it is only live while the card letters a name at all."""
    assert app.card_title_big_box.master is app.osd_card.body, "it stands with the boxes it sizes"
    assert not app.card_title_big_var.get(), "a card letters its name at the size of its own words by default"

    app.card_title_box.set(app.card_title_names()[0])
    app._choose_card_title()
    assert app.card_title_big_box.instate(["disabled"]), "a card lettering no name has no name to enlarge"
    app.card_title_box.set(app.card_title_names()[1])
    app._choose_card_title()
    assert not app.card_title_big_box.instate(["disabled"]), "and the tick answers once there is one"

    monkeypatch.setattr(
        app,
        "_cover_lookup",
        lambda *args: app.events.put(("pack", args[1], 23, "L'Aiguille creuse", "fr")),
    )
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app._find_cover()
    app._drain()

    size = (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height")))
    assert app._crop_osd[7] is False, "the preview was drawn at the small lettering"

    app.card_title_big_var.set(True)
    app._pick_card_title_big()
    assert app.options["card_title_big"] is True
    assert app.announce().title_big is True, "and the run is asked for it too"
    assert app._crop_osd[7] is True, "the preview was redrawn at the bigger lettering"
    assert app._crop_osd[1] == images.card_title("L'Aiguille creuse", size, True)


def test_the_card_can_be_lettered_by_its_number_alone(app: gui.App) -> None:
    """The word for the part is not wanted on every card: the box offers the number
    alone and the number over the total, beside the two worded shapes."""
    card = app.card_word().upper()
    assert app.card_text_names() == [f"{card} 1", f"{card} 1/20", "1", "1/20"]

    app.card_text_box.set("1/20")
    app._choose_card_text()
    assert app.options["card_word"] is False
    assert app.options["card_total"] is True
    assert app._card_text_index() == 3

    app.card_text_box.set("1")
    app._choose_card_text()
    assert app.options["card_word"] is False
    assert app.options["card_total"] is False
    assert app._card_text_index() == 2


def test_each_card_line_is_placed_by_its_own_box(app: gui.App) -> None:
    """Three bands down the card times three across it, offered to each lettered line."""
    assert app.card_at_names() == [app.t(f"card_at_{place}") for place in images.CARD_PLACES]
    assert app.card_number_at_box.get() == app.t("card_at_top_right")
    assert app.card_title_at_box.get() == app.t("card_at_top_left")

    app.card_number_at_box.set(app.t("card_at_bottom_centre"))
    app._choose_card_at("card_number_at")
    assert app.options["card_number_at"] == "bottom_centre"
    assert app._card_at() == ("bottom_centre", "top_left")


def test_the_second_line_is_never_offered_the_place_the_first_holds(app: gui.App) -> None:
    """Two lines lettered at one place draw on top of each other: the title box leaves
    the number's place out, and a number moved onto the title's place swaps the two."""
    assert app.t("card_at_top_right") not in app.card_title_at_box.cget("values")

    app.card_number_at_box.set(app.t("card_at_top_left"))
    app._choose_card_at("card_number_at")
    assert app.options["card_number_at"] == "top_left"
    assert app.options["card_title_at"] == "top_right", "the title line moves to where the number was"
    assert app.t("card_at_top_left") not in app.card_title_at_box.cget("values")


def test_the_title_line_is_greyed_when_the_card_letters_none(app: gui.App) -> None:
    app.card_title_box.set(app.card_title_names()[0])
    app._choose_card_title()
    assert app.options["card_title"] is False
    assert "disabled" in app.card_title_at_box.state()


def test_the_card_is_lettered_in_the_books_own_language(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The words on a card belong to the book, not to the language the window was
    opened in: a French book's card is lettered in French."""
    monkeypatch.setattr(
        app,
        "_cover_lookup",
        lambda *args: app.events.put(("pack", args[1], 23, "L'Aiguille creuse", "fr")),
    )
    app.language_var.set("en")
    app.options["language"] = "en"
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app._find_cover()
    app._drain()

    word = gui.LANGUAGES["fr"].card.upper()
    assert app.card_text_names() == [f"{word} 1", f"{word} 1/20", "1", "1/20"]


def test_the_story_says_where_it_stops_for_ok(app: gui.App) -> None:
    """Autoplay is asked beside the chapters it advances through, and what it pauses on
    is asked next to it - but only where a pause was asked for at all."""
    assert app.autoplay_box.cget("text") == app.t("opt_autoplay")
    assert app.pause_names() == [
        app.t(key) for key in ("pause_sentence", "pause_paragraph", "pause_chapter", "pause_never")
    ]
    assert app.pause_box.instate(["disabled"]), "without autoplay there is no pause to choose"

    app.autoplay_var.set(True)
    app._choose_autoplay()
    assert app.options["autoplay"] is True
    assert app.pause_box.instate(["!disabled"])

    app.pause_box.set(app.pause_names()[2])
    app._choose_pause()
    assert app.options["pause_after"] == "chapter"
    assert app.announce().pause_after == "chapter"


def test_a_book_cut_below_its_chapters_reads_on(app: gui.App, three_chapters, monkeypatch) -> None:
    """Nobody cuts a book to sentences to press OK at every one of them: a fine cut runs
    a chapter through and stops at its end."""
    sentences = Book(
        "Wesh la fee",
        tuple(Chapter(f"Phrase {n}", (AudioSegment(Path(f"/tmp/s{n}.mp3")),), group=n // 2) for n in (1, 2, 3)),
    )
    monkeypatch.setattr(
        gui, "extract", lambda pack, level="chapter": three_chapters if level == "chapter" else sentences
    )

    gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    assert app.options["autoplay"] is False
    app._choose_cut("sentence")
    assert app.options["autoplay"] is True
    assert app.autoplay_var.get() is True


def test_the_contrast_reaches_the_conversion(app: gui.App) -> None:
    """A cover picked out on a monitor is not the same picture on a teller's screen."""
    app.contrast_box.set(130)
    app._pick_contrast()
    assert app.options["card_contrast"] == 1.3
    assert app.announce().contrast == 1.3


def test_the_luminosity_reaches_the_conversion(app: gui.App) -> None:
    """A cover that is too dark for a teller's small screen is lifted by its own slider."""
    app.luminosity_box.set(120)
    app._pick_luminosity()
    assert app.options["card_luminosity"] == 1.2
    assert app.announce().luminosity == 1.2


def test_the_negative_reaches_the_conversion(app: gui.App, tmp_path, monkeypatch) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("lunii")
    app.negative_var.set(True)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][1]["negative"] is True


def test_the_words_on_screen_are_offered_for_the_two_screens_that_hold_a_sentence(app: gui.App) -> None:
    app.format_var.set("telmi")
    app._show_captions()
    assert app.captions_box.instate(["!disabled"]), "a Telmi screen holds a sentence"
    app.format_var.set("flam")
    app._show_captions()
    assert app.captions_box.instate(["!disabled"]), "so does the Flam's"
    app.format_var.set("lunii")
    app._show_captions()
    assert app.captions_box.instate(["disabled"]), "a Lunii screen is too small to read a sentence on"
    app.format_var.set("merlin")
    app._show_captions()
    assert app.captions_box.instate(["disabled"]), "and a Merlin card has no screen at all"


def test_the_capital_tick_follows_the_sentence_picture_tick(app: gui.App) -> None:
    """Capitals letter a sentence picture: with no sentence picture there is nothing to
    letter in capitals, and with no screen there is nothing to letter at all."""
    app.format_var.set("telmi")
    app.captions_var.set(False)
    app._show_captions()
    assert app.captions_upper_box.instate(["disabled"]), "no sentence picture, no capitals to draw"

    app.captions_var.set(True)
    app._show_captions()
    assert app.captions_upper_box.instate(["!disabled"])

    app.format_var.set("lunii")
    app._show_captions()
    assert app.captions_upper_box.instate(["disabled"])
    assert app.captions_var.get(), "the sentence tick is kept for the next Telmi run"


def test_the_capital_tick_reaches_the_conversion(app: gui.App, tmp_path, monkeypatch) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("telmi")
    app.captions_var.set(True)
    app._pick_captions()
    app.captions_upper_var.set(True)
    app._pick_captions_upper()
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()

    assert seen[0][1]["captions"] is True
    assert seen[0][1]["captions_upper"] is True


def test_the_capital_tick_is_left_off_with_the_sentence_picture_it_letters(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("telmi")
    app.captions_var.set(True)
    app._pick_captions()
    app.captions_upper_var.set(True)
    app._pick_captions_upper()
    app.captions_var.set(False)
    app._pick_captions()

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()

    assert seen[0][1]["captions"] is False
    assert seen[0][1]["captions_upper"] is False, "capitals alone draw no picture"


def test_the_words_on_screen_ask_for_one_sentence_per_part(app: gui.App, monkeypatch) -> None:
    monkeypatch.setattr(gui.settings, "save", lambda options: None)
    app.cut = "chapter"
    app.captions_var.set(True)
    app._pick_captions()
    assert app.cut == "sentence", "one picture per part is only worth drawing when each part is one"
    assert app.options["cut"] == "sentence", "and the choice is saved as the cut it needs"


def test_the_words_on_screen_recut_the_chapters_window_open_under_them(
    app: gui.App, three_chapters, monkeypatch
) -> None:
    monkeypatch.setattr(gui.settings, "save", lambda options: None)
    page = gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    page._measure = lambda: None
    assert app.chapter_list is page, "the window knows the list it has open"

    app.format_var.set("telmi")
    app.captions_var.set(True)
    app._pick_captions()

    assert page.cut == "sentence", "the window lists the parts the run will cut"
    assert app.cut_box.get() == app.t("cut_sentence"), "and the box above it shows that cut"

    second = gui.ChapterList(app, Path("/tmp/other.zip"), app.root)
    second._measure = lambda: None
    page._close()
    assert app.chapter_list is second, "an older window does not clear the one still open"

    second._close()
    assert app.chapter_list is None, "a closed window is not one to follow"


def test_the_words_on_screen_reach_the_conversion(app: gui.App, tmp_path, monkeypatch) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("telmi")
    app.captions_var.set(True)
    app._pick_captions()
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][1]["captions"] is True
    assert seen[0][0][7] == "telmi", "the format travels with it"


def test_the_words_on_screen_stay_off_for_a_machine_that_has_no_screen_for_them(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.format_var.set("telmi")
    app.captions_var.set(True)
    app._pick_captions()
    app.format_var.set("lunii")
    app._show_captions()
    app._pick_format()

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()

    assert seen[0][1]["captions"] is False, "the Lunii run is not refused for a tick it cannot honour"
    assert app.captions_var.get(), "the tick is kept for the next Telmi run"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_cover_is_drawn_under_the_crop_frame(app: gui.App, tmp_path) -> None:
    cover = tmp_path / "cover.png"
    cover.write_bytes(images.placeholder_png(300, 900))
    app.cover_var.set(str(cover))
    assert app.crop_frame.itemcget(app._crop_item, "image"), "the frame carries the cover"
    # A 300x900 cover under a 320x240 frame is drawn 320x960 to fill it, so the frame
    # shows 240 of its 960 lines; centred, it starts 360 lines in.
    frame = (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height")))
    drawn = (app._crop_photo.width(), app._crop_photo.height())
    assert drawn == (frame[0], round(900 * frame[0] / 300)), "the cover fills the frame's width"
    assert tuple(app.crop_frame.coords(app._crop_item)) == (
        0,
        -round((drawn[1] - frame[1]) / 2),
    ), "the frame sits in the middle of the cover"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_dragging_the_cover_moves_the_frame_it_crops(app: gui.App, tmp_path) -> None:
    cover = tmp_path / "cover.png"
    cover.write_bytes(images.placeholder_png(300, 900))
    app.cover_var.set(str(cover))
    before = app.crop_frame.coords(app._crop_item)

    app._move_crop(0, 100)

    after = app.crop_frame.coords(app._crop_item)
    assert after[1] > before[1], "the cover slides the way the pointer went"
    assert app.crop_var.get() == "", "a moved frame answers to no band"


def test_the_picture_itself_is_what_moves_the_frame(app: gui.App) -> None:
    """The frame is moved where it is seen: the pointer grabs the cover and drags it,
    so no control beside it has to say which way."""
    bound = app.crop_frame.bind()
    assert "<Button-1>" in bound, "the cover is grabbed"
    assert "<B1-Motion>" in bound, "and dragged"
    assert "<ButtonRelease-1>" in bound, "letting go ends the move"


def test_the_frame_is_drawn_before_a_cover_exists(app: gui.App) -> None:
    """The frame is the chosen player's screen: its shape is what a cover gets
    fitted to, so it is on screen from the start and not only once a cover is picked."""
    width = int(app.crop_frame.cget("width"))
    height = int(app.crop_frame.cget("height"))
    assert (width, height) == images.preview_size(app.format_var.get(), app._crop_width)
    assert app.crop_frame.cget("background") == images.band_colour("colour")
    assert not app.crop_frame.itemcget(app._crop_item, "image"), "no cover, so no picture"

    app.format_var.set("lunii")
    app._pick_format()
    assert (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height"))) == images.preview_size(
        "lunii", app._crop_width
    )
    assert app.crop_frame.cget("background") == images.band_colour("bw")


def test_the_crop_frame_keeps_the_players_own_shape(app: gui.App) -> None:
    """The frame is the chosen machine's screen, at a width the window can spare: a
    frame wider than any screen it previews made the window wider and taller than a
    laptop, and Tk cuts what hangs past the bottom instead of shrinking it."""
    scene = images.SCREENS[app.format_var.get()][0]
    width = int(app.crop_frame.cget("width"))
    height = int(app.crop_frame.cget("height"))
    assert width <= gui.CROP_WIDTH
    assert round(height / width) == round(scene[1] / scene[0]), "the frame is the screen's own shape"


def test_the_crop_frame_shrinks_on_a_short_screen(app: gui.App, monkeypatch) -> None:
    """Tk cuts what hangs past the bottom of the screen instead of shrinking the
    window, and the buttons and the log are what hangs there."""
    monkeypatch.setattr(app.root, "winfo_screenheight", lambda: 700)
    assert app._crop_room() == 700 - gui.CROP_ROOM
    monkeypatch.setattr(app.root, "winfo_screenheight", lambda: 300)
    assert app._crop_room() == gui.CROP_MIN, "the frame never shrinks past a usable preview"


def test_the_negative_turns_the_preview_inside_out(app: gui.App) -> None:
    """The preview is the card's own picture, so the room around it turns with it —
    and a player that shows colours has nothing to turn."""
    app.format_var.set("lunii")
    app._pick_format()
    plain = app.crop_frame.cget("background")

    app.negative_var.set(True)
    app._pick_negative()
    assert app.crop_frame.cget("background") == images.band_colour("bw", True)
    assert app.crop_frame.cget("background") != plain

    app.format_var.set("merlin")
    app._pick_format()
    assert app.crop_frame.cget("background") == images.band_colour("colour"), "a colour card has nothing to invert"


def test_the_crop_advice_sits_under_the_preview(app: gui.App) -> None:
    """The advice describes the frame it is read against, so it follows that frame's own
    bottom rather than the tallest thing in the row beside it."""
    frame, hint = app.crop_frame, app._labels["crop_hint"]
    app.root.update_idletasks()
    assert hint.master is frame.master, "the words are in the picture's own column"
    assert hint.winfo_y() >= frame.winfo_y() + int(frame.cget("height"))

    app.format_var.set("lunii")
    app._pick_format()
    app.root.update_idletasks()
    assert hint.winfo_y() >= frame.winfo_y() + int(frame.cget("height"))


def test_the_preview_carries_the_cards_own_words(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """A card is seen on the picture it will be drawn on: the preview shows the very
    lettering the exported cards will carry."""
    monkeypatch.setattr(
        app,
        "_cover_lookup",
        lambda *args: app.events.put(("pack", args[1], 23, "L'Aiguille creuse", "fr")),
    )
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app._find_cover()
    app._drain()

    size = (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height")))
    assert app.crop_frame.itemcget(app._osd_item, "image"), "the preview carries the card's words"
    assert app._crop_osd[:2] == (
        images.card_label("fr", 1, 23, True, True, size),
        images.card_title("L'Aiguille creuse", size),
    ), "the default card: number of total, and the part's own name"

    app.card_text_box.set(app.card_text_names()[0])
    app._choose_card_text()
    assert app._crop_osd[:2] == (
        images.card_label("fr", 1, 23, True, False, size),
        images.card_title("L'Aiguille creuse", size),
    )


def test_the_preview_follows_the_language_pinned_over_the_packs_own(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """A pack read as Portuguese: the language pinned on the story language box outranks
    that reading, and the lettering on the preview is the first place it shows."""
    monkeypatch.setattr(
        app,
        "_cover_lookup",
        lambda *args: app.events.put(("pack", args[1], 23, "L'Aiguille creuse", "pt")),
    )
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app._find_cover()
    app._drain()

    size = (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height")))
    assert app._crop_osd[0] == images.card_label("pt", 1, 23, True, True, size)

    app.story_language_box.set(app._story_language_label("fr"))
    app._choose_story_language()
    assert app._crop_osd[0] == images.card_label("fr", 1, 23, True, True, size), "the preview is redrawn"
    assert app.card_text_names()[0] == f"{i18n.LANGUAGES['fr'].card.upper()} 1", "and so are the words offered for the card"


def test_the_preview_letters_no_total_for_a_cut_that_has_none(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The part count and the names come from a chapter-level reading. A paragraph or
    sentence cut has neither, so its card carries its number rather than a wrong total."""
    monkeypatch.setattr(
        app,
        "_cover_lookup",
        lambda *args: app.events.put(("pack", args[1], 23, "L'Aiguille creuse", "fr")),
    )
    (tmp_path / "aiguille.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "aiguille.zip"))
    app.cut = app.options["cut"] = "sentence"
    app._find_cover()
    app._drain()

    size = (int(app.crop_frame.cget("width")), int(app.crop_frame.cget("height")))
    assert app._crop_osd[:2] == (images.card_label("fr", 1, 1, False, False, size), "")


def test_the_grey_preview_carries_a_number_alone(app: gui.App) -> None:
    """Every card of the grey player carries its number alone, so the preview does too."""
    app.format_var.set("lunii")
    app._pick_format()
    assert app._crop_osd[0] == "1"


def test_the_osd_box_takes_the_lettering_off_the_preview_and_back(app: gui.App) -> None:
    """The tick stands on the line that never folds, beside the frame it changes:
    unchecked the frame is the plain cover, checked again the number is redrawn."""
    assert app.osd_var.get(), "the card carries its OSD text by default"
    assert app.osd_box.master is app.crop_side, "the tick stands with the knobs beside the frame"
    assert app.crop_side.master is app.display_card.head, "on the line that never folds away"
    lettered = app._crop_osd[0]
    assert lettered, "the preview shows the number"

    app.osd_var.set(False)
    app._pick_card_osd()
    assert app._crop_osd[:2] == ("", ""), "the frame is the plain cover"
    assert str(app.card_text_box.cget("state")) == "disabled", "and the boxes have nothing to place"

    app.osd_var.set(True)
    app._pick_card_osd()
    assert app._crop_osd[0] == lettered, "the number is back without reopening anything"


def test_keeping_the_cover_takes_the_lettering_off_too(app: gui.App) -> None:
    """A number stamped over a picture we were asked to leave as it is would undo the
    keeping, so the lettering follows the cover instead of standing beside it."""
    assert app.osd_var.get() and app.announce().show_osd, "a cropped cover carries its number"

    app.cover_original_var.set(True)
    app._pick_cover_original()
    assert app.osd_var.get() is False, "the tick follows the cover"
    assert app.osd_box.instate(["disabled"]), "and it is not there to be re-ticked over a kept cover"
    assert app.announce().show_osd is False, "the exported cards carry no lettering"
    assert app._crop_osd[:2] == ("", ""), "and neither does the frame that shows them"

    app.cover_original_var.set(False)
    app._pick_cover_original()
    assert app.osd_var.get() is True, "cropping the cover again brings the number back"
    assert app.announce().show_osd is True


def _built_story_folder(root: Path) -> StoryPack:
    """A folder that is already a story: a cover, a card for each of its parts."""
    story = root / "story"
    (story / "images").mkdir(parents=True)
    cover = story / "cover.png"
    for picture in (cover, *(story / "images" / f"m{k}.png" for k in range(3))):
        picture.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 300)
    return StoryPack(root=story, layout="telmi", cover=cover)


def test_a_pack_that_is_already_a_story_keeps_what_it_carries(
    app: gui.App, three_chapters, tmp_path, monkeypatch
) -> None:
    """A pack that carries a card and a sound for every part is opened to be changed of
    format: a convertor converts, and does not redraw or re-record what it was given."""
    pack = _built_story_folder(tmp_path)
    monkeypatch.setattr(gui, "open_pack", lambda path: contextlib.nullcontext(pack))
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cover_original_var.get() is True, "the cover the pack carries is kept"
    assert app.cover_audio_original_var.get() is True, "and so is its sound"
    assert app.osd_var.get() is False, "and nothing is lettered over either"
    assert app.announce().show_osd is False


def _silent_story(app: gui.App, monkeypatch, root: Path, speaking: list[bool]) -> StoryPack:
    """The story folder above, read as a book whose parts speak - or keep silent - as listed."""
    pack = _built_story_folder(root)
    book = Book(
        "Le tresor de Calico Jack",
        tuple(
            Chapter(f"Part {n}", (AudioSegment(root / f"part{n}.mp3"),) if speaks else ())
            for n, speaks in enumerate(speaking, start=1)
        ),
    )
    monkeypatch.setattr(gui, "open_pack", lambda path: contextlib.nullcontext(pack))
    monkeypatch.setattr(gui, "extract", lambda pack, level="chapter": book)
    monkeypatch.setattr(gui.audio, "duration", lambda src: 12.5)
    return pack


def test_a_story_with_silent_stages_is_kept_as_it_is(app: gui.App, tmp_path, monkeypatch) -> None:
    """A Telmi interactive story has stages that carry no sound of their own: the screens
    that only offer a choice. A pack carrying a picture per part and a sound for the parts
    that speak is already a story, whatever its silent stages in between."""
    _silent_story(app, monkeypatch, tmp_path, [True, False, False, True])
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cover_original_var.get() is True, "the silent stages do not make it an unfinished pack"
    assert app.cover_audio_original_var.get() is True


def test_a_story_folder_carrying_no_sound_of_its_own_is_not_kept(app: gui.App, tmp_path, monkeypatch) -> None:
    """With no sound anywhere in it, the pack is not one to be kept: the converter is the
    one that has to make the sound it is missing."""
    _silent_story(app, monkeypatch, tmp_path, [False, False, False])
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cover_audio_original_var.get() is False


def _drawn_story_folder(root: Path, colour: str) -> StoryPack:
    """The same story, with pictures a window can draw: one colour per pack, so the cover
    of one pack is visibly not the cover of the next."""
    story = root / "story"
    (story / "images").mkdir(parents=True)
    cover = story / "cover.png"
    for picture in (cover, *(story / "images" / f"m{k}.png" for k in range(3))):
        images.Image.new("RGB", (640, 480), colour).save(picture)
    return StoryPack(root=story, layout="telmi", cover=cover)


def test_opening_a_second_pack_draws_the_cover_that_pack_carries(
    app: gui.App, three_chapters, tmp_path, monkeypatch
) -> None:
    """The preview shows the cover of the pack that was opened. The picture the frame held
    before belongs to the pack that went away, and is not left on screen for the next one."""
    def open_this(root: Path, colour: str, name: str) -> None:
        """Pick a pack the way the window does: drop what the last pack's lookup filled in,
        then read this one here instead of on the lookup's own thread."""
        story = _drawn_story_folder(root, colour)
        monkeypatch.setattr(gui, "open_pack", lambda _path: contextlib.nullcontext(story))
        app.pack_var.set(str(root / name))
        app._drop_lookup()
        app._cover_asked = "pack"
        app._cover_lookup(root / name, app._cover_job, app._cover_dest(app._cover_job), False)
        app._drain()

    open_this(tmp_path / "first", "#c0392b", "one.zip")
    own = app._own_pack_cover
    assert own is not None, "the cover the pack carries was found"
    assert app.cover_var.get() == str(own), "and it is the one in the Image box"
    assert app._crop_cover is not None and app._crop_cover[0] == str(own), "drawn from it"
    drawn = app._crop_cover[-1][0]

    open_this(tmp_path / "second", "#2980b9", "two.zip")

    assert app._own_pack_cover == own, "both packs' copies land on the same name"
    assert app.cover_var.get() == str(own), "so the Image box reads the same either way"
    assert app._crop_cover is not None and app._crop_cover[0] == str(own)
    assert app._crop_cover[-1][0] != drawn, "yet the frame was redrawn with the cover this pack carries"


def _kept_story(app: gui.App, monkeypatch, root: Path, colour: str) -> StoryPack:
    """The drawn story folder above, read as a book whose every part has a sound to play."""
    story = _drawn_story_folder(root, colour)
    book = Book(
        "Le tresor de Calico Jack",
        tuple(Chapter(f"Part {n}", (AudioSegment(root / f"part{n}.mp3"),)) for n in range(3)),
    )
    monkeypatch.setattr(gui, "open_pack", lambda _path: contextlib.nullcontext(story))
    monkeypatch.setattr(gui, "extract", lambda pack, level="chapter": book)
    return story


def test_the_preview_fills_the_target_screen_with_the_picture_the_pack_carries(
    app: gui.App, three_chapters, tmp_path, monkeypatch
) -> None:
    """The frame is the Flam's own screen, and the picture under it is a Telmi story's own,
    kept as it was carried: it covers the whole of that screen, the way the card the run
    writes will."""
    _kept_story(app, monkeypatch, tmp_path, "#c0392b")
    app.format_var.set("flam")
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cover_original_var.get() is True, "the pack is kept, so its picture is the one shown"
    assert app._crop_cover is not None
    assert app._crop_cover[8] == "stretch", "the picture kept from the pack fills the Flam screen"
    assert app._crop_cover[-1][1] == images.preview_size("flam", app._crop_width), "at that screen's own shape"


def test_a_cover_named_in_the_user_s_place_is_framed_onto_the_target_screen(
    app: gui.App, three_chapters, tmp_path, monkeypatch
) -> None:
    """The keeping is what decides the fill. Point the Image box at a photograph of your
    own and the frame crops it onto the screen rather than distorting it - and the preview
    shows that crop, not the one the pack would have had."""
    _kept_story(app, monkeypatch, tmp_path, "#c0392b")
    app.format_var.set("flam")
    _read_pack(app, tmp_path / "pack.zip")

    named = tmp_path / "photograph.png"
    images.Image.new("RGB", (600, 300), "#2980b9").save(named)
    app.cover_original_var.set(False)
    app.cover_var.set(str(named))

    assert app._crop_cover is not None
    assert app._crop_cover[8] == "crop", "a photograph is framed, not stretched"
    frame = images.preview_size("flam", app._crop_width)
    width, height = app._crop_cover[-1][1]
    assert width > frame[0] and height == frame[1], "the picture runs past the frame where the card will cut it"


def test_a_pack_that_carries_nothing_of_its_own_is_asked_to_make_it(
    app: gui.App, three_chapters, tmp_path
) -> None:
    """The two ticks are there to make what a pack is missing. A pack that carries
    neither cards nor its own cover starts with them off, not left over from the last."""
    _read_pack(app, tmp_path / "pack.zip")

    assert app.cover_original_var.get() is False
    assert app.cover_audio_original_var.get() is False
    assert app.osd_var.get() is True, "and its cards are lettered, as always"


def test_the_zoom_and_a_moved_frame_reach_the_conversion(app: gui.App, monkeypatch, tmp_path) -> None:
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app._crop_zoom_value = 2.0
    app._crop_focus = (0.2, 0.8)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0][1]["zoom"] == 2.0
    assert seen[0][1]["focus"] == (0.2, 0.8)


def test_the_shape_row_steps_the_cover_wider_and_narrower(app: gui.App, monkeypatch, tmp_path) -> None:
    """The two buttons reshape the cover against the frame a notch at a time, stop at their
    two ends, and the number they reach is the one the run is asked for."""
    seen: list = []
    monkeypatch.setattr(gui, "convert", lambda *args, **kwargs: seen.append(kwargs) or 0)
    monkeypatch.setattr(gui.settings, "save", lambda options: None)

    app.root.update()
    assert app.crop_aspect_in.winfo_ismapped(), "the row is on the line that never folds away"
    assert app.crop_aspect_var.get() == "100%", "it starts on the frame's own shape"

    app.crop_aspect_in.invoke()
    assert app._crop_aspect_value == pytest.approx(1 + images.ASPECT_STEP), "one notch wider"
    assert app.crop_aspect_var.get() == "105%", "and the label reads that notch"
    app.crop_aspect_out.invoke()
    assert app._crop_aspect_value == pytest.approx(1.0), "the same notch back off it"

    for _ in range(40):
        app.crop_aspect_in.invoke()
    assert app._crop_aspect_value == images.MAX_ASPECT, "the row stops at its ceiling"
    assert app.crop_aspect_var.get() == "200%"
    for _ in range(60):
        app.crop_aspect_out.invoke()
    assert app._crop_aspect_value == images.MIN_ASPECT, "and at its floor"
    assert app.crop_aspect_var.get() == "50%"

    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._start()
    app._drain()
    assert seen[0]["aspect"] == images.MIN_ASPECT, "the number reached is the one the run uses"


def test_a_pack_the_window_cannot_open_is_reported(app: gui.App, monkeypatch) -> None:
    def refuse(path: Path):
        raise DaisyPackError("no DAISY pack in that folder")

    monkeypatch.setattr(gui, "open_pack", refuse)
    gui.ChapterList(app, Path("/tmp/pack.zip"), app.root)
    assert "no DAISY pack" in app.log_view.get("1.0", "end")


def test_the_chapters_button_needs_a_pack_first(app: gui.App) -> None:
    app._open_chapters()
    assert "choose a DAISY pack first" in app.log_view.get("1.0", "end")


def _story_folder(root: Path) -> Path:
    """A story folder as a run leaves one, with a picture Tk can actually decode."""
    (root / "images").mkdir(parents=True)
    (root / "audios").mkdir()
    (root / "images" / "m0.png").write_bytes(images.placeholder_png(320, 240, style="colour"))
    (root / "images" / "m1.png").write_bytes(images.placeholder_png(320, 240, style="colour"))
    (root / "audios" / "c0.mp3").write_bytes(b"ID3")
    (root / "audios" / "c1.mp3").write_bytes(b"ID3")
    (root / "nodes.json").write_text(
        json.dumps(
            {
                "startAction": {"action": "m", "index": 0},
                "stages": {
                    "m0": {
                        "image": "m0.png",
                        "audio": None,
                        "ok": {"action": "s0", "index": 0},
                        "home": None,
                        "control": {"ok": True, "home": True, "autoplay": False},
                    },
                    "s0": {
                        "image": None,
                        "audio": "c0.mp3",
                        "ok": {"action": "m", "index": 1},
                        "home": {"action": "m", "index": 0},
                        "control": {"ok": False, "home": True, "autoplay": True},
                    },
                    "m1": {
                        "image": "m1.png",
                        "audio": None,
                        "ok": {"action": "s1", "index": 0},
                        "home": None,
                        "control": {"ok": True, "home": True, "autoplay": False},
                    },
                    "s1": {
                        "image": None,
                        "audio": "c1.mp3",
                        "ok": None,
                        "home": {"action": "m", "index": 1},
                        "control": {"ok": False, "home": True, "autoplay": True},
                    },
                },
                "actions": {
                    "m": [{"stage": "m0"}, {"stage": "m1"}],
                    "s0": [{"stage": "s0"}],
                    "s1": [{"stage": "s1"}],
                },
            }
        ),
        encoding="utf-8",
    )
    (root / "metadata.json").write_text(json.dumps({"title": "The book"}), encoding="utf-8")
    return root


def _clips(monkeypatch) -> list[tuple[str, float]]:
    """Record every clip the emulator asked for, and where in it it asked to start."""
    started: list[tuple[str, float]] = []

    def open_clip(path: Path, resume: float = 0.0):
        started.append((path.name, resume))
        return _Player(path)

    monkeypatch.setattr(gui.chapters, "open_preview", open_clip)
    return started


def test_the_emulator_window_walks_the_story_it_is_shown(
    app: gui.App, tmp_path: Path, monkeypatch
) -> None:
    """The window reads the folder the last run left and answers with the machine's
    own buttons: OK moves on, Back goes back."""
    started = _clips(monkeypatch)
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        assert window.current == "m0"
        assert window.photo is not None, "the chapter card is drawn"
        assert window.lit("ok")

        window._press("ok")
        assert window.current == "s0"
        assert [clip for clip, _ in started] == ["c0.mp3"]

        window._press("home")
        assert window.current == "m0"
    finally:
        window._close()


def test_the_emulator_screen_is_the_screen_the_story_was_drawn_for(app: gui.App, tmp_path: Path) -> None:
    """A Flam story's cards are 320x212, a Lunii's 320x240 and a Telmi's 640x480. The
    window draws its screen at the shape the story's own pictures have, blown up by
    whole pixels, so the card a story opens on fills the screen it is shown on."""
    folder = _story_folder(tmp_path / "the book")
    for name in ("title.png", "images/m0.png"):
        (folder / name).write_bytes(images.placeholder_png(320, 212, style="colour"))
    window = gui.Emulator(app, folder)
    try:
        assert (window.SCREEN_WIDTH, window.SCREEN_HEIGHT) == (640, 424), "the Flam screen, doubled"
        assert window.photo is not None
        assert (window.photo.width(), window.photo.height()) == (640, 424), "and the card fills it"
    finally:
        window._close()

    telmi = _story_folder(tmp_path / "the other book")
    (telmi / "title.png").write_bytes(images.placeholder_png(640, 480, style="colour"))
    other = gui.Emulator(app, telmi)
    try:
        assert (other.SCREEN_WIDTH, other.SCREEN_HEIGHT) == (640, 480), "a Telmi story keeps its own screen"
    finally:
        other._close()


def test_the_emulator_keys_carry_the_machine_s_words(app: gui.App, tmp_path: Path) -> None:
    """The keys carry the player's words, not the graph's: the key the graph calls
    `home` is Back, the one that holds a clip is Play / pause, and the two side keys
    are the chapter keys. A caption that still reads `emu_ok` is a label that never
    went through the translation."""
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        assert [window.caption(key) for key in ("up", "down", "ok", "pause", "home")] == [
            "Chapters",
            "Chapters",
            "OK",
            "Play / pause",
            "Back",
        ]
    finally:
        window._close()


def test_a_key_the_stage_switched_off_does_nothing(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """A dimmed key is a key the machine ignores, and the window says so on its face."""
    _clips(monkeypatch)
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        window._press("ok")
        assert window.current == "s0"
        assert not window.lit("ok"), "the chapter switched its own OK off"
        window._press("ok")
        assert window.current == "s0"
    finally:
        window._close()


def test_a_chapter_keeps_its_card_then_leaves_the_screen_dark(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """A chapter has no picture of its own, so it is read from the card it came from:
    that card stays up while the clip runs, then the screen goes dark until a key."""
    _clips(monkeypatch)
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        window._press("ok")
        assert window.photo is not None, "the card it is being read from is still up"
        assert window._fade is not None, "and it is timed"

        window._dark()
        assert window.photo is None
        assert window.face.find_withtag("picture") == (), "the screen is its own dark"
    finally:
        window._close()


def test_pause_holds_the_clip_and_the_next_press_picks_it_up(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """Pause stops the sound where it is, and the same key starts it again from there."""
    started = _clips(monkeypatch)
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        window._press("ok")
        assert window.lit("pause")

        window.started = time.monotonic() - 4
        window._press("pause")
        assert window.player is None
        assert window.heard == pytest.approx(4, abs=0.5)
        assert window.lit("pause"), "the key stays lit so the clip can be picked up"

        window._press("pause")
        assert window.player is not None
        assert started[-1] == ("c0.mp3", pytest.approx(4, abs=0.5))
    finally:
        window._close()


def test_the_side_keys_step_from_one_chapter_to_the_next(app: gui.App, tmp_path: Path, monkeypatch) -> None:
    """The two side keys are the chapter keys: on a card they step to the neighbouring
    card, on a chapter's clip to the neighbouring clip, and the key with no chapter on
    that side is left dark."""
    started = _clips(monkeypatch)
    window = gui.Emulator(app, _story_folder(tmp_path / "the book"))
    try:
        assert window.lit("down") and not window.lit("up"), "the first chapter has nothing behind it"
        window._press("up")
        assert window.current == "m0"

        window._press("down")
        assert window.current == "m1", "the card steps to the card after it"
        assert window.lit("up") and not window.lit("down"), "and the last chapter has nothing ahead"

        window._press("ok")
        assert window.current == "s1"
        window._press("up")
        assert window.current == "s0", "a chapter's clip steps back to the chapter before it"
        assert [clip for clip, _ in started] == ["c1.mp3", "c0.mp3"]
    finally:
        window._close()


def _played_app(app: gui.App, tmp_path: Path, monkeypatch) -> list[Path]:
    """Give the app a converter that only writes a story where it is told to, press
    Test the story, and return the folders it was asked to write into."""
    written: list[Path] = []

    def fake(_source, out_dir, *_rest, **_kwargs):
        written.append(Path(out_dir))
        _story_folder(Path(out_dir) / "the book")
        return 0

    monkeypatch.setattr(gui, "convert", fake)
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app._test_story()
    for _ in range(100):
        app._drain()
        if getattr(app, "emulator", None) is not None:
            break
        time.sleep(0.05)
    return written


def test_the_test_button_writes_where_it_can_wreck_nothing(app: gui.App, tmp_path, monkeypatch) -> None:
    """Testing a story is looking at it, not shipping it: the pack lands in a folder
    the app made, the player opens on it, and the output folder is left as it was."""
    written = _played_app(app, tmp_path, monkeypatch)
    try:
        assert len(written) == 1
        assert written[0] != tmp_path / "out"
        assert not written[0].is_relative_to(tmp_path), "the test wrote outside the run's folders"
        assert app.emulator.story.title == "The book"
        assert not (tmp_path / "out").exists(), "nothing was written to the output folder"
    finally:
        app.emulator._close()


def test_save_writes_the_tested_pack_without_computing_it_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """Nothing changed since the player showed the pack, so Save writes that pack."""
    written = _played_app(app, tmp_path, monkeypatch)
    app.emulator._close()
    app._start()
    app._drain()
    assert len(written) == 1, "the converter ran once, for the test"
    assert (tmp_path / "out" / "the book" / "nodes.json").is_file()
    assert "saved the story the player just showed" in app.log_view.get("1.0", "end")


def test_testing_the_same_story_again_reopens_the_player_at_once(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    """Nothing changed since the player showed the pack, so the second Test plays that
    pack again instead of waiting for the converter to write it a second time."""
    written = _played_app(app, tmp_path, monkeypatch)
    app.emulator._close()
    app._test_story()
    app._drain()
    try:
        assert len(written) == 1, "the converter ran once, for the first test"
        assert app.emulator.story.title == "The book"
    finally:
        app.emulator._close()


def test_a_changed_setting_makes_the_test_button_compute_the_story_again(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    """The pack the player showed was drawn for another player, so testing the story
    the window now asks for cannot reuse it."""
    written = _played_app(app, tmp_path, monkeypatch)
    app.emulator._close()
    app.format_var.set("lunii")
    app._test_story()
    for _ in range(100):
        app._drain()
        if len(written) > 1:
            break
        time.sleep(0.05)
    assert len(written) == 2
    app.emulator._close()


def test_a_changed_setting_makes_save_compute_the_story_again(app: gui.App, tmp_path, monkeypatch) -> None:
    """The pack the player showed was drawn for another player, so it is not what
    the window now asks for."""
    written = _played_app(app, tmp_path, monkeypatch)
    app.emulator._close()
    app.format_var.set("lunii")
    app._start()
    for _ in range(100):
        app._drain()
        if len(written) > 1:
            break
        time.sleep(0.05)
    assert len(written) == 2
    assert "saved the story the player just showed" not in app.log_view.get("1.0", "end")


def test_a_folder_that_holds_no_story_is_reported(app: gui.App, tmp_path: Path) -> None:
    """A wrong folder has to be named in the log: a window that opens empty looks
    like a story with nothing in it."""
    (tmp_path / "not a story").mkdir()
    gui.Emulator(app, tmp_path / "not a story")
    assert "no story graph" in app.log_view.get("1.0", "end")


def test_the_emulator_opens_the_lunii_archive_not_the_colour_folder(
    app: gui.App, tmp_path: Path
) -> None:
    """A Lunii run leaves two stories behind: the colour one in a folder, and the
    archive holding the sixteen greys that machine's screen shows. The archive is
    written last, so it is the one the player opens."""
    out = tmp_path / "out"
    _story_folder(out / "the book")
    archive = out / "the book-lunii.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        packed.writestr(
            "story.json",
            json.dumps(
                {
                    "title": "The book",
                    "stageNodes": [
                        {
                            "uuid": "cover",
                            "image": "a1.png",
                            "okTransition": None,
                            "homeTransition": None,
                            "controlSettings": {"ok": True, "home": False, "wheel": True},
                            "squareOne": True,
                        }
                    ],
                    "actionNodes": [],
                }
            ),
        )
        packed.writestr("assets/a1.png", images.placeholder_png(320, 240, style="bw"))

    window = gui.Emulator(app, out)
    try:
        assert window.story.machine == "lunii"
        card = window.story.stages[window.story.start]
        assert card.image.parts[-2:] == ("assets", "a1.png")
        assert card.image.is_file(), "the archive was let out so its cards can be drawn"
        assert window.caption("up") == "Chapters", "the side keys carry the same word on both machines"
        assert window.lit("up") and window.lit("down"), "the card left its wheel on"
    finally:
        window._close()


def _keep_two_jobs(app: gui.App, tmp_path) -> None:
    """The same pack kept twice, for two different folders."""
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    for name in ("first", "second"):
        app.out_var.set(str(tmp_path / name))
        app._add_job()


def test_the_two_job_buttons_stand_on_the_button_line(app: gui.App) -> None:
    line = app.save_button.master
    assert app.jobs_add_button.master is line, "they stand beside the button that starts a run"
    assert app.jobs_list_button.master is line
    assert app.jobs_add_button.cget("text") == app.t("jobs_add")
    assert app.jobs_list_button.cget("text") == app.t("jobs_list")


def test_a_kept_job_holds_everything_the_window_was_set_to(app: gui.App, tmp_path) -> None:
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set("lunii")
    app.cut = "sentence"
    app.force_var.set(True)
    app._add_job()

    kept = app.jobs[0]
    assert kept.pack == tmp_path / "pack.zip"
    assert kept.out == tmp_path / "out"
    assert (kept.fmt, kept.cut, kept.force) == ("lunii", "sentence", True)
    assert kept.announce.mode == app.options["announce"]
    assert "Added to the jobs list: pack.zip" in app.log_view.get("1.0", "end")


def test_the_jobs_window_holds_one_line_per_kept_job(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    assert app.jobs_window is None, "the list has no window until it is asked for"
    app._open_jobs()
    app.root.update()
    page = app.jobs_window
    assert page.window.winfo_viewable(), "its button opens it"
    rows = page.rows.get_children()
    assert len(rows) == 2
    assert page.rows.item(rows[0], "values") == (
        "☒",
        "pack.zip",
        str(tmp_path / "first"),
        "Telmi (.zip)",
        "Chapters",
    )
    app._open_jobs()
    assert len(page.rows.get_children()) == 2, "opening it twice does not draw the list twice"


def test_the_ticked_lines_are_the_ones_the_buttons_act_on(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    app._open_jobs()
    page = app.jobs_window
    page._toggle(1)
    assert page.rows.item(page.rows.get_children()[1], "values")[0] == "☐"
    assert [job.out.name for job in page._ticked()] == ["first"]

    page._delete()
    assert [job.out.name for job in app.jobs] == ["second"], "only the ticked line went"
    assert len(page.rows.get_children()) == 1
    page._all()
    assert page.ticked == [True]


def test_the_edit_button_stands_with_the_other_job_buttons(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    app._open_jobs()
    page = app.jobs_window
    assert page.edit_button.master is page.delete_button.master, "it stands on the same button line"
    assert page.edit_button.cget("text") == app.t("jobs_edit")


def test_editing_a_job_sets_the_window_up_as_it_was_kept(app: gui.App, tmp_path) -> None:
    """A kept job is the whole window as it stood when it was kept, so opening one sets
    the window up again as it stood - and the job leaves the list while that is done, so
    the run added back takes its place instead of standing beside a copy of it."""
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "first"))
    app.format_var.set("lunii")
    app.cut = "sentence"
    app.options["announce"] = "number"
    app.dropped = {3}
    app._add_job()

    app.out_var.set(str(tmp_path / "second"))
    app.format_var.set("telmi")
    app.cut = "chapter"
    app.options["announce"] = "title"
    app.dropped = set()
    app._add_job()

    app._open_jobs()
    page = app.jobs_window
    page.rows.selection_set("0")
    page._edit()

    assert [job.out.name for job in app.jobs] == ["second"], "the opened job left the list, the other one stayed on it"
    assert app._editing == 0, "and its place is kept for it"
    assert (app.out_var.get(), app.format_var.get(), app.cut) == (str(tmp_path / "first"), "lunii", "sentence")
    assert app.options["announce"] == "number"
    assert app.dropped == {3}, "the parts left out come back with the pack they were counted on"
    assert app.t("jobs_editing").format(pack="pack.zip") in app.log_view.get("1.0", "end")

    app.out_var.set(str(tmp_path / "changed"))
    app._add_job()
    assert [job.out.name for job in app.jobs] == ["changed", "second"], "the run took the first place back"
    assert app._editing is None, "and nothing is being edited any more"


def test_editing_a_job_needs_a_selected_line(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    app._open_jobs()
    app.jobs_window._edit()
    assert app.t("jobs_edit_none") in app.log_view.get("1.0", "end")
    assert len(app.jobs) == 2 and app._editing is None, "the list is left alone"


def test_editing_a_job_asks_before_it_drops_the_opened_pack(app: gui.App, tmp_path, monkeypatch) -> None:
    """A job's settings belong to the pack they were kept for, so opening one while
    another pack is open drops that pack's cover, its left-out parts and its framing."""
    for name in ("pack.zip", "other.zip"):
        (tmp_path / name).write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "other.zip"))
    app.jobs.append(jobs.Job(pack=tmp_path / "pack.zip", out=tmp_path / "first"))
    asked: list[str] = []
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, text: asked.append(text) or False)
    app._open_jobs()
    page = app.jobs_window
    page.rows.selection_set("0")
    page._edit()

    assert asked == [app.t("pack_replace").format(pack="other.zip")], "the question names the pack being dropped"
    assert app.pack_var.get() == str(tmp_path / "other.zip"), "answering no leaves the opened pack alone"
    assert [job.out.name for job in app.jobs] == ["first"], "and leaves the job on the list"
    assert app._editing is None

    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda _title, _text: True)
    page._edit()

    assert app.pack_var.get() == str(tmp_path / "pack.zip"), "the job's pack took the window"
    assert app.jobs == [] and app._editing == 0


def test_a_job_added_while_the_window_is_shut_is_on_it_when_it_opens(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    app._open_jobs()
    app.root.update()
    assert app.jobs_window.window.winfo_viewable()
    app.jobs_window.window.withdraw()
    app.out_var.set(str(tmp_path / "third"))
    app._add_job()
    assert not app.jobs_window.window.winfo_viewable()
    app._open_jobs()
    assert len(app.jobs_window.rows.get_children()) == 3


def test_starting_the_list_runs_the_ticked_jobs_one_after_the_other(app: gui.App, tmp_path, monkeypatch) -> None:
    ran: list[Path] = []

    def fake_convert(*args, **_kwargs):
        ran.append(Path(args[1]))
        return 0

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", fake_convert)
    _keep_two_jobs(app, tmp_path)
    try:
        app._start_batch(app.jobs)
        for _ in range(200):
            app._drain()
            if app._batch is None and len(ran) == 2:
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    assert ran == [tmp_path / "first", tmp_path / "second"]
    assert app._batch is None and app._batch_speech is None, "the batch is over"
    assert app.save_button.instate(["!disabled"]), "the bar stopped turning"
    shown = app.log_view.get("1.0", "end")
    assert shown.count("REPORT:") == 2, "each job closed with its own report"
    assert shown.count("$ daisy-convertor") == 2


def test_a_job_whose_folder_cannot_be_made_does_not_stop_the_batch(app: gui.App, tmp_path, monkeypatch) -> None:
    ran: list[Path] = []

    def fake_convert(*args, **_kwargs):
        ran.append(Path(args[1]))
        return 0

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", fake_convert)
    _keep_two_jobs(app, tmp_path)
    (tmp_path / "first").write_text("not a folder", encoding="utf-8")
    try:
        app._start_batch(app.jobs)
        for _ in range(200):
            app._drain()
            if app._batch is None and ran:
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)

    assert ran == [tmp_path / "second"], "the job that could run still ran"
    assert "ERROR:" in app.log_view.get("1.0", "end")


def _ran_batch(app: gui.App, monkeypatch) -> list[dict]:
    """Run the jobs the window kept and return what each one was converted with."""
    seen: list[dict] = []

    def fake_convert(*args, **kwargs):
        seen.append(dict(kwargs, out=Path(args[1])))
        return 0

    handler = gui.attach_log_handler(app)
    monkeypatch.setattr(gui, "convert", fake_convert)
    try:
        app._start_batch(app.jobs)
        for _ in range(200):
            app._drain()
            if app._batch is None and seen:
                break
            time.sleep(0.05)
    finally:
        logging.getLogger("daisy2telmi").removeHandler(handler)
    return seen


def test_a_job_added_while_sending_to_a_card_runs_onto_that_card(app: gui.App, tmp_path, monkeypatch) -> None:
    """A job kept while the window was set to Send to a card is a job for that card: the
    batch looks the card up again when it runs, and writes the story onto it."""
    card = tmp_path / "FLAM"
    monkeypatch.setattr(gui.flam_device, "auto_mount", lambda: [card])
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.format_var.set("flam-pk")
    app.archive_box.set(app.t("fmt_send_flam"))
    app._choose_archive()
    app._add_job()
    assert app.jobs[0].install_on == "flam", "the job kept the card the window was sending to"

    seen = _ran_batch(app, monkeypatch)
    shown = app.log_view.get("1.0", "end")
    assert len(seen) == 1
    assert seen[0]["install"] == card, "the batch wrote onto the card it found"
    assert seen[0]["install_on"] == "flam"
    assert "--install-flam" in shown, "and the journal names the card it was written for"


def test_a_job_kept_for_a_card_that_is_not_in_the_machine_does_not_stop_the_batch(
    app: gui.App, tmp_path, monkeypatch
) -> None:
    """The card a job was kept for can be gone by the time the batch runs. The story is
    not written somewhere else instead."""
    monkeypatch.setattr(gui.flam_device, "find_mounts", lambda: [])
    monkeypatch.setattr(gui.flam_device, "auto_mount", lambda: [])
    app.jobs.append(jobs.Job(pack=tmp_path / "pack.zip", out=tmp_path / "first", install_on="flam"))
    app.jobs.append(jobs.Job(pack=tmp_path / "pack.zip", out=tmp_path / "second"))

    seen = _ran_batch(app, monkeypatch)
    assert [one["out"] for one in seen] == [tmp_path / "second"], "the job that could run still ran"
    assert app.t("flam_not_mounted") in app.log_view.get("1.0", "end")
    assert app.save_button.instate(["!disabled"]), "the bar stopped turning"


def test_a_kept_job_runs_with_the_cover_choices_it_was_kept_with(app: gui.App, tmp_path, monkeypatch) -> None:
    (tmp_path / "pack.zip").write_bytes(b"PK")
    app.pack_var.set(str(tmp_path / "pack.zip"))
    app.out_var.set(str(tmp_path / "out"))
    app.options["cover_scenes"] = True
    app.cover_original_var.set(True)
    app.cover_audio_original_var.set(True)
    app._add_job()

    seen = _ran_batch(app, monkeypatch)
    assert seen[0]["cover_original"] is True, "the cover the job was kept to keep is kept"
    assert seen[0]["cover_scenes"] is False, "keeping the pack's own pictures gives the redraw up"
    assert seen[0]["cover_audio_original"] is True


def test_the_jobs_list_is_written_to_a_file_and_read_back(app: gui.App, tmp_path, monkeypatch) -> None:
    _keep_two_jobs(app, tmp_path)
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path))
    app._save_jobs()
    assert (tmp_path / jobs.FILE).is_file()
    assert f"Wrote 2 job(s) to {tmp_path / jobs.FILE}" in app.log_view.get("1.0", "end")

    app.jobs = []
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(tmp_path / jobs.FILE))
    app._import_jobs()
    assert [job.out.name for job in app.jobs] == ["first", "second"]


def test_an_empty_jobs_list_is_said_so_before_a_folder_is_asked_for(app: gui.App, monkeypatch) -> None:
    def asked(*_args):
        raise AssertionError("nothing to save, so no folder should be asked for")

    monkeypatch.setattr(app, "_browse", asked)
    app._save_jobs()
    assert app.t("jobs_empty") in app.log_view.get("1.0", "end")


def test_a_file_that_is_not_a_job_list_is_written_in_red(app: gui.App, tmp_path, monkeypatch) -> None:
    broken = tmp_path / jobs.FILE
    broken.write_text("nope", encoding="utf-8")
    monkeypatch.setattr(app, "_browse", lambda *_args, **_kwargs: str(broken))
    app._import_jobs()
    assert "ERROR:" in app.log_view.get("1.0", "end")
    assert not app.jobs


def test_the_jobs_window_follows_the_language(app: gui.App, tmp_path) -> None:
    _keep_two_jobs(app, tmp_path)
    app._open_jobs()
    app.language_var.set("fr - Français")
    app._relabel()
    page = app.jobs_window
    assert page.window.title() == app.t("jobs_list")
    assert page.all_button.cget("text") == app.t("jobs_all")
    assert page.edit_button.cget("text") == app.t("jobs_edit")
    assert page.rows.heading("pack", "text") == app.t("jobs_pack")
