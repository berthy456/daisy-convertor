"""ffmpeg wrappers that cut, join and re-encode clips to the Telmi audio spec."""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

from .extractor import AudioSegment
from .proc import NO_WINDOW, UTF8

log = logging.getLogger(__name__)

SAMPLE_RATE = 44100
CHANNELS = 1
BITRATE = "128k"
SPEC = f"{SAMPLE_RATE} Hz, {CHANNELS} channel, CBR {BITRATE}"


class AudioError(RuntimeError):
    """Raised when ffmpeg is missing or a render fails."""


def bundled_executable(name: str) -> Path | None:
    """A helper binary shipped inside a PyInstaller bundle, if the build included one."""
    if not getattr(sys, "frozen", False):
        return None
    exe = f"{name}.exe" if os.name == "nt" else name
    candidates = [Path(sys._MEIPASS) / exe] if hasattr(sys, "_MEIPASS") else []
    candidates.append(Path(sys.executable).parent / exe)
    return next((c for c in candidates if c.is_file()), None)


def bundled_ffmpeg() -> Path | None:
    """An ffmpeg shipped inside a PyInstaller bundle, if the build included one."""
    return bundled_executable("ffmpeg")


def ffmpeg_executable() -> str | None:
    bundled = bundled_ffmpeg()
    return str(bundled) if bundled else shutil.which("ffmpeg")


def require_ffmpeg() -> str:
    exe = ffmpeg_executable()
    if exe is None:
        looked = "the folder inside this app" if getattr(sys, "frozen", False) else "its own folder"
        raise AudioError(
            f"ffmpeg is required but was not found (looked in {looked} and on PATH). "
            "Install it (Windows: `winget install Gyan.FFmpeg`, macOS: `brew install ffmpeg`)."
        )
    return exe


# Windows codes for "the program never got as far as running": the loader stopped it.
# Both leave stderr empty, which is why a failure of this kind used to read as just
# "ffmpeg failed" — and it is a different problem from a picture ffmpeg refused.
_START_FAILURES = {
    0xC0000135: "a library the binary needs is missing",
    0xC000007B: "the binary does not match this Windows (32-bit / 64-bit)",
    0xC0000022: "Windows refused it access it needs",
}


def ffmpeg_failure(args: Sequence[str], returncode: int, stderr: str) -> str:
    """What an ffmpeg run reported: which binary ran, what it exited with, what it wrote.

    The name of the binary matters when the app carries its own copy: "ffmpeg failed"
    could have meant the picture, the command line, or a bundled ffmpeg that cannot
    start at all.
    """
    exe = args[0] if args else "ffmpeg"
    said = [line.strip() for line in (stderr or "").strip().splitlines() if line.strip()]
    reason = _START_FAILURES.get(returncode & 0xFFFFFFFF)
    if reason:
        return f"{exe} exited 0x{returncode & 0xFFFFFFFF:08x} ({reason}) without writing a word"
    if not said:
        return f"{exe} exited {returncode} without writing a word"
    return f"{exe} exited {returncode}: {' / '.join(said[-3:])}"


def _run(args: list[str], description: str) -> None:
    log.debug("running: %s", " ".join(args))
    result = subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, **UTF8)
    if result.returncode != 0:
        raise AudioError(f"{description}: {ffmpeg_failure(args, result.returncode, result.stderr or result.stdout)}")


_DURATION = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2})\.(\d+)")
_AUDIO_STREAM = re.compile(r"Stream #\d+:\d+[^:]*: Audio: (\w+)[^,]*, (\d+) Hz, ([a-z0-9()]+)")
# One input's opening lines. A format name can hold a comma - `matroska,webm` - so the
# search stops at the first `, from '`, which is where the file's own name begins.
_INPUT = re.compile(r"^Input #\d+, .*?, from '(.*)':", re.M)

# A DAISY mark stops where the mark maker heard the clip end, while the container
# length counts the encoder delay and the padding frame, so the two differ by frames.
WHOLE_CLIP_TOLERANCE = 0.25
# How many files one ffmpeg run is asked about. Starting ffmpeg costs more than reading
# the headers it prints, so a chapter's clips are worth one run rather than one each.
HEADER_BATCH = 24

