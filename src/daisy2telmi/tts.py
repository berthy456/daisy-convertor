"""Turn a short phrase into an MP3 using whatever speech engine the machine has.

Every supported engine writes a lossless or near-lossless file into a temp
directory; ffmpeg then brings it to the Telmi audio spec, so the announcement
sits in the same `audios/` folder as the chapters and needs no special handling
in the player.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import audio, settings
from .extractor import AudioSegment
from .i18n import Language, language
from .proc import NO_WINDOW, UTF8

log = logging.getLogger(__name__)

AUTO = "auto"
OFF = "off"
PIPER = "piper"
ESPEAK = "espeak"
SAY = "say"
SAPI = "sapi"
COQUI = "coqui"
COMMAND = "command"
CHATTERBOX = "chatterbox"

# The engines `auto` may reach for, in the order it prefers them: the light ones
# first, because a card has to be spoken on a machine that may have nothing
# installed at all. Chatterbox and Coqui come after it, as the better voices a
# user chooses on purpose.
ENGINES = (AUTO, PIPER, ESPEAK, SAY, SAPI, COQUI, CHATTERBOX, COMMAND, OFF)
PREFERRED = (PIPER, ESPEAK, SAY, SAPI)

# What Chatterbox runs on. It picks the CPU on its own even where a GPU is
# there, so the user can force one; `auto` takes the fastest device found.
DEVICES = (AUTO, "cpu", "mps", "cuda")

# The engines that are a package in a Python rather than a program on the machine,
# and the name each one is imported by.
PACKAGES = {PIPER: "piper-tts", COQUI: "coqui-tts", CHATTERBOX: "chatterbox-tts"}
MODULES = {PIPER: "piper", COQUI: "TTS", CHATTERBOX: "chatterbox"}

# What each of them imports at speak time besides its own package. A package engine
# can be present with its runtime missing: the app then calls it installed and the
# first chapter dies on "no module named torch".
RUNTIMES = {PIPER: ("onnxruntime",), COQUI: ("torch", "six"), CHATTERBOX: ("torch",)}

# Coqui and Chatterbox speak with torch. On Linux the PyPI wheel of torch brings the
# CUDA libraries and triton with it — over a gigabyte, none of it used here — and
# triton is the one download that fails most often. The CPU index carries the same
# versions with none of that, and a pin like `torch==2.6.0` is satisfied by 2.6.0+cpu.
TORCH_ENGINES = (COQUI, CHATTERBOX)
CPU_TORCH = "https://download.pytorch.org/whl/cpu"

# Coqui's package refuses to import at all with torch 2.9 or newer unless torchcodec is
# installed beside it, and torchcodec wants the FFmpeg shared libraries this app never
# asks a machine for (and ships no build for an Intel Mac). Coqui therefore gets the
# last torch under that line, on both installs: its own package asks for no torch, so
# the version already in the environment is the version it runs with. Chatterbox pins
# its torch itself, so it is left alone.
COQUI_TORCH = ("torch<2.9", "torchaudio<2.9")

# Coqui reads a package it never asks for: its punctuation module imports `six`, and a
# fresh environment installs Coqui and then fails at import.
COQUI_EXTRA = ("six",)

# pip gives up on a stalled download after five tries and 15 s with nothing arriving.
# A torch wheel is exactly the size that stalls.
PIP_RETRIES = ["--retries", "10", "--timeout", "120"]

SPEAKING_RATE = 150  # words per minute, espeak-ng's unit

SPEEDS = ("slow", "normal", "fast")
# espeak-ng and `say` count words a minute; Piper holds each phoneme longer or
# shorter. Only these three can be spoken at another speed.
RATES = {"slow": 120, "normal": SPEAKING_RATE, "fast": 190}
LENGTH_SCALES = {"slow": 1.25, "normal": 1.0, "fast": 0.8}
# Windows speech counts steps either side of zero, and a step is about 5%.
SAPI_RATES = {"slow": -3, "normal": 0, "fast": 3}

EXPRESSIONS = ("natural", "expressive")
# Chatterbox's two tuning knobs, in the pairs its own README puts together: the
# defaults it says work well, and the pair it suggests for expressive speech.
CHATTERBOX_TUNING = {"natural": (0.5, 0.5), "expressive": (0.7, 0.3)}

# A card is heard over the narration, so it is levelled instead of left at whatever
# the engine made: espeak lands near -25 LUFS and `say` near -16 on the same words.
CARD_TARGET = -20.0

# Spoken narration keeps the level the engine made, as an audio pack's own keeps
# its own; the cards are levelled against it afterwards. `""` means no chain.
UNLEVELLED = ""

# Chatterbox drifts from the reference voice after a few hundred words and
# espeak-ng is slow to answer, so narration is spoken in sentence-sized pieces.
NARRATION_CHUNK = 400

# The Piper voices to pick from: every voice rhasspy/piper-voices has for a language
# the app has words for, named as that repo names its files, the default first.
# Turkish has one voice because the repo has one: a Turkish book is read by Coqui or
# Chatterbox. pt_PT-tugão is left out because Piper's own downloader builds its URL
# without escaping the name, and urllib refuses the ã. Each voice carries its own
# licence on its model card; the defaults here are CC0 or CC-BY but one.
PIPER_VOICES: dict[str, list[str]] = {
    "ar": ["ar_JO-kareem-medium", "ar_JO-kareem-low", "ar_JO-clartts-medium"],
    "de": [
        "de_DE-thorsten-medium",
        "de_DE-thorsten-high",
        "de_DE-thorsten-low",
        "de_DE-thorsten_emotional-medium",
        "de_DE-kerstin-medium",
        "de_DE-kerstin-low",
        "de_DE-mls-medium",
        "de_DE-eva_k-x_low",
        "de_DE-karlsson-low",
        "de_DE-pavoque-low",
        "de_DE-ramona-low",
    ],
    "en": [
        "en_US-lessac-medium",
        "en_US-lessac-high",
        "en_US-lessac-low",
        "en_US-ryan-high",
        "en_US-ryan-medium",
        "en_US-ryan-low",
        "en_US-kristin-medium",
        "en_US-kusal-medium",
        "en_US-joe-medium",
        "en_US-john-medium",
        "en_US-mike-medium",
        "en_US-norman-medium",
        "en_US-bryce-medium",
        "en_US-danny-low",
        "en_US-amy-medium",
        "en_US-amy-low",
        "en_US-arctic-medium",
        "en_US-l2arctic-medium",
        "en_US-kathleen-medium",
        "en_US-kathleen-low",
        "en_US-hfc_female-medium",
        "en_US-hfc_male-medium",
        "en_US-hifi_tts_92-medium",
        "en_US-libritts-high",
        "en_US-libritts_r-medium",
        "en_US-ljspeech-high",
        "en_US-ljspeech-medium",
        "en_US-reza_ibrahim-medium",
        "en_US-sam-medium",
        "en_GB-jenny_dioco-medium",
        "en_GB-alan-medium",
        "en_GB-alan-low",
        "en_GB-alba-medium",
        "en_GB-aru-medium",
        "en_GB-cori-high",
        "en_GB-cori-medium",
        "en_GB-semaine-medium",
        "en_GB-vctk-medium",
        "en_GB-northern_english_male-medium",
        "en_GB-southern_english_female-low",
    ],
    "es": [
        "es_ES-davefx-medium",
        "es_ES-sharvard-medium",
        "es_MX-ald-medium",
        "es_MX-ald-x_low",
        "es_MX-claude-high",
        "es_AR-daniela-high",
        "es_ES-carlfm-x_low",
        "es_ES-mls_10246-low",
        "es_ES-mls_9972-low",
    ],
    "fr": [
        "fr_FR-upmc-medium",
        "fr_FR-siwis-medium",
        "fr_FR-siwis-low",
        "fr_FR-tom-medium",
        "fr_FR-mls-medium",
        "fr_FR-mls_1840-low",
        "fr_FR-gilles-low",
    ],
    "it": ["it_IT-paola-medium", "it_IT-serena-medium", "it_IT-serena-high", "it_IT-riccardo-x_low"],
    "nl": [
        "nl_NL-pim-medium",
        "nl_NL-ronnie-medium",
        "nl_NL-alex-medium",
        "nl_NL-mls-medium",
        "nl_NL-mls_5809-low",
        "nl_NL-mls_7432-low",
        "nl_BE-nathalie-medium",
        "nl_BE-nathalie-x_low",
        "nl_BE-rdh-medium",
        "nl_BE-rdh-x_low",
        "nl_BE-flemishguy-medium",
    ],
    "pt": ["pt_BR-faber-medium", "pt_BR-cadu-medium", "pt_BR-jeff-medium", "pt_BR-edresson-low"],
    "tr": ["tr_TR-dfki-medium"],
    "zh": ["zh_CN-huayan-medium", "zh_CN-huayan-x_low", "zh_CN-chaowen-medium", "zh_CN-xiao_ya-medium"],
}

# The one Coqui model that covers every language, at the price of a recording to
# clone and of the non-commercial terms its weights are released under.
COQUI_MULTILINGUAL = "tts_models/multilingual/multi-dataset/xtts_v2"

# The Coqui models for each language, in the order the options page lists them.
# Arabic has none of its own: only the multilingual model speaks it, and that one
# asks for a recording of the voice to read with.
COQUI_MODELS: dict[str, list[str]] = {
    "en": ["tts_models/en/ljspeech/vits", "tts_models/en/vctk/vits"],
    "fr": ["tts_models/fr/css10/vits", "tts_models/fr/mai/tacotron2-DDC"],
    "de": ["tts_models/de/thorsten/vits", "tts_models/de/css10/vits-neon"],
    "es": ["tts_models/es/css10/vits", "tts_models/es/mai/tacotron2-DDC"],
    "it": ["tts_models/it/mai_female/vits", "tts_models/it/mai_male/vits"],
    "nl": ["tts_models/nl/css10/vits", "tts_models/nl/rdh/tacotron2-DDC"],
    "pt": ["tts_models/pt/cv/vits"],
    "tr": ["tts_models/tr/common-voice/glow-tts"],
    "zh": ["tts_models/zh-CN/baker/tacotron2-DDC-GST"],
    "ar": [COQUI_MULTILINGUAL],
}

# The languages that one model can take a recording of.
COQUI_CLONE_LANGUAGES = {
    "en", "es", "fr", "de", "it", "pt", "nl", "tr", "ar", "zh", "pl", "ru", "cs", "ja", "hu", "ko", "hi",
}

# Chatterbox speaks every language from one model, and the app has no name for its
# voices: the model carries one per language, and a recording clones another.
CHATTERBOX_MODEL = "resemble-ai/chatterbox"

# The engines whose weights the app cannot see: they land in the engine's own cache,
# and the engine is the only thing that knows whether a model is already there.
MODEL_ENGINES = (COQUI, CHATTERBOX)


def card_target(story: float | None) -> float:
    """The LUFS a card is levelled to: a little under the story it interrupts.

    Published packs sit anywhere between -18 and -25 LUFS, so one fixed target is
    too loud for a quiet pack and too soft for a loud one.
    """
    if story is None:
        return CARD_TARGET
    return min(max(story - 2.0, -26.0), -16.0)


def card_loudness(story: float | None) -> str:
    """The ffmpeg chain that brings a card to `card_target`."""
    return f"loudnorm=I={card_target(story):.1f}:TP=-2:LRA=11"


class TtsError(RuntimeError):
    """Raised when no engine can produce the audio."""


@dataclass(frozen=True)
class Engine:
    name: str
    label: str
    found: bool


def _which(name: str) -> str | None:
    bundled = audio.bundled_executable(name)
    return str(bundled) if bundled else shutil.which(name)


def _espeak_env() -> dict[str, str]:
    """Point a bundled espeak-ng at the language data sitting next to it.

    Without this the binary finds no voices and says nothing at all, which looks
    like a working engine that produces silence.
    """
    env = _external_env()
    bundled = audio.bundled_executable("espeak-ng")
    if bundled is None:
        return env
    data = Path(sys._MEIPASS) / "espeak-ng-data" if hasattr(sys, "_MEIPASS") else bundled.parent / "espeak-ng-data"
    if data.is_dir():
        env["ESPEAK_DATA_PATH"] = str(data)
    if sys.platform != "darwin":
        # The copied binary still names its libraries by their build-machine
        # paths; the loader looks next to the binary instead. macOS gets the same
        # effect from @loader_path rewrites at build time.
        env["LD_LIBRARY_PATH"] = os.pathsep.join([str(bundled.parent), env.get("LD_LIBRARY_PATH", "")]).rstrip(
            os.pathsep
        )
    return env


def _bundle_roots() -> set[Path]:
    """The directories a frozen app unpacked itself into."""
    roots: set[Path] = set()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.add(Path(meipass).resolve())
    if appdir := os.environ.get("APPDIR"):
        roots.add(Path(appdir).resolve())
    # An AppImage mounts itself at /tmp/.mount_XXXX and runs from there, and every
    # library it ships sits under that mount.
    for parent in Path(sys.executable).resolve().parents:
        if parent.name.startswith(".mount_"):
            roots.add(parent)
            break
    return roots


def _external_env() -> dict[str, str]:
    """The machine's environment with what a frozen app set for its own Python taken out.

    A bundled app points PYTHONHOME, PYTHONPATH and LD_LIBRARY_PATH at the trimmed
    Python and the OpenSSL it unpacked to run itself. A system Python handed those
    values reads that trimmed standard library and links the build machine's OpenSSL
    instead of its own, so it has no ssl module and pip reaches PyPI over no HTTPS
    at all: every engine install fails with "the ssl module in Python is not
    available". The interpreter the app builds an environment with is a machine
    Python, so it gets the machine's environment.
    """
    env = dict(os.environ)
    roots = _bundle_roots()
    if not roots:
        return env
    for name in ("PYTHONHOME", "PYTHONPATH", "PYINSTALLER_CONFIG_DIR"):
        env.pop(name, None)
    for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH"):
        kept = []
        for entry in env.get(name, "").split(os.pathsep):
            if not entry:
                continue
            path = Path(entry).resolve()
            if any(path == root or path.is_relative_to(root) for root in roots):
                continue
            kept.append(entry)
        if kept:
            env[name] = os.pathsep.join(kept)
        else:
            env.pop(name, None)
    return env


# The oldest Python an engine still installs into.
MIN_PYTHON = (3, 10)
_ANSWER = "import sys; print('.'.join(map(str, sys.version_info[:2])))"
_answers: dict[str, tuple[int, int] | None] = {}


def _installs() -> list[str]:
    """Where the python.org installer puts a Python on Windows."""
    found: list[str] = []
    for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        raw = os.environ.get(key, "")
        if not raw:
            continue
        root = Path(raw) / "Programs" / "Python" if key == "LOCALAPPDATA" else Path(raw)
        if not root.is_dir():
            continue
        folders = (d for d in root.iterdir() if d.name.casefold().startswith("python3"))
        for folder in sorted(folders, reverse=True):
            exe = folder / "python.exe"
            if exe.is_file():
                found.append(str(exe))
    return found


def _version(exe: str) -> tuple[int, int] | None:
    """What that interpreter answers when asked, or None when it is not a Python.

    On Windows the first `python.exe` on PATH is usually the Microsoft Store's
    alias, which is not a Python: it prints "Python was not found ... install it
    from the Microsoft Store" and exits, and its words used to be the error the
    app showed the user. Asking is what tells the two apart.
    """
    if exe not in _answers:
        try:
            result = subprocess.run(
                [exe, "-c", _ANSWER],
                capture_output=True,
                env=_external_env(),
                creationflags=NO_WINDOW,
                **UTF8,
            )
        except OSError:
            _answers[exe] = None
        else:
            parts = result.stdout.strip().split(".")
            _answers[exe] = (int(parts[0]), int(parts[1])) if len(parts) == 2 and all(p.isdigit() for p in parts) else None
    return _answers[exe]


def _names() -> list[str]:
    """The interpreters the app could build an environment with, best guess first."""
    names = [_which("python3"), _which("python")]
    if sys.platform == "win32":
        # `py` is the launcher the python.org installer ships, and it resolves to
        # a real install; the folders it installs to are searched too, because
        # the installer offers no PATH entry at all.
        names = [_which("py"), *_installs(), *names]
    return names


def _python(python: str | None = None) -> str | None:
    """A Python the user can install models into; a frozen app has none of its own.

    A Python named in the options is used only when it answers: a path left over
    from an older install would otherwise be handed to `subprocess` and die there,
    which is how an install can stop with no word said about it.

    An environment the app built for one use is not a base for another, so it is
    dropped here rather than at the install: a page that asks whether an install is
    possible has to answer with the same Python the install would use.
    """
    if python and _version(python) and not _own(python):
        return python
    for exe in _names():
        version = _version(exe) if exe else None
        if version and version >= MIN_PYTHON:
            return exe
    return None


def _bounded(python: str | None, maximum: tuple[int, int]) -> str | None:
    """A machine Python under `maximum`, for a package that refuses a newer one.

    rembg will not install on 3.14, and a machine whose `python3` is newer still has
    its older installs under their versioned names, so those names are asked too.
    A named Python that is not one, or is an environment the app built for a voice, is
    dropped the same way `_python` drops it.
    """
    if python and _version(python) and not _own(python):
        return python
    older = [f"python3.{minor}" for minor in range(maximum[1] - 1, MIN_PYTHON[1] - 1, -1)]
    for exe in (*_names(), *(_which(name) for name in older)):
        version = _version(exe) if exe else None
        if version and MIN_PYTHON <= version < maximum:
            return exe
    return None


def has_python(python: str | None = None) -> bool:
    """Whether this machine has a Python an engine could be built with."""
    return bool(_python(python))


def _pythons(python: str | None = None) -> list[str]:
    """Every interpreter the app could speak with: the one named, then the ones it built.

    The engines live in interpreters the app made for them, which are not on `PATH`,
    so asking only the machine's Python would report an installed engine as missing.
    """
    found: list[str] = []
    for exe in (_python(python), *(speech_python(settings.speech_env(name)) for name in PACKAGES)):
        if exe and os.path.exists(exe) and exe not in found:
            found.append(exe)
    return found


def _own(exe: str | None) -> bool:
    """Whether `exe` is the interpreter of an environment the app made for itself.

    Each of those is one use's own: one per speech engine, and one for the cover
    models. Handing one to the step that builds or fills another puts two uses in one
    environment, which is what splitting them was for.

    An environment is recognised by its folder. A venv's `bin/python` is a link to the
    interpreter it was built from, so resolving the interpreter answers with *that* one:
    a machine Python that several environments were built from would then read as one of
    them, and the choice the user made would be dropped for the base it already is.
    """
    if not exe:
        return False
    folder = Path(exe).parent.parent.resolve()
    made = {settings.cover_env().resolve(), *(settings.speech_env(name).resolve() for name in PACKAGES)}
    return folder in made


def _speak_script(engine: str) -> Path:
    """The helper a Python outside the app runs to speak a whole batch.

    Each engine gets its own file because each one loads its model differently,
    and none of them can be imported by the app itself: the binaries carry no
    torch and no onnxruntime.
    """
    name = f"{engine}_speak.py"
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / name
    return Path(__file__).parent / name


# Spawning a Python to look for a package is cheap but not free, and the options
# page asks on every relabel. The version travels in the same answer, so the page
# can name it without asking that Python a second time.
_package_cache: dict[tuple[str, str], tuple[bool, str | None]] = {}


def _package_state(engine: str, exe: str | None) -> tuple[bool, str | None]:
    """Whether `exe` can speak with `engine`, and which version of it it holds.

    find_spec only looks the package up: importing any of them pulls torch
    or onnxruntime in, which is what asking costs. The runtime is looked up
    the same way, because the engine package alone is not enough to speak with.
    The version is read off the package's own metadata, which is what pip wrote
    there, and is left out when the package has none.
    """
    if not exe:
        return False, None
    key = (exe, engine)
    if key not in _package_cache:
        names = [MODULES[engine], *RUNTIMES.get(engine, ())]
        probe = (
            "import importlib.metadata as m, importlib.util as u\n"
            f"print(all(u.find_spec(n) is not None for n in {names!r}))\n"
            f"try:\n    print(m.version({PACKAGES[engine]!r}))\n"
            "except Exception:\n    pass\n"
        )
        result = subprocess.run(
            [exe, "-I", "-c", probe], capture_output=True, env=_external_env(), creationflags=NO_WINDOW, **UTF8
        )
        answer = result.stdout.split()
        found = answer[:1] == ["True"]
        _package_cache[key] = (found, answer[1] if found and len(answer) > 1 else None)
    return _package_cache[key]


def _has_package(engine: str, exe: str | None) -> bool:
    return _package_state(engine, exe)[0]


def package_version(engine: str, python: str | None = None) -> str | None:
    """Which version of `engine`'s package the interpreter that speaks with it holds."""
    for exe in _pythons(python):
        found, version = _package_state(engine, exe)
        if found:
            return version
    return None


