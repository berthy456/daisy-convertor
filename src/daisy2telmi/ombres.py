"""Draw a Lunii cover with the shadow-and-light models.

The pipeline cuts the book's cover down to its main subject, paints it with a
style model, then rebuilds it out of three tones and a light outline on a black
ground — the way a Lunii card reads at 320x240. It runs in a Python the app built
for it, because none of the models can be imported by the app itself: they need
onnxruntime, OpenCV and rembg, and a 180 MB model each.

The picture it starts from is always the one the user cropped: the crop and the
zoom are applied first, and their result is this pipeline's input.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from . import images, settings, tts
from .extractor import Book
from .proc import NO_WINDOW, UTF8

log = logging.getLogger(__name__)

LABEL = "Lunii cover"

# The snapshot the pipeline was tested on. These repositories update often, and a
# newer build of any of them either changes what the cover looks like or stops
# installing at all, so every name is pinned to the version that worked.
PACKAGES = (
    "pillow==11.3.0",
    "numpy==2.2.6",
    "opencv-python-headless==4.12.0.88",
    "onnxruntime==1.26.0",
    "requests==2.32.5",
    "rembg[cpu]==2.0.66",
)

# What the pipeline imports at run time, and the package whose version is named
# back to the user.
MODULES = ("rembg", "cv2", "onnxruntime", "numpy", "PIL")
VERSION_OF = "rembg"

# rembg refuses to install on 3.14, and onnxruntime has no wheel for it either.
MAX_PYTHON = (3, 14)

# The models, each pinned to a revision of its repository and to its own bytes:
# a repository's `main` moves, and the file it serves next is not the one the
# pipeline was tested on. A download whose hash does not match is thrown away.
MODELS: dict[str, tuple[str, str, int]] = {
    "isnet-general-use.onnx": (
        "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx",
        "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a",
        178_648_008,
    ),
    "face_paint_512_v2_0.onnx": (
        "https://huggingface.co/akhaliq/AnimeGANv2-ONNX/resolve/980ee341c8a3b45ae59bb10072a4f0383d96811a/face_paint_512_v2_0.onnx",
        "1381b17ed988e14a1f3cf8954d88073c0884ff4b70128ebe599f0d6021bca63e",
        8_594_990,
    ),
}

# The model that cuts the subject out. rembg looks it up in U2NET_HOME, which is
# set to the app's own model folder, so it never downloads one of its own accord.
CUT_MODEL = "isnet-general-use"
PAINT_MODEL = "face_paint_512_v2_0.onnx"


@dataclass(frozen=True)
class Param:
    """One of the fine-tuning values the Advanced page holds: its default and the
    range the slider may move it over."""

    default: float
    low: float
    high: float
    step: float
    whole: bool = False


# The values worth tuning on a cover. The rest of the pipeline's numbers are left
# at the tested defaults: they set the card's own sizes and the bands the tones
# are read against, and moving them only moves the picture away from the one the
# snapshot was checked against.
PARAMS: dict[str, Param] = {
    "blur": Param(1.0, 0.0, 5.0, 0.5),
    "paint_blend": Param(0.7, 0.0, 1.0, 0.05),
    "keep_ratio": Param(0.15, 0.0, 1.0, 0.05),
    "clothes_at": Param(0.45, 0.0, 1.0, 0.05),
    "white_value": Param(255, 0, 255, 1, True),
    "gray_value": Param(165, 0, 255, 1, True),
    "dark_value": Param(55, 0, 255, 1, True),
    "dark_below": Param(45, 0, 255, 1, True),
    "outline": Param(3, 0, 10, 1, True),
    "supersample": Param(3, 1, 4, 1, True),
    "contrast_boost": Param(2.0, 0.0, 10.0, 0.1),
    "shine_at": Param(97, 90, 100, 1, True),
}

# The style model is a yes or a no, not a slider.
PAINT = "paint"

# The models answer one picture the same way every time, so a second cover of the
# same crop comes from asking the pipeline a different way. Each set stands on the
# values as they stand and moves only what changes how the card looks.
VARIANTS: tuple[dict[str, float], ...] = (
    {},
    {"paint_blend": 0.45},
    {"paint_blend": 0.9, "keep_ratio": 0.05},
    {"contrast_boost": 1.4, "shine_at": 92},
    {"blur": 2.0, "gray_value": 140},
)

# What a picture this pipeline drew is named after, so it is never mistaken for the
# one it was drawn from, and a second run can find its way back to that one.
SUFFIX = "-ombres"

# A name this pipeline gave a picture, with the variant number it may carry behind it.
_DRAWN_TAIL = re.compile(rf"{SUFFIX}\d*$")

# The bands the midtones are read against, the outline's own tone, the smallest
# shine patch kept, and how far the local contrast is pushed.
MID_MIN = 55
MID_MAX = 200
OUTLINE_VALUE = 255
SHINE_MIN_AREA = 30
CONTRAST_TILE = 8


class CoverError(RuntimeError):
    """The cover tools could not be installed, or could not draw."""


def env() -> Path:
    """The Python environment the cover tools live in."""
    return settings.cover_env()


def python() -> str:
    """The interpreter of that environment, whether it was built or not."""
    return tts.speech_python(env())


def _state() -> tuple[bool, str | None]:
    """Whether that environment can draw, and which rembg it holds.

    find_spec only looks the modules up: importing any of them loads a 180 MB
    model, which is what asking would cost.
    """
    exe = python()
    if not Path(exe).exists():
        return False, None
    probe = (
        "import importlib.metadata as m, importlib.util as u\n"
        f"print(all(u.find_spec(n) is not None for n in {MODULES!r}))\n"
        f"try:\n    print(m.version({VERSION_OF!r}))\nexcept Exception:\n    pass\n"
    )
    try:
        result = subprocess.run(
            [exe, "-I", "-c", probe], capture_output=True, env=tts._external_env(), creationflags=NO_WINDOW, **UTF8
        )
    except OSError as exc:
        log.info("%s cannot run the cover probe: %s", exe, exc)
        return False, None
    answer = result.stdout.split()
    found = answer[:1] == ["True"]
    if not found and result.returncode:
        # An environment that is there but cannot answer reads as one that is not,
        # so the reason has to be left somewhere a reader can find it.
        log.info("%s failed the cover probe: %s", exe, " ".join((result.stderr or result.stdout).split())[-200:])
    return found, (answer[1] if found and len(answer) > 1 else None)


def available() -> bool:
    """Whether this machine has the cover tools installed."""
    return _state()[0]


def version() -> str | None:
    """Which version of the cover tools is installed."""
    return _state()[1]


def has_python(python: str | None = None) -> bool:
    """Whether a Python the cover tools run on could be found."""
    return bool(tts._bounded(python, MAX_PYTHON))


def status(python: str | None = None) -> tuple[bool, str | None, bool]:
    """Whether the tools are installed, which version they are, and whether they could
    be built here - one probe's worth of work, for a page that shows all three at once."""
    found, version = _state()
    return found, version, found or has_python(python)