_headers: dict[Path, tuple[float | None, tuple[str, int, str] | None]] = {}


def _parse(text: str) -> tuple[float | None, tuple[str, int, str] | None]:
    seconds = None
    found = _DURATION.search(text)
    if found is not None:
        hours, minutes, secs, fraction = found.groups()
        seconds = int(hours) * 3600 + int(minutes) * 60 + int(secs) + float(f"0.{fraction}")
    stream = _AUDIO_STREAM.search(text)
    return seconds, None if stream is None else (stream.group(1), int(stream.group(2)), stream.group(3))


def _read_headers(paths: Sequence[Path]) -> None:
    """One ffmpeg run answering for a batch of files.

    ffmpeg prints the header of every input it is given before it stops for want of an
    output file. When its answer cannot be matched back onto the files it was given - a
    file it could not open, a header printed in words this version invented - nothing is
    kept and each file is asked for on its own instead.
    """
    args = [require_ffmpeg(), "-hide_banner"]
    for path in paths:
        args += ["-i", str(path)]
    result = subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, **UTF8)
    found = list(_INPUT.finditer(result.stderr))
    if len(found) != len(paths) or [Path(match.group(1)) for match in found] != list(paths):
        return
    edges = [match.end() for match in found] + [len(result.stderr)]
    for path, start, stop in zip(paths, edges, edges[1:]):
        _headers[path] = _parse(result.stderr[start:stop])


def prefetch(sources: Sequence[str | Path] | Iterable[str | Path]) -> None:
    """Ask for the header of every file about to be read, in as few ffmpeg runs as it takes.

    A file that already answered is not asked again, so a pack read at three cut levels
    is probed once rather than three times.
    """
    missing: list[Path] = []
    asked: set[Path] = set()
    for src in sources:
        path = Path(src)
        if path not in _headers and path not in asked:
            asked.add(path)
            missing.append(path)
    for start in range(0, len(missing), HEADER_BATCH):
        _read_headers(missing[start : start + HEADER_BATCH])


def _header(src: str | Path) -> tuple[float | None, tuple[str, int, str] | None]:
    """`(seconds, (codec, sample rate, channels))` from ffmpeg's container header.

    ffmpeg is asked for no output file, so it exits non-zero once it has printed
    the header: the header is the whole point, and decoding the file is not.
    """
    path = Path(src)
    if path not in _headers:
        result = subprocess.run(
            [require_ffmpeg(), "-hide_banner", "-i", str(path)],
            capture_output=True,
            creationflags=NO_WINDOW,
            **UTF8,
        )
        _headers[path] = _parse(result.stderr)
    return _headers[path]


def duration(src: str | Path) -> float | None:
    """Seconds of audio in `src`."""
    return _header(src)[0]


def probe(src: str | Path) -> tuple[str, int, str] | None:
    """`(codec, sample rate, channels)` of `src`."""
    return _header(src)[1]


def _needs_trim(segment: AudioSegment) -> bool:
    if segment.begin not in (None, 0.0):
        return True
    if segment.end is None:
        return False
    whole = duration(segment.src)
    return whole is None or segment.end < whole - WHOLE_CLIP_TOLERANCE


def _copyable(segments: tuple[AudioSegment, ...] | list[AudioSegment]) -> bool:
    """Whole MP3 clips at one rate can be joined frame by frame, which is lossless.

    The player resamples, so the frames do not even have to match each other, but a
    mix of codecs would not be a valid MP3 any more, so anything else is re-encoded.
    """
    prefetch(segment.src for segment in segments)
    if any(_needs_trim(segment) for segment in segments):
        return False
    specs = {probe(segment.src) for segment in segments}
    return None not in specs and len(specs) == 1 and next(iter(specs))[0] == "mp3"


def _quote(path: Path) -> str:
    """A concat-list path: single quoted, a quote inside it escaped as '\\'''."""
    return "'" + str(path).replace("'", r"'\''") + "'"