def available(name: str, python: str | None = None) -> bool:
    if name == ESPEAK:
        return _which("espeak-ng") or _which("espeak")
    if name == SAY:
        return sys.platform == "darwin" and _which("say")
    if name == SAPI:
        # pwsh runs on Linux and macOS, but System.Speech is Windows only.
        return sys.platform == "win32" and (_which("powershell") or _which("pwsh"))
    if name == COMMAND:
        return True
    if name in PACKAGES:
        return any(_has_package(name, exe) for exe in _pythons(python))
    return False


GET_PIP = "https://bootstrap.pypa.io/get-pip.py"

# What each engine is called to a person. The order is the order the options page
# lists them in, and the text the install errors use.
LABELS = {
    PIPER: "Piper",
    ESPEAK: "espeak-ng",
    SAY: "macOS say",
    SAPI: "Windows speech",
    COQUI: "Coqui TTS",
    CHATTERBOX: "Chatterbox",
    COMMAND: "custom command",
}


def speech_python(env: Path) -> str:
    """The interpreter of the environment `env` holds, whether it was built or not."""
    return str(env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))


def make_speech_env(engine: str) -> str:
    """Build the app's own Python environment for `engine`, and return its interpreter."""
    return make_env(settings.speech_env(engine), LABELS[engine])


