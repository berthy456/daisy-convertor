"""Build a self-contained daisy-convertor executable with PyInstaller.

ffmpeg found on the build machine is bundled into the binary, so the end user
does not have to install it. PyInstaller cannot cross-compile, so this produces
a binary for the machine it runs on. On Windows:

    py -3.11 -m venv .venv
    .venv\\Scripts\\activate
    pip install -e .[dev]
    python build_binary.py

The result is dist/daisy-convertor-<version>-setup.exe on Windows — the folder
the exe lives in, packaged by windows.iss, which needs Inno Setup — and
dist/daisy-convertor on macOS and Linux, where the packaging steps name the file
the user downloads.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# The Python the Windows installer offers: the version the project itself builds
# with, and the newest one the speech packages all install into.
_PYTHON_VERSION = "3.11.9"
_PYTHON_ARCH = "amd64"


def _locate_ffmpeg() -> str | None:
    """DAISY2TELMI_FFMPEG wins over PATH, because installers do not always refresh PATH."""
    explicit = os.environ.get("DAISY2TELMI_FFMPEG")
    if not explicit:
        return shutil.which("ffmpeg")
    if not Path(explicit).is_file():
        print(f"error: DAISY2TELMI_FFMPEG points at a missing file: {explicit}", file=sys.stderr)
        return None
    return explicit


def _locate_espeak() -> tuple[str, str] | None:
    """The espeak-ng binary and its data folder.

    The data folder matters more than the binary: without it espeak-ng knows no
    languages, and the chapter cards would be silent.
    """
    explicit = os.environ.get("DAISY2TELMI_ESPEAK")
    binary = explicit or shutil.which("espeak-ng") or shutil.which("espeak")
    if not binary or not Path(binary).is_file():
        return None

    # Debian keeps the language data in /usr/share, Ubuntu in the multiarch
    # library directory, and Homebrew next to the binary's prefix.
    parent = Path(binary).parent
    candidates = [
        parent.parent / "share" / "espeak-ng-data",
        Path("/usr/share/espeak-ng-data"),
        Path("/usr/local/share/espeak-ng-data"),
        *sorted(Path("/usr/lib").glob("*/espeak-ng-data")),
        parent.parent / "lib" / "espeak-ng-data",
        parent / "espeak-ng-data",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return binary, str(candidate)
    looked = ", ".join(str(c) for c in candidates)
    print(f"warning: found {binary} but no espeak-ng-data folder in {looked}; speech will not be bundled", file=sys.stderr)
    return None


# On macOS everything outside /usr/lib and /System was installed by the user, so
# it all has to travel. On Linux the distribution puts real dependencies in
# /usr/lib too, so only the C and C++ runtime stays behind.
_LINUX_RUNTIME = (
    "ld-linux",
    "libc.so",
    "libdl.so",
    "libgcc_s.so",
    "libm.so",
    "libpthread.so",
    "libresolv.so",
    "librt.so",
    "libstdc++.so",
    "libutil.so",
)


def _linked_libs(binary: str) -> list[str]:
    """Absolute paths of the shared libraries `binary` loads, system ones excluded."""
    if sys.platform == "darwin":
        out = subprocess.run(["otool", "-L", binary], capture_output=True, text=True).stdout
        paths = [line.split()[0] for line in out.splitlines()[1:]]
        return [p for p in paths if p.startswith("/") and not p.startswith(("/usr/lib", "/System"))]

    out = subprocess.run(["ldd", binary], capture_output=True, text=True).stdout
    paths = [parts[2] for parts in (line.split() for line in out.splitlines()) if len(parts) >= 3]
    return [p for p in paths if p.startswith("/") and not p.split("/")[-1].startswith(_LINUX_RUNTIME)]


def _copy_closure(binary: str, stage: Path) -> list[Path]:
    """Copy every library `binary` loads into `stage`, following them to the end.

    apt and Homebrew name the same library through different paths, so a copy's
    file name is what identifies it.
    """
    staged_libs: list[Path] = []
    pending = [binary]
    seen: set[str] = set()
    while pending:
        for dep in _linked_libs(pending.pop()):
            if Path(dep).name in seen or not Path(dep).is_file():
                continue
            seen.add(Path(dep).name)
            target = stage / Path(dep).name
            shutil.copy2(dep, target)
            target.chmod(0o755)
            staged_libs.append(target)
            pending.append(dep)
    return staged_libs


def _stage_espeak(binary: str, data: str) -> list[str]:
    """Copy espeak-ng, its libraries and its language data into dist/speech.

    The libraries matter: the installed binary names them by absolute path, so a
    bare copy would look for Homebrew or apt files on the user's machine and fail.
    On macOS the load commands are rewritten to `@loader_path`; on Linux the
    runtime sets LD_LIBRARY_PATH instead, which needs no rewriting.
    """
    stage = ROOT / "dist" / "speech"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    staged_exe = stage / Path(binary).name
    shutil.copy2(binary, staged_exe)
    staged_exe.chmod(0o755)

    staged_libs = _copy_closure(binary, stage)

    if sys.platform == "darwin":
        for target in [staged_exe, *staged_libs]:
            if target.suffix == ".dylib":
                subprocess.run(
                    ["install_name_tool", "-id", f"@loader_path/{target.name}", str(target)],
                    check=True,
                    capture_output=True,
                )
            for dep in _linked_libs(str(target)):
                subprocess.run(
                    ["install_name_tool", "-change", dep, f"@loader_path/{Path(dep).name}", str(target)],
                    check=True,
                    capture_output=True,
                )

    print(f"bundling espeak-ng from {binary} with data {data} and {len(staged_libs)} librar{'y' if len(staged_libs) == 1 else 'ies'}")
    return [
        "--add-binary",
        f"{staged_exe}{os.pathsep}.",
        *(arg for lib in staged_libs for arg in ("--add-binary", f"{lib}{os.pathsep}.")),
        "--add-data",
        f"{data}{os.pathsep}espeak-ng-data",
    ]


def _speech_options() -> list[str]:
    found = _locate_espeak()
    if found is None:
        return []
    return _stage_espeak(*found)


def _ffplay(ffmpeg: str) -> Path | None:
    """The player next to the ffmpeg being bundled, wherever it came from.

    Windows names it `ffplay.exe`, and the app looks for that name too, so the
    one that travels has to be found the same way.
    """
    here = Path(ffmpeg).parent
    for name in ("ffplay", "ffplay.exe"):
        companion = here / name
        if companion.is_file():
            return companion
    found = shutil.which("ffplay")
    return Path(found) if found else None


def _ffmpeg_options(ffmpeg: str) -> list[str]:
    """ffmpeg and ffplay, and on Linux every library they load.

    PyInstaller follows ffmpeg's own dependencies but leaves the ones it takes for
    part of the distribution behind — libdrm and libwayland among them — and a bare
    Debian 13 has neither, so the ffmpeg inside the AppImage died before it could
    crop a cover. Copying the closure ourselves keeps the picture working anywhere.
    macOS needs none of this: Homebrew names its libraries by absolute path and
    PyInstaller rewrites them.

    ffplay travels with ffmpeg because the chapters window can only offer Stop for
    a player it started itself, and the desktop's opener is not one of those.
    """
    players = [Path(ffmpeg)]
    companion = _ffplay(ffmpeg)
    if companion is None:
        print("warning: no ffplay next to ffmpeg; a chapter will not be stoppable", file=sys.stderr)
    else:
        players.append(companion)

    if sys.platform != "linux":
        return [arg for one in players for arg in ("--add-binary", f"{one}{os.pathsep}.")]

    stage = ROOT / "dist" / "ffmpeg"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    staged: list[Path] = []
    libraries = 0
    for source in players:
        target = stage / source.name
        shutil.copy2(source, target)
        target.chmod(0o755)
        staged.append(target)
        staged_libs = _copy_closure(str(source), stage)
        libraries += len(staged_libs)
        staged += staged_libs
    names = " and ".join(one.name for one in players)
    print(f"bundling {names} with {libraries} librar{'y' if libraries == 1 else 'ies'}")
    return [arg for one in staged for arg in ("--add-binary", f"{one}{os.pathsep}.")]


def _gui_options() -> list[str]:
    """tkinterdnd2 carries Tcl/Tk scripts and a tkdnd library PyInstaller cannot see."""
    if importlib.util.find_spec("tkinterdnd2") is None:
        return []
    return ["--collect-all", "tkinterdnd2"]


def _runnable_scripts() -> list[Path]:
    """The scripts the app runs with a Python of its own, which cannot import the app.

    Each one is named by a path built at run time, so PyInstaller cannot see the
    reference and leaves the file behind unless it is named here.
    """
    folder = ROOT / "src" / "daisy2telmi"
    return sorted([*folder.glob("*_speak.py"), *folder.glob("*_run.py")])


def _asset_options() -> list[str]:
    """The binary's own icon, and the files the window and the pictures draw with.

    PyInstaller takes .icns on macOS and .ico on Windows only; on Linux the icon
    belongs to the AppImage's desktop file instead. None of these are Python data,
    so PyInstaller leaves them behind unless they are named: the window looks for
    them next to its own module, which is where this unpacks them. Every file in the
    folder travels: the window asks for one PNG per size it draws, and a size that is
    missing draws nothing. The caption font's licence travels with the font.
    """
    assets = ROOT / "src" / "daisy2telmi" / "assets"
    icon = {"darwin": ROOT / "assets" / "icon.icns", "win32": assets / "icon.ico"}.get(sys.platform)
    return [
        *(["--icon", str(icon)] if icon else []),
        *(
            option
            for name in sorted(p.name for p in assets.iterdir())
            for option in ("--add-data", f"{assets / name}{os.pathsep}daisy2telmi/assets")
        ),
    ]


def _story_runtime_options() -> list[str]:
    """The Lua and the pictures a Flam story runs on.

    None of it is Python data, so PyInstaller leaves it behind unless it is named.
    The whole folder travels, manifest and licence included, to where the story
    writer reads it from.
    """
    runtime = ROOT / "src" / "daisy2telmi" / "flam_runtime"
    return ["--add-data", f"{runtime}{os.pathsep}daisy2telmi/flam_runtime"]


def _version() -> str:
    """The version the binary reports, which is the version the download is named for."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def _iscc() -> str | None:
    """Inno Setup's compiler, wherever it was installed."""
    found = shutil.which("iscc")
    if found:
        return found
    for key in ("ProgramFiles(x86)", "ProgramFiles"):
        candidate = Path(os.environ.get(key, "")) / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _python_installer(dist: Path) -> Path:
    """The python.org installer the setup carries, kept in dist between runs.

    A speech engine is only buildable in a Python the user has, and a fresh
    Windows machine has none. The setup installs one for the current user only,
    in the folder the app searches when it looks for an interpreter of its own.
    """
    target = dist / "python-installer.exe"
    if not target.is_file():
        url = f"https://www.python.org/ftp/python/{_PYTHON_VERSION}/python-{_PYTHON_VERSION}-{_PYTHON_ARCH}.exe"
        print(f"downloading {url}")
        dist.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, target)
    return target


