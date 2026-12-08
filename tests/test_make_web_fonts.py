"""The page lettering its cards with the same typefaces the app ships."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("make_web_fonts", ROOT / "tools" / "make_web_fonts.py")
make_web_fonts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_web_fonts)

from daisy2telmi import images

PAGE = ROOT / "web" / "fonts.js"


def page_files() -> list[str]:
    text = PAGE.read_text(encoding="utf-8")
    return re.findall(r'file: "([^"]+)"', text)


def test_the_page_names_the_three_typefaces_the_app_lettered_with():
    assert [Path(name).name for name in page_files()] == [images.FONTS[s] for s in images.SCRIPTS]


def test_the_tool_copies_every_file_the_page_names():
    copied = {
        f"{name}{suffix}"
        for name in make_web_fonts.FONTS
        for suffix in (".ttf", ".otf", "-OFL.txt")
        if (make_web_fonts.SOURCE / f"{name}{suffix}").is_file()
    }
    assert {Path(name).name for name in page_files()} <= copied


def test_the_page_reads_its_copy_from_the_folder_the_tool_writes():
    assert all(name.startswith("fonts/") for name in page_files())
    assert make_web_fonts.TARGET == ROOT / "web" / "fonts"