def make_env(env: Path, label: str, python: str | None = None, maximum: tuple[int, int] | None = None) -> str:
    """Build the app's own Python environment at `env`, and return its interpreter.

    The machine's Python is not a safe place to install: Debian 13 and Fedora mark
    it externally managed and ship no pip module at all, so `python3 -m pip install`
    there fails before it starts. A venv of our own needs no root and leaves the
    system alone. Debian's own venv cannot bootstrap pip either, so pip is fetched
    when `ensurepip` is missing; where it cannot be fetched, an environment that
    reads the system's packages runs the machine's own pip instead.

    `maximum` is the newest Python the thing being installed runs on, so the
    environment is not built with an interpreter its packages refuse.

    A Python the app built for another use is not a base: it is one environment's
    interpreter, and building a second one from it puts two uses in one place.
    """
    if _own(python):
        log.info("%s: %s is an environment the app made for another use", label, python)
        python = None
    exe = speech_python(env)
    if os.path.exists(exe):
        if _has_pip(exe):
            return exe
        # An environment left behind by a run that could not fetch pip has an
        # interpreter and nothing to install with: it has to be fixed, not reused.
        log.info("%s has no pip", env)
        try:
            _bootstrap_pip(exe)
            return exe
        except TtsError as exc:
            log.info("%s: making a new environment", exc)
            shutil.rmtree(env, ignore_errors=True)
    base = _bounded(python, maximum) if maximum else _python(python)
    if not base:
        wanted = ".".join(map(str, MIN_PYTHON))
        if maximum:
            wanted += f" and under {'.'.join(map(str, maximum))}"
        raise TtsError(
            f"no Python to build a {label} environment with: install Python {wanted} "
            f"from python.org, or set the {label} Python in the options"
        )
    env.parent.mkdir(parents=True, exist_ok=True)
    log.info("making a %s environment in %s", label, env)
    result = _venv(base, env, [])
    if result is None:
        raise TtsError(f"could not run {base} to build the {label} environment: it does not start")
    if result.returncode == 0 and _has_pip(exe):
        return exe
    # Half an environment is worse than none: the retry has to start clean. A
    # venv that came back without pip is half an environment too.
    shutil.rmtree(env, ignore_errors=True)
    log.info(
        "this Python cannot make an environment with pip: %s",
        _reason(result) if result.returncode else "the environment it made has no pip",
    )
    result = _venv(base, env, ["--without-pip"])
    if result is None:
        raise TtsError(f"could not run {base} to build the {label} environment: it does not start")
    if result.returncode:
        raise TtsError(f"could not make a Python environment: {_reason(result)}")
    try:
        _bootstrap_pip(exe)
    except TtsError as exc:
        # pip could not be fetched, so the only pip left is the machine's own. An
        # environment that reads the system's packages can run it, and pip still
        # installs inside the environment.
        log.info("%s: trying the machine's own pip", exc)
        if not _shared_pip(base, env):
            raise TtsError(
                f"no pip for the {label} environment: install Python's venv package "
                f"(on Debian: apt install python3-venv), or set a {label} Python in the options"
            ) from exc
    return exe