def _build_installer(dist: Path) -> Path | None:
    """Package the folder as the one exe a user downloads.

    The folder is what makes the app start at once: a one-file exe unpacks its
    whole payload, ffmpeg included, into a temporary folder on every start. The
    setup unpacks it once instead, into the user's own folder, where no admin
    rights are needed and nothing has to be unzipped by hand.
    """
    compiler = _iscc()
    if compiler is None:
        print("warning: Inno Setup was not found; dist/daisy-convertor was built, but not packaged", file=sys.stderr)
        return None
    version = _version()
    for stale in dist.glob("daisy-convertor-*setup.exe"):
        stale.unlink()
    command = [
        compiler,
        f"/DAppVersion={version}",
        f"/DPythonInstaller={_python_installer(dist)}",
        str(ROOT / "windows.iss"),
    ]
    print(" ".join(command))
    subprocess.run(command, check=True, cwd=ROOT)
    return dist / f"daisy-convertor-{version}-setup.exe"


def _mode_options() -> list[str]:
    """Windows gets a folder, no console and no UPX; everywhere else stays a single file.

    A one-file exe unpacks its whole payload — ffmpeg is most of it — into a
    temporary folder on every start, which took half a minute on a slow machine
    before the window appeared. A console build opens a terminal the GUI never
    uses, and a windowed build still writes to the terminal it was started from.

    PyInstaller runs UPX whenever it finds one on PATH, and Windows is the one
    platform where a packed binary is read as a threat: an unpacker stub in front
    of the real code is what Smart App Control and antivirus engines flag, and an
    unsigned build has nothing else to vouch for it.
    """
    if sys.platform == "win32":
        return ["--onedir", "--windowed", "--noupx"]
    return ["--onefile", "--console"]