def _copy_concat(paths: list[Path], dest: str | Path) -> None:
    exe = require_ffmpeg()
    listing = Path(f"{dest}.concat")
    listing.write_text("".join(f"file {_quote(path)}\n" for path in paths), encoding="utf-8")
    try:
        _run(
            [
                exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-c",
                "copy",
                str(dest),
            ],
            f"could not join {len(paths)} MP3 clip(s)",
        )
    finally:
        listing.unlink(missing_ok=True)


def _trim_filter(segment: AudioSegment) -> str:
    steps: list[str] = []
    if segment.begin is not None or segment.end is not None:
        bounds = []
        if segment.begin is not None:
            bounds.append(f"start={segment.begin:.3f}")
        if segment.end is not None:
            bounds.append(f"end={segment.end:.3f}")
        steps.append("atrim=" + ":".join(bounds))
    steps.append("asetpts=PTS-STARTPTS")
    return ",".join(steps)


def render(
    segments: list[AudioSegment] | tuple[AudioSegment, ...], dest: str | Path, limit: float | None = None
) -> str:
    """Render `segments`, in order, into one MP3 at `dest`.

    `limit` keeps only the first so many seconds, which is what turns a part into
    the sound a card plays; a limited render always goes through the encoder.

    Returns "joined" when the clips went in as they were, "encoded" when they were
    decoded and rewritten to the Telmi spec.
    """
    if not segments:
        raise AudioError(f"refusing to render an empty scene audio for {dest}")
    if limit is None and _copyable(segments):
        log.info("joining %d whole MP3 clip(s) without re-encoding", len(segments))
        _copy_concat([Path(segment.src) for segment in segments], dest)
        return "joined"
    exe = require_ffmpeg()

    args = [exe, "-hide_banner", "-loglevel", "error", "-y"]
    for segment in segments:
        args += ["-i", str(segment.src)]

    labels: list[str] = []
    chains: list[str] = []
    for index, segment in enumerate(segments):
        label = f"seg{index}"
        chains.append(f"[{index}:a]{_trim_filter(segment)}[{label}]")
        labels.append(f"[{label}]")
    graph = ";".join(chains) + f";{''.join(labels)}concat=n={len(labels)}:v=0:a=1[out]"

    args += [
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-vn",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        str(CHANNELS),
        "-c:a",
        "libmp3lame",
        "-b:a",
        BITRATE,
    ]
    if limit is not None:
        args += ["-t", f"{limit:.3f}"]
    args.append(str(dest))
    _run(args, f"could not render {Path(dest).name}")
    return "encoded"


def convert_to_spec(src: str | Path, dest: str | Path, filters: str | None = None) -> None:
    """Re-encode one existing audio file to the Telmi spec.

    `filters` is an ffmpeg audio chain, used for the spoken cards so every engine
    lands at one level instead of its own.
    """
    exe = require_ffmpeg()
    args = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
    ]
    if filters:
        args += ["-af", filters]
    args += [
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        str(CHANNELS),
        "-c:a",
        "libmp3lame",
        "-b:a",
        BITRATE,
        str(dest),
    ]
    _run(args, f"could not convert {Path(src).name} to {Path(dest).name}")


def loudness(path: str | Path) -> float | None:
    """The file's integrated loudness in LUFS, or None when ffmpeg cannot measure it.

    ffmpeg's own loudness meter is used rather than a peak level: two audiobooks at
    the same peak can sit 7 LUFS apart, and it is loudness the ear hears.
    """
    exe = require_ffmpeg()
    result = subprocess.run(
        [exe, "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
        capture_output=True,
        creationflags=NO_WINDOW,
        **UTF8,
    )
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", result.stderr)
    if not found or found[-1] == "-inf":
        return None
    return float(found[-1])


def render_silence(dest: str | Path, seconds: float = 1.0) -> None:
    """Write a short silent MP3, used when a pack has no front-matter audio."""
    exe = require_ffmpeg()
    args = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r={SAMPLE_RATE}:cl=mono",
        "-t",
        f"{seconds:.3f}",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        str(CHANNELS),
        "-c:a",
        "libmp3lame",
        "-b:a",
        BITRATE,
        str(dest),
    ]
    _run(args, f"could not render {Path(dest).name}")