def models() -> Path:
    """The folder the cover models live in, with both of them on disk."""
    folder = settings.cover_models()
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, digest, _) in MODELS.items():
        path = folder / name
        if not _matches(path, digest):
            _download(url, path, digest)
    return folder


def _matches(path: Path, digest: str) -> bool:
    if not path.is_file():
        return False
    hasher = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                hasher.update(block)
    except OSError:
        return False
    return hasher.hexdigest() == digest


def _download(url: str, path: Path, digest: str) -> None:
    """Fetch one model, and keep it only if it is the one the app was tested on."""
    log.info("downloading %s", path.name)
    part = path.with_name(path.name + ".part")
    hasher = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as out:
            for block in iter(lambda: response.read(1 << 20), b""):
                hasher.update(block)
                out.write(block)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise CoverError(f"could not download {path.name}: {exc}") from exc
    if hasher.hexdigest() != digest:
        part.unlink(missing_ok=True)
        raise CoverError(f"{path.name} is not the model the app was tested on")
    part.replace(path)


def install(python: str | None = None) -> str:
    """Build the cover tools' environment, install the pinned snapshot into it, and
    answer which interpreter now holds it."""
    try:
        exe = tts.make_env(env(), LABEL, python, MAX_PYTHON)
        tts._stream(exe, ["-m", "pip", "install", *PACKAGES, *tts.PIP_RETRIES], "pip")
    except (tts.TtsError, OSError) as exc:
        # A Python that cannot be started fails as an OSError, not a TtsError; the
        # GUI reads only CoverError, so an unwrapped one stops the install with no
        # word said about it.
        raise CoverError(str(exc)) from exc
    log.info("%s is installed in %s", " and ".join(PACKAGES), exe)
    models()
    return exe


def params(saved: dict | None = None) -> dict:
    """The pipeline's values: the tested defaults, with what the user set over them."""
    values = {name: param.default for name, param in PARAMS.items()}
    values[PAINT] = True
    for name, value in (saved or {}).items():
        if name == PAINT:
            values[PAINT] = bool(value)
        elif name in PARAMS:
            values[name] = value
    for name, param in PARAMS.items():
        if param.whole:
            values[name] = int(values[name])
    return values


def variants(saved: dict | None = None) -> list[dict]:
    """One set of values per cover worth trying, each standing on the saved ones.

    The first is the cover as the values stand now; the rest ask the same crop of the
    pipeline a different way, so the choice is made between covers that differ.
    """
    base = dict(saved or {})
    return [dict(base, **change) for change in VARIANTS]