def _venv(base: str, env: Path, extra: list[str]) -> subprocess.CompletedProcess | None:
    """`python -m venv` on `base`, or None when the interpreter cannot be started.

    A Python that answers the app's probe and is gone by the time the environment
    is made fails as an OSError inside `subprocess`; read as a command that failed,
    it becomes one sentence in the journal instead of a thread that dies quietly.
    """
    try:
        return subprocess.run(
            [base, "-m", "venv", *extra, str(env)],
            capture_output=True,
            env=_external_env(),
            creationflags=NO_WINDOW,
            **UTF8,
        )
    except OSError:
        return None


def _reason(result: subprocess.CompletedProcess) -> str:
    """What a failed command said, as one line: its own words, from the end."""
    text = " ".join((result.stderr or result.stdout or "").split())
    return text[-200:] if text else "no reason given"


def _shared_pip(base: str, env: Path) -> bool:
    """Rebuild `env` reading the system's packages, if that gives it a working pip."""
    shutil.rmtree(env, ignore_errors=True)
    result = _venv(base, env, ["--without-pip", "--system-site-packages"])
    if result is None or result.returncode:
        return False
    exe = speech_python(env)
    if not _has_pip(exe):
        return False
    log.info("pip comes from the machine's Python")
    return True


def _has_pip(exe: str) -> bool:
    """Whether that interpreter can run pip as a module."""
    try:
        return (
            subprocess.run(
                [exe, "-m", "pip", "--version"], capture_output=True, env=_external_env(), creationflags=NO_WINDOW
            ).returncode
            == 0
        )
    except OSError:
        return False


