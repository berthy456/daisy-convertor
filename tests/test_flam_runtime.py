"""The Flam story runtime the package ships with."""

from __future__ import annotations

import importlib.util
import os
import tomllib
from pathlib import Path, PurePath

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "src" / "daisy2telmi" / "flam_runtime"

_spec = importlib.util.spec_from_file_location("build_binary", ROOT / "build_binary.py")
build_binary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_binary)


def _manifest() -> list[tuple[bool, str]]:
    """The runtime's own list: whether a story needs the file to start, and its path."""
    return [
        (line.startswith("!"), line.lstrip("!"))
        for line in (RUNTIME / "runtime" / "manifest.txt").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]


def _shipped() -> set[str]:
    return {
        str(path.relative_to(RUNTIME / "runtime"))
        for folder in ("script", "img/script")
        for path in (RUNTIME / "runtime" / folder).iterdir()
        if path.is_file()
    }


def test_the_shipped_runtime_is_exactly_the_listed_one() -> None:
    assert _shipped() == {path for _, path in _manifest()}


def test_the_runtime_names_the_files_a_story_starts_on() -> None:
    needed = {path for needed, path in _manifest() if needed}
    bootstrap = (RUNTIME / "engine" / "main.lua").read_text(encoding="utf-8")
    # main.lua loads the story's own data table and the shared module, both by name.
    assert 'require("global")' in bootstrap
    assert 'require("nodes")' in bootstrap
    assert "script/global.lua" in needed


def test_the_bootstrap_defines_the_setup_the_firmware_calls() -> None:
    bootstrap = (RUNTIME / "engine" / "main.lua").read_text(encoding="utf-8")
    assert "function setup()" in bootstrap


def test_the_chapter_book_names_a_chapter_by_its_own_words() -> None:
    """The launcher writes the chapters under the label the engine hands it.

    `chapterView.lua` prints `entry.label` under each visited chapter, so naming a
    chapter by the id it is reached by made a story this tool wrote list `s0`, `s1`,
    `s420`. The words the story gave the scene are in `stages[id].text`; the id stays
    in `cb`, and `cb` is what `progressionManager.lua` replaces a revisited chapter by,
    so two chapters sharing a name stay two lines and the gauge keeps counting both.
    """
    engine = (RUNTIME / "engine" / "story.lua").read_text(encoding="utf-8")
    manager = (RUNTIME / "runtime" / "script" / "progressionManager.lua").read_text(encoding="utf-8")

    assert 'local label = (type(st.text) == "string" and st.text ~= "") and st.text or fn' in engine
    assert "label = fn," not in engine
    assert "cb = fn," in engine
    assert "if (v.cb == progressionData.chapterData.cb) then" in manager


def test_every_picture_the_runtime_asks_for_is_shipped() -> None:
    asked = {
        name
        for path in list((RUNTIME / "runtime" / "script").glob("*.lua")) + [RUNTIME / "engine" / "story.lua"]
        for name in path.read_text(encoding="utf-8").split('"')
        if name.startswith("script/") and name.endswith(".lif")
    }
    held = {path.name for path in (RUNTIME / "runtime" / "img" / "script").iterdir()}
    assert asked
    assert {name.removeprefix("script/") for name in asked} <= held


def test_the_copy_carries_the_notice_naming_where_it_came_from() -> None:
    notice = (RUNTIME / "NOTICE.txt").read_text(encoding="utf-8")
    assert "scarlaty/flam-player" in notice
    assert "42aedfbc95241b54465e8b3289cb4db37760b7c4" in notice
    licence = (RUNTIME / "flam-player-GPL-3.0.txt").read_text(encoding="utf-8")
    assert licence.splitlines()[1].strip() == "Version 3, 29 June 2007"


def test_the_wheel_ships_every_file_of_the_runtime() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = pyproject["tool"]["setuptools"]["package-data"]["daisy2telmi"]
    missing = [
        str(path.relative_to(RUNTIME))
        for path in RUNTIME.rglob("*")
        if path.is_file()
        and not any(PurePath("flam_runtime", path.relative_to(RUNTIME)).match(one) for one in patterns)
    ]
    assert missing == []


def test_the_binary_unpacks_the_runtime_where_the_writer_reads_it() -> None:
    options = build_binary._story_runtime_options()
    assert options[0] == "--add-data"
    source, destination = options[1].split(os.pathsep)
    assert Path(source) == RUNTIME
    assert destination == "daisy2telmi/flam_runtime"
