"""The Windows build: the folder PyInstaller makes, packaged by `windows.iss`."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from daisy2telmi import __version__, tts

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_binary", ROOT / "build_binary.py")
build_binary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_binary)

ISS = (ROOT / "windows.iss").read_text(encoding="utf-8")
ASSETS = ROOT / "src" / "daisy2telmi" / "assets"


def _ico_entries(path: Path) -> list[tuple[int, bytes]]:
    """The (side, image) pairs an .ico names, in the order its directory lists them."""
    data = path.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1), "the file is not an .ico"
    return [
        (side or 256, data[offset : offset + length])
        for side, _, _, _, _, _, length, offset in (
            struct.unpack("<BBBBHHII", data[6 + 16 * at : 22 + 16 * at]) for at in range(count)
        )
    ]


def test_the_setup_is_named_for_the_version_the_app_reports() -> None:
    assert build_binary._version() == __version__


@pytest.mark.parametrize(
    ("os_name", "expected"),
    [
        # A one-file exe unpacks its whole payload on every start, and a console
        # build opens a terminal the GUI does not use. UPX is off there: the packer
        # is what Smart App Control reads as a threat, and the build is unsigned.
        ("win32", ["--onedir", "--windowed", "--noupx"]),
        ("darwin", ["--onefile", "--console"]),
        ("linux", ["--onefile", "--console"]),
    ],
)
def test_windows_gets_a_folder_no_console_and_no_packer(monkeypatch: pytest.MonkeyPatch, os_name: str, expected: list[str]) -> None:
    monkeypatch.setattr(sys, "platform", os_name)
    assert build_binary._mode_options() == expected


def test_every_script_the_app_runs_in_another_python_is_bundled() -> None:
    """Each helper is named by a path built at run time, so PyInstaller cannot see the
    reference and would leave the file out of the binary."""
    named = build_binary._runnable_scripts()
    wanted = {f"{engine}_speak.py" for engine in tts.PACKAGES} | {"ombres_run.py"}
    assert {p.name for p in named} == wanted
    assert all(p.is_file() for p in named), "a named helper is not on disk"


def test_ffplay_is_found_by_its_windows_name(tmp_path: Path) -> None:
    (tmp_path / "ffmpeg.exe").write_bytes(b"MZ")
    (tmp_path / "ffplay.exe").write_bytes(b"MZ")
    assert build_binary._ffplay(str(tmp_path / "ffmpeg.exe")).name == "ffplay.exe"


def test_the_setup_unpacks_the_folder_into_the_users_own_folder() -> None:
    assert r'DefaultDirName={localappdata}\daisy2telmi\app' in ISS
    assert r'Source: "dist\daisy-convertor\*"' in ISS
    assert r'Name: "{autoprograms}\Daisy Convertor"' in ISS


def test_the_setup_offers_python_where_the_app_looks_for_it() -> None:
    assert 'Name: "Python"' in ISS
    # Per-user: no admin rights, and it lands in the folder tts._installs() searches.
    assert "InstallAllUsers=0" in ISS
    # The engine install runs pip in the environment it builds.
    assert "Include_pip=1" in ISS
    assert r"{localappdata}\Programs\Python" in ISS
    # The run is gated on the machine having no Python. Gated on one already being
    # there, it never ran and the app had no interpreter to build an engine in.
    assert "Check: NeedsPython" in ISS
    assert "Check: PythonAlreadyThere" not in ISS
    assert "Result := not PythonAlreadyThere();" in ISS


def test_the_uninstall_leaves_the_users_own_speech_folder_alone() -> None:
    # The engines live in data_dir(), beside {app} rather than inside it.
    assert "[UninstallDelete]" not in ISS


def test_the_exe_icon_holds_every_size_the_shell_reads() -> None:
    """Windows reads the small sizes as raw bitmaps straight out of the file, so an entry
    whose bytes do not match its own header shows a scrambled picture on the exe."""
    entries = _ico_entries(ASSETS / "icon.ico")
    assert [side for side, _ in entries] == [16, 32, 48, 256]
    for side, image in entries:
        if image[:4] == b"\x89PNG":
            continue
        width, height = struct.unpack("<ii", image[4:12])
        assert (width, height) == (side, side * 2), "a 32-bit entry counts its mask in the height"
        want = 40 + side * side * 4 + ((side + 31) // 32) * 4 * side
        assert len(image) == want, f"the {side}px entry holds {len(image)} bytes, not {want}"


def test_the_exe_icon_draws_the_picture_the_window_draws() -> None:
    """The 16px entry is the same drawing the window shows, not a row-shifted copy of it."""
    ico = Image.open(ASSETS / "icon.ico")
    small = ico.ico.getimage((16, 16)).convert("RGBA")
    assert small.tobytes() == Image.open(ASSETS / "icon-16.png").convert("RGBA").tobytes()


def test_the_setup_carries_the_apps_own_icon() -> None:
    named = re.search(r"^SetupIconFile=(.+)$", ISS, re.MULTILINE)
    assert named, "the setup names no icon of its own"
    assert (ROOT / named[1].replace("\\", "/")) == ASSETS / "icon.ico"


def test_the_windows_build_finishes_by_packaging_the_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    commands: list[list[str]] = []

    class Runner:
        def run(self, command, *args, **kwargs):
            commands.append(command)
            return SimpleNamespace(returncode=0)

    monkeypatch.setattr(build_binary, "_runnable_scripts", lambda: [tmp_path / "ombres_run.py"])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(build_binary, "ROOT", tmp_path)
    monkeypatch.setattr(build_binary, "subprocess", Runner())
    monkeypatch.setattr(build_binary, "_locate_ffmpeg", lambda: "ffmpeg")
    for name in ("_ffmpeg_options", "_speech_options", "_gui_options", "_asset_options"):
        monkeypatch.setattr(build_binary, name, lambda *args: [])

    built = []
    monkeypatch.setattr(
        build_binary,
        "_build_installer",
        lambda dist: built.append(dist) or dist / f"daisy-convertor-{__version__}-setup.exe",
    )
    assert build_binary.main() == 0
    assert built == [tmp_path / "dist"]


def test_no_setup_without_inno_setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)
    assert build_binary._build_installer(tmp_path) is None