def _bootstrap_pip(exe: str) -> None:
    """Give an environment made with `--without-pip` its pip."""
    log.info("this Python has no ensurepip: fetching pip")
    try:
        with urllib.request.urlopen(GET_PIP, timeout=60) as response:
            handle, name = tempfile.mkstemp(prefix="get-pip-", suffix=".py")
            # The descriptor mkstemp leaves open is what makes Windows refuse to
            # delete the file afterwards.
            os.close(handle)
            script = Path(name)
            script.write_bytes(response.read())
    except OSError as exc:
        raise TtsError(f"could not reach {GET_PIP}: {exc}") from exc
    try:
        result = subprocess.run(
            [exe, str(script)], capture_output=True, env=_external_env(), creationflags=NO_WINDOW, **UTF8
        )
    except OSError as exc:
        raise TtsError(f"the environment's Python cannot run: {exc}") from exc
    finally:
        script.unlink(missing_ok=True)
    if result.returncode:
        raise TtsError(f"could not install pip into the environment: {_reason(result)}")


def _stream(exe: str, args: list[str], label: str) -> None:
    """Run a long download in `exe`, logging its output line by line.

    A silent minute and a half looks like a hang, and a torch wheel is a silent
    minute and a half.
    """
    log.info("%s: %s", label, " ".join(args[:4]))
    try:
        process = subprocess.Popen(
            [exe, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=_external_env(),
            creationflags=NO_WINDOW,
            **UTF8,
        )
    except OSError as exc:
        raise TtsError(f"could not run {exe}: {exc}") from exc
    assert process.stdout is not None
    for line in process.stdout:
        if line.strip():
            log.info("%s: %s", label, line.strip())
    if process.wait():
        raise TtsError(f"{label} failed in {exe}: {' '.join(args)}")


def install_engine(engine: str, python: str | None = None, lang: str | None = None) -> str:
    """Install `engine`'s package, and answer which interpreter now has it.

    Asked for rather than done on the side: the torch engines are a download of a
    gigabyte or more.

    With no Python named, the app installs into one it made itself: the machine's
    own Python refuses the install on Debian 13 and Fedora.

    For the two engines that speak with torch, torch goes in first, from the CPU
    index on Linux. Asked for alongside the engine, pip takes the PyPI build of it, and
    on Linux that build drags the CUDA libraries and triton down with it — over a
    gigabyte, on a machine that is going to speak on the CPU. Coqui asks for no torch
    of its own, so an install that does not name it leaves the engine unable to speak.

    Piper also gets one voice per language: the package alone has no weights, and
    `auto` looks for a voice on disk before it looks for the package.
    """
    package = PACKAGES.get(engine)
    if package is None:
        raise TtsError(f"{LABELS.get(engine, engine)} is not something the app can install")
    if _own(python):
        log.info("%s: %s is an environment the app made for another use", LABELS[engine], python)
        python = None
    exe = _python(python) if python else make_speech_env(engine)
    if not exe:
        raise TtsError(
            f"no Python to install {package} into: set the {LABELS[engine]} Python in the options, "
            "or pass --tts-python"
        )
    torch_args = list(COQUI_TORCH) if engine == COQUI else ["torch", "torchaudio"]
    coqui_extra = [*COQUI_EXTRA, *COQUI_TORCH] if engine == COQUI else []
    cpu_torch = ["--extra-index-url", CPU_TORCH] if engine in TORCH_ENGINES and sys.platform == "linux" else []
    if engine == COQUI or cpu_torch:
        index = ["--index-url", CPU_TORCH] if cpu_torch else []
        try:
            _stream(exe, ["-m", "pip", "install", *index, *torch_args, *PIP_RETRIES], "pip")
        except TtsError as exc:
            # The CPU index is a second host. Where it cannot be reached, the engine
            # install still has the PyPI wheel to fall back on.
            log.info("%s: %s", CPU_TORCH, exc)
    _stream(exe, ["-m", "pip", "install", "--upgrade", package, *coqui_extra, *PIP_RETRIES, *cpu_torch], "pip")
    _package_cache.clear()
    log.info("%s is installed in %s", package, exe)
    if engine == PIPER:
        install_voices(exe, lang)
    return exe


def engine_python(engine: str, python: str | None = None) -> str:
    """The interpreter that has `engine`: the one named, else the one the app built."""
    for exe in _pythons(python):
        if _has_package(engine, exe):
            return exe
    raise TtsError(f"{LABELS[engine]} is not installed: install it from the speech page first")


def _download_voice(exe: str, voice: str, folder: Path) -> Path:
    _stream(exe, ["-m", "piper.download_voices", voice, "--data-dir", str(folder)], "piper")
    path = folder / f"{voice}.onnx"
    if not path.is_file():
        raise TtsError(f"the {voice} voice did not arrive in {folder}")
    log.info("%s is in %s", voice, folder)
    return path


def _download_model(exe: str, engine: str, model: str | None) -> None:
    """Load the model with nothing to say: for the torch engines, the load is the download.

    Their weights otherwise arrive in the middle of a conversion, a gigabyte at a time,
    while the user waits on a run that has not started speaking.
    """
    manifest: dict = {"phrases": [], "outs": [], "device": "auto"}
    if model:
        manifest["model"] = model
    with tempfile.TemporaryDirectory(prefix=f"daisy2telmi-{engine}-") as tmp:
        path = Path(tmp) / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        _stream(exe, ["-I", str(_speak_script(engine)), str(path)], LABELS[engine])


def download_voice(voice: str, python: str | None = None, engine: str = PIPER) -> Path | None:
    """Download one voice's weights, and answer where the app can point at them.

    The weights are the one part of a speech engine the app never ships: a Piper voice
    is tens of megabytes and a torch model a gigabyte, and the machine that speaks the
    cards should fetch its own. Piper's land in the app's voice folder; the torch
    engines keep theirs in a cache of their own, so they answer with nothing.
    """
    if engine in MODEL_ENGINES:
        _download_model(engine_python(engine, python), engine, voice if engine == COQUI else None)
        return None
    folder = settings.speech_voices()
    folder.mkdir(parents=True, exist_ok=True)
    return _download_voice(engine_python(PIPER, python), voice, folder)


def coqui_models(code: str) -> list[str]:
    """The Coqui models this app can speak `code` with."""
    models = list(COQUI_MODELS.get(code, []))
    if code in COQUI_CLONE_LANGUAGES and COQUI_MULTILINGUAL not in models:
        models.append(COQUI_MULTILINGUAL)
    return models


def downloadable(engine: str, code: str) -> list[str]:
    """What the voice button can fetch for this engine and language.

    Piper's voices are files the app can see, so the ones already on disk are left off
    the list. The torch engines keep theirs where the app cannot look, so their models
    are listed as they are: one already downloaded is answered by the engine in a second.
    """
    if engine in (AUTO, PIPER):
        have = set(piper_voices(code))
        return [name for name in PIPER_VOICES.get(code, []) if name not in have]
    if engine == COQUI:
        return coqui_models(code)
    if engine == CHATTERBOX:
        return [CHATTERBOX_MODEL]
    return []


def default_voice(code: str) -> str | None:
    """The voice a language gets when the app installs one: the first on its list."""
    return (PIPER_VOICES.get(code) or [None])[0]


def install_voices(exe: str, lang: str | None = None) -> list[str]:
    """Download the default Piper voice of every language, and answer which arrived.

    Piper with no voice on disk is an engine `auto` walks past: it looks for a voice
    before it looks for the package. The language in use goes first so the app can
    speak as soon as the first download lands, and a voice that will not arrive is
    logged and left to the speech page rather than stopping the install.
    """
    folder = settings.speech_voices()
    folder.mkdir(parents=True, exist_ok=True)
    order = [lang, *sorted(set(PIPER_VOICES) - {lang})] if lang else sorted(PIPER_VOICES)
    arrived: list[str] = []
    for code in order:
        name = default_voice(code)
        if not name:
            continue
        if (folder / f"{name}.onnx").is_file():
            arrived.append(name)
            continue
        try:
            _download_voice(exe, name, folder)
        except TtsError as exc:
            log.info("%s: %s", name, exc)
            continue
        arrived.append(name)
    return arrived


def engines(python: str | None = None) -> list[Engine]:
    return [
        Engine(name, LABELS[name], bool(available(name, python)))
        for name in ENGINES
        if name not in (AUTO, OFF)
    ]


def resolve(engine: str, lang: Language, python: str | None = None) -> str:
    """Pick an engine. `auto` takes the lightest one that can speak `lang`.

    Piper wins when it is installed and has a voice for the language on disk: it is
    neural, so it is the only one of the light engines that sounds like a person, and
    it runs on a CPU. espeak-ng follows, because it covers all ten languages with
    nothing installed at all.
    """
    if engine == OFF:
        return OFF
    if engine == AUTO:
        for name in PREFERRED:
            if not available(name, python):
                continue
            if name == PIPER and piper_voice(lang) is None:
                continue
            return name
        raise TtsError(
            "no speech engine found. Install espeak-ng "
            "(macOS: brew install espeak-ng, Debian/Ubuntu: apt install espeak-ng), "
            "or install Piper from the speech page."
        )
    if engine not in ENGINES:
        raise TtsError(f"unknown speech engine {engine!r}; choose from {', '.join(ENGINES)}")
    if engine in PACKAGES and not _pythons(python):
        raise TtsError(
            f"{LABELS[engine]} runs in your own Python: pass --tts-python with that interpreter"
        )
    if engine in PACKAGES and not available(engine, python):
        raise TtsError(
            f"{LABELS[engine]} is not installed: pip install {PACKAGES[engine]} into a Python of your "
            "own and point --tts-python at it, or use the Install button on the speech page"
        )
    if engine != COMMAND and not available(engine, python):
        raise TtsError(f"{engine} is not available on this machine")
    return engine


def piper_voices(lang: Language | str, any_language: bool = False) -> list[str]:
    """The Piper voices already downloaded: for `lang`, or for every language.

    The ones this app lists come first, in the order it lists them; a voice the user
    put in the folder themselves is still offered, at the end.
    """
    code = lang.code if isinstance(lang, Language) else str(lang)
    pattern = "*_*-*.onnx" if any_language else f"{code}_*-*.onnx"
    found = {path.name[: -len(".onnx")] for path in settings.speech_voices().glob(pattern)}
    order = [code, *(other for other in PIPER_VOICES if other != code)] if any_language else [code]
    listed = [name for other in order for name in PIPER_VOICES.get(other, []) if name in found]
    return listed + sorted(found - set(listed))


def piper_voice(lang: Language | str, voice: str | None = None) -> Path | None:
    """The model file for one Piper voice, or None when it was never downloaded."""
    name = voice or (piper_voices(lang) or [None])[0]
    if not name:
        return None
    path = Path(name)
    if path.is_file():
        return path
    path = settings.speech_voices() / f"{name}.onnx"
    return path if path.is_file() else None


def voices(engine: str, lang: Language, any_language: bool = False) -> list[str]:
    """Voices the engine offers for `lang`, for the options page to list.

    `any_language` adds the voices already downloaded for the other languages. Only
    Piper keeps its voices as files the app can list; the machine's own engines are
    asked language by language.
    """
    if engine == PIPER:
        return piper_voices(lang, any_language)
    if engine == COQUI:
        return coqui_models(lang.code)
    if engine == CHATTERBOX:
        # One model reads every language and carries no voice names beside it: the box
        # lists the model itself, so the one an install fetched is visible once it lands.
        return [CHATTERBOX_MODEL]
    if engine == ESPEAK and (exe := _which("espeak-ng") or _which("espeak")):
        return _lines(exe, ["--voices=" + lang.espeak], _espeak_env(), skip_header=True)
    if engine == SAY and (exe := _which("say")):
        result = subprocess.run([exe, "-v", "?"], capture_output=True, creationflags=NO_WINDOW, **UTF8)
        wanted = lang.locale.replace("-", "_")
        return [
            line.split()[0]
            for line in result.stdout.splitlines()
            if len(line.split()) > 1
            and (line.split()[1] == wanted or line.split()[1].split("_")[0] == lang.code)
        ]
    if engine == SAPI and (exe := _which("powershell") or _which("pwsh")):
        script = (
            "[System.Speech.Synthesis.SpeechSynthesizer]::new().GetInstalledVoices() |"
            " ForEach-Object { $_.VoiceInfo.Name + \"`t\" + $_.VoiceInfo.Culture.Name }"
        )
        result = _run_powershell(exe, script)
        return [line.split("\t")[0] for line in result.splitlines() if lang.code in line.lower()]
    return []


def _lines(exe: str, args: list[str], env: dict[str, str] | None = None, skip_header: bool = False) -> list[str]:
    result = subprocess.run([exe, *args], capture_output=True, env=env, creationflags=NO_WINDOW, **UTF8)
    rows = result.stdout.splitlines()[1:] if skip_header else result.stdout.splitlines()
    names = []
    for row in rows:
        columns = row.split()
        if len(columns) >= 4:
            names.append(columns[3])
    return names


def _run_powershell(exe: str, script: str) -> str:
    # -EncodedCommand keeps non-ASCII phrases (Arabic, Chinese) intact and avoids quoting.
    payload = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", payload],
        capture_output=True,
        creationflags=NO_WINDOW,
        **UTF8,
    )
    if result.returncode != 0:
        raise TtsError(f"speech command failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def _render(
    engine: str,
    phrase: str,
    lang: Language,
    voice: str | None,
    command: str | None,
    out: Path,
    speed: str = "normal",
) -> None:
    if engine == ESPEAK:
        exe = _which("espeak-ng") or _which("espeak")
        voice_name = voice or lang.espeak
        _check(
            [exe, "-v", voice_name, "-s", str(RATES.get(speed, SPEAKING_RATE)), "-w", str(out), "--", phrase],
            "espeak-ng",
            _espeak_env(),
        )
    elif engine == SAY:
        # Without a matching voice, say reads foreign text with the default one
        # and mangles it, so pick one for the language rather than trusting -v.
        voice = voice or (voices(SAY, lang) or [None])[0]
        args = ["-r", str(RATES.get(speed, SPEAKING_RATE))]
        if voice:
            args += ["-v", voice]
        elif lang.code != "en":
            log.warning("no %s voice installed for `say`; the default voice will read it", lang.name)
        _check(["say", *args, "-o", str(out), "--", phrase], "say")
    elif engine == SAPI:
        exe = _which("powershell") or _which("pwsh")
        # A single-quoted PowerShell string only ends at a doubled quote, and book
        # text is full of apostrophes.
        spoken = phrase.replace("'", "''")
        select = f"$s.SelectVoice('{voice}');" if voice else ""
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=[System.Speech.Synthesis.SpeechSynthesizer]::new();"
            f"{select}"
            f"$s.Rate={SAPI_RATES.get(speed, 0)};"
            f"$s.SetOutputToWaveFile('{out}');$s.Speak('{spoken}');$s.Dispose();"
        )
        _run_powershell(exe, script)
    elif engine == COMMAND:
        if not command:
            raise TtsError("--tts command needs --tts-command with {text}, {out} and {lang} placeholders")
        import shlex

        argv = [
            part.format(text=phrase, out=str(out), lang=lang.code, locale=lang.locale, voice=voice or "")
            for part in shlex.split(command)
        ]
        _check(argv, "custom speech command")
    else:
        raise TtsError(f"cannot speak with engine {engine!r}")