def _run_script() -> Path:
    """The script the cover environment runs.

    It cannot be imported by the app: the binaries carry no onnxruntime and no
    OpenCV, so the models are loaded by a Python outside the app, which is handed
    the whole job as a JSON file.
    """
    if meipass := getattr(sys, "_MEIPASS", None):
        return Path(meipass) / "ombres_run.py"
    return Path(__file__).parent / "ombres_run.py"


def source_size() -> tuple[int, int]:
    """The size the cropped picture is written at before the models see it.

    Twice the card's own cover: the style model works on a 512x512 picture, and a
    source it has to shrink keeps detail a source it has to grow cannot.
    """
    width, height = images.screen("lunii")[1]
    return width * 2, height * 2


def drawn(source: Path, variant: int = 0) -> Path:
    """Where the cover drawn from `source` is kept, named after the one it was drawn from.

    The suffix and any variant number behind it are stripped first, so a run over a
    picture this pipeline already drew lands on the same file instead of stacking
    another one behind it. `variant` numbers the covers tried from one crop.
    """
    stem = _DRAWN_TAIL.sub("", source.stem)
    return settings.cover_out() / f"{stem}{SUFFIX}{'' if variant == 0 else variant + 1}.png"


def make_cover(source: Path, dest: Path, values: dict | None = None) -> Path:
    """Draw `source` into a Lunii cover at `dest`.

    `source` is the cropped picture, never the whole cover: the crop and the zoom
    are the user's own choice, and the models work on what they left.
    """
    make_covers([(source, dest)], values)
    return dest


def make_covers(pairs: Sequence[tuple[Path, Path]], values: dict | None = None) -> list[Path]:
    """Draw every picture of `pairs` in one run.

    Each model is loaded once for the whole list: a story's scenes are hundreds of
    pictures, and a run per picture would spend its time loading the same 180 MB.
    """
    if not available():
        raise CoverError(f"{LABEL} tools are not installed: install them from the Options page first")
    for _, dest in pairs:
        dest.parent.mkdir(parents=True, exist_ok=True)
    exe = python()
    job = {
        "covers": [[str(source), str(dest)] for source, dest in pairs],
        "models": str(models()),
        "canvas": list(images.screen("lunii")[1]),
        "params": params(values),
    }
    # mkstemp leaves its descriptor open for the life of the process, and Windows
    # refuses to delete a file its own process still holds open: the job file was
    # drawn, then the run ended in a PermissionError on its removal.
    handle, name = tempfile.mkstemp(prefix="ombres-", suffix=".json")
    os.close(handle)
    job_path = Path(name)
    try:
        job_path.write_text(json.dumps(job), encoding="utf-8")
        _run(exe, ["-I", str(_run_script()), str(job_path)], dict(tts._external_env(), U2NET_HOME=str(models())))
    finally:
        job_path.unlink(missing_ok=True)
    missing = [dest for _, dest in pairs if not dest.is_file()]
    if missing:
        raise CoverError(f"the cover models left {missing[0].name} behind")
    return [dest for _, dest in pairs]


def restyle(book: Book, folder: Path, values: dict | None = None) -> Book:
    """Redraw every part picture the pack carries, and answer with the book whose parts
    point at the redrawn ones.

    A story built from a book has no picture of its own per part: its cards are all
    drawn over the cover, which the cover step already redrew. Redrawing that a second
    time would only coarsen it, so a book carrying no part pictures is left as it is.
    """
    drawn = {
        chapter.image: folder / f"scene{index}{SUFFIX}.png"
        for index, chapter in enumerate(book.chapters)
        if chapter.image is not None
    }
    if not drawn:
        log.info("no picture of its own to redraw: every card reuses the cover")
        return book
    # The pipeline opens picture files, and a `.lif` is not one it can open: a story the
    # store sold ships every scene as one, so each is decoded to a PNG before it is asked for.
    pairs = [
        (images.lif_png(source, folder, f"lif{index}"), dest)
        for index, (source, dest) in enumerate(drawn.items())
    ]
    log.info("%s: redrawing the %d picture(s) the story carries", LABEL, len(pairs))
    make_covers(pairs, values)
    return replace(
        book,
        chapters=tuple(
            replace(chapter, image=drawn[chapter.image]) if chapter.image is not None else chapter
            for chapter in book.chapters
        ),
    )


def _run(exe: str, args: list[str], env: dict[str, str]) -> None:
    """Run the pipeline, logging its own words, and keep the last few for the error."""
    log.info("cover: %s", " ".join(args[:3]))
    process = subprocess.Popen(
        [exe, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, creationflags=NO_WINDOW, **UTF8
    )
    assert process.stdout is not None
    tail: list[str] = []
    for line in process.stdout:
        line = line.strip()
        if line:
            log.info("cover: %s", line)
            tail = (*tail, line)[-5:]
    if process.wait():
        raise CoverError(f"the cover models failed: {' / '.join(tail)}")