def main() -> int:
    ffmpeg = _locate_ffmpeg()
    if ffmpeg is None:
        print(
            "error: ffmpeg was not found on this machine, so it cannot be bundled.\n"
            "Install it, or point DAISY2TELMI_FFMPEG at an ffmpeg executable.",
            file=sys.stderr,
        )
        return 1
    print(f"bundling ffmpeg from {ffmpeg} for {sys.platform}")

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        *_mode_options(),
        "--name",
        "daisy-convertor",
        # On the platforms where UPX is still allowed to run: a rewritten ffmpeg is
        # a ffmpeg that exits before it can say anything.
        "--upx-exclude",
        "ffmpeg",
        "--upx-exclude",
        "ffmpeg.exe",
        "--upx-exclude",
        "ffplay",
        "--upx-exclude",
        "ffplay.exe",
        # Without this, a machine where the package was never pip-installed builds
        # a binary that starts and then says there is no daisy2telmi module.
        "--paths",
        str(ROOT / "src"),
        "--hidden-import",
        "lxml.etree",
        "--hidden-import",
        "lxml._elementpath",
        *_ffmpeg_options(ffmpeg),
        # Every speech engine and the cover models run in a Python outside the app, so
        # their helper has to be a real file on disk; PyInstaller keeps these at the top
        # of the unpacked folder.
        *[
            option
            for name in _runnable_scripts()
            for option in ("--add-data", f"{name}{os.pathsep}.")
        ],
        *_speech_options(),
        *_gui_options(),
        *_asset_options(),
        *_story_runtime_options(),
        str(ROOT / "launcher.py"),
    ]
    print(" ".join(command))
    code = subprocess.run(command, cwd=ROOT).returncode
    if code != 0:
        return code

    # On Windows the setup is the file a user downloads, so it names itself. On Linux
    # and macOS the binary is an input to the packaging steps, which name the download.
    if sys.platform == "win32":
        setup = _build_installer(ROOT / "dist")
        print(f"built {setup if setup else ROOT / 'dist' / 'daisy-convertor'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