def _check(argv: list[str], label: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    log.debug("running: %s", " ".join(argv))
    result = subprocess.run(argv, capture_output=True, env=env, creationflags=NO_WINDOW, **UTF8)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        # The last line of a traceback is the reason; the last line of a message wrapped
        # in a code fence is the fence.
        reason = next((line.strip() for line in reversed(detail) if any(char.isalnum() for char in line)), "")
        raise TtsError(f"{label} failed: {reason or 'exit ' + str(result.returncode)}")
    return result


def _to_spec(raw: Path, dest: Path, engine: str, phrase: str, loudness: str) -> None:
    if not raw.is_file() or raw.stat().st_size == 0:
        raise TtsError(f"{engine} produced no audio for {phrase!r}")
    audio.convert_to_spec(raw, dest, loudness)


def _speak_one(
    phrase: str,
    lang: Language,
    dest: Path,
    engine: str,
    voice: str | None,
    command: str | None,
    loudness: str,
    speed: str = "normal",
) -> None:
    suffix = ".aiff" if engine == SAY else ".wav"
    with tempfile.TemporaryDirectory(prefix="daisy2telmi-tts-") as tmp:
        raw = Path(tmp) / f"speech{suffix}"
        _render(engine, phrase, lang, voice, command, raw, speed)
        _to_spec(raw, dest, engine, phrase, loudness)
    log.debug("speech via %s: %r -> %s", engine, phrase, dest.name)


def _speak_batch(
    engine: str,
    phrases: list[str],
    lang: Language,
    dests: list[Path],
    voice: str | None,
    clip: str | None,
    python: str | None,
    device: str,
    speed: str,
    expression: str,
    loudness: str,
) -> None:
    """One process for the whole batch: loading a neural model costs far more
    than speaking a chapter number, and it would otherwise happen once per card."""
    exe = engine_python(engine, python)
    manifest: dict = {
        "phrases": phrases,
        "outs": [],
        "lang": lang.code,
        "device": device,
    }
    if engine == PIPER:
        model = piper_voice(lang, voice)
        if model is None:
            raise TtsError(
                f"no Piper voice for {lang.name} is downloaded: pick one on the speech page and "
                "use Install voice"
            )
        manifest["model"] = str(model)
        manifest["length_scale"] = LENGTH_SCALES.get(speed, 1.0)
    elif engine == COQUI:
        listed = voices(COQUI, lang)
        # The cloning model is never the app's own pick: it reads with a recording, and
        # the app has one only when the user gave it.
        alone = [model for model in listed if model != COQUI_MULTILINGUAL]
        model = voice or (alone or listed or [None])[0]
        if not model:
            raise TtsError(f"Coqui has no model listed for {lang.name}: name one with --tts-voice")
        manifest["model"] = model
        manifest["clip"] = clip
        if model == COQUI_MULTILINGUAL and not clip:
            raise TtsError(
                f"{COQUI_MULTILINGUAL} reads with a cloned voice: give it a recording in the Reference clip "
                "field (--tts-clip) or pick another model"
            )
    else:
        manifest["clip"] = clip
        pair = CHATTERBOX_TUNING.get(expression) or CHATTERBOX_TUNING["natural"]
        manifest["exaggeration"], manifest["cfg_weight"] = pair
    label = LABELS[engine]
    log.info("speaking %d phrase(s) with %s in %s", len(phrases), label, exe)
    with tempfile.TemporaryDirectory(prefix=f"daisy2telmi-{engine}-") as tmp:
        folder = Path(tmp)
        raw = [folder / f"speech{k}.wav" for k in range(len(phrases))]
        manifest["outs"] = [str(path) for path in raw]
        manifest_path = folder / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        result = _check([exe, "-I", str(_speak_script(engine)), str(manifest_path)], engine, _external_env())
        # The script reports the device it settled on, so a run that silently
        # stayed on the CPU is visible in the log.
        for line in result.stdout.splitlines():
            if line.startswith(f"{engine} "):
                log.info(line)
        for phrase, source, dest in zip(phrases, raw, dests):
            _to_spec(source, dest, engine, phrase, loudness)


def synthesize_all(
    phrases: list[str],
    lang_code: str,
    dests: list[Path],
    engine: str = AUTO,
    voice: str | None = None,
    command: str | None = None,
    python: str | None = None,
    clip: str | None = None,
    device: str = AUTO,
    speed: str = "normal",
    expression: str = "natural",
    loudness: str | None = None,
) -> None:
    """Speak every phrase into `dests`, one file each.

    `loudness` is the ffmpeg chain the phrase is levelled to; it defaults to
    `card_loudness(None)`, the level a card takes when the story was never measured.
    """
    if not phrases:
        return
    if len(phrases) != len(dests):
        raise TtsError("every phrase needs an output file")
    lang = language(lang_code)
    chosen = resolve(engine, lang, python)
    if chosen == OFF:
        raise TtsError("speech is switched off")
    chain = card_loudness(None) if loudness is None else loudness
    if chosen in PACKAGES:
        _speak_batch(chosen, list(phrases), lang, list(dests), voice, clip, python, device, speed, expression, chain)
        return
    for phrase, dest in zip(phrases, dests):
        _speak_one(phrase, lang, dest, chosen, voice, command, chain, speed)


def synthesize(
    phrase: str,
    lang_code: str,
    dest: Path,
    engine: str = AUTO,
    voice: str | None = None,
    command: str | None = None,
    python: str | None = None,
    clip: str | None = None,
    device: str = AUTO,
    speed: str = "normal",
    expression: str = "natural",
) -> None:
    """Speak `phrase` into `dest` as an MP3 in the Telmi audio spec."""
    synthesize_all([phrase], lang_code, [dest], engine, voice, command, python, clip, device, speed, expression)


_SENTENCE_BREAK = re.compile(r"(?<=[.!?:;…])\s+")


def _chunks(text: str, limit: int = NARRATION_CHUNK) -> list[str]:
    """Split narration into sentence-sized phrases, none longer than `limit`."""
    out: list[str] = []
    current = ""
    for sentence in (s.strip() for s in _SENTENCE_BREAK.split(text)):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if current:
                out.append(current)
                current = ""
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if not sentence:
            continue
        if current and len(current) + 1 + len(sentence) > limit:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out


def narrate(
    text: str,
    lang_code: str,
    dest: Path,
    engine: str = AUTO,
    voice: str | None = None,
    command: str | None = None,
    python: str | None = None,
    clip: str | None = None,
    device: str = AUTO,
    speed: str = "normal",
    expression: str = "natural",
) -> None:
    """Speak a whole part of a book into `dest`, chunked and joined back.

    A text-only pack carries no audio at all, so its scenes are made here. The
    pieces are already at the Telmi spec, so joining them costs no re-encode.
    """
    phrases = _chunks(text)
    if not phrases:
        raise TtsError("nothing to speak")
    with tempfile.TemporaryDirectory(prefix="daisy2telmi-narration-") as tmp:
        parts = [Path(tmp) / f"part{index}.mp3" for index in range(len(phrases))]
        synthesize_all(
            phrases, lang_code, parts, engine, voice, command, python, clip, device, speed, expression, UNLEVELLED
        )
        audio.render([AudioSegment(part) for part in parts], dest)
