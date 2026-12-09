"""The jobs list: one run's whole settings, kept so a batch can run them later.

A job is what the window held when it was added: the pack, the folder to write to, and
every setting that decides the story. A job list is JSON, so it can be kept, handed to
another machine, and read back into the window.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .cli import command_line
from .telmi_builder import Announce

# The name a job list is saved under when the window is not told another one.
FILE = "jobs.json"

ANNOUNCE_FIELDS = frozenset(field.name for field in fields(Announce))

# The cards a job can be sent to. A job file naming one this converter does not know is
# read as a job that only writes to its folder.
CARDS = frozenset({"flam", "lunii", "merlin"})


class JobError(Exception):
    """A file that is not a job list, or a line of one that is not a job."""


@dataclass(frozen=True)
class Job:
    pack: Path
    out: Path
    cut: str = "chapter"
    fmt: str = "telmi"
    crop: str = "center"
    zoom: float = 1.0
    focus: tuple[float, float] | None = None
    aspect: float = 1.0
    cover: Path | None = None
    find_cover: bool = False
    negative: bool = False
    captions: bool = False
    captions_upper: bool = False
    cover_scenes: bool = False
    cover_original: bool = False
    cover_audio_original: bool = False
    install_on: str | None = None
    force: bool = False
    drop: tuple[int, ...] = ()
    announce: Announce = Announce()

    def words(self, announce: Announce | None = None, card: Path | None = None) -> list[str]:
        """The command line that runs this job, with the engine it ended up with when
        `announce` is given, and the card it was found on when `card` is given."""
        return command_line(
            self.pack,
            self.out,
            force=self.force,
            announce=announce or self.announce,
            cover=self.cover,
            find_cover=self.find_cover,
            drop=",".join(str(number) for number in self.drop) or None,
            cut=self.cut,
            fmt=self.fmt,
            crop=self.crop,
            zoom=self.zoom,
            focus=self.focus,
            aspect=self.aspect,
            negative=self.negative,
            captions=self.captions,
            captions_upper=self.captions_upper,
            cover_scenes=self.cover_scenes,
            cover_original=self.cover_original,
            cover_audio_original=self.cover_audio_original,
            install=card,
            install_on=self.install_on or "flam",
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "pack": str(self.pack),
            "out": str(self.out),
            "cut": self.cut,
            "fmt": self.fmt,
            "crop": self.crop,
            "zoom": self.zoom,
            "focus": list(self.focus) if self.focus else None,
            "aspect": self.aspect,
            "cover": str(self.cover) if self.cover else None,
            "find_cover": self.find_cover,
            "negative": self.negative,
            "captions": self.captions,
            "captions_upper": self.captions_upper,
            "cover_scenes": self.cover_scenes,
            "cover_original": self.cover_original,
            "cover_audio_original": self.cover_audio_original,
            "install_on": self.install_on,
            "force": self.force,
            "drop": list(self.drop),
            "announce": asdict(self.announce),
        }


def from_dict(record: dict) -> Job:
    """One line of a job list. Words naming nothing the converter knows are left out, so
    a file written by a newer converter still opens."""
    missing = [key for key in ("pack", "out") if not record.get(key)]
    if missing:
        raise JobError(f"a job without {' or '.join(missing)}")
    focus = record.get("focus")
    return Job(
        pack=Path(str(record["pack"])),
        out=Path(str(record["out"])),
        cut=str(record.get("cut", "chapter")),
        fmt=str(record.get("fmt", "telmi")),
        crop=str(record.get("crop", "center")),
        zoom=float(record.get("zoom", 1.0)),
        focus=tuple(float(value) for value in focus) if focus else None,
        aspect=float(record.get("aspect", 1.0)),
        cover=Path(str(record["cover"])) if record.get("cover") else None,
        find_cover=bool(record.get("find_cover", False)),
        negative=bool(record.get("negative", False)),
        captions=bool(record.get("captions", False)),
        captions_upper=bool(record.get("captions_upper", False)),
        cover_scenes=bool(record.get("cover_scenes", False)),
        cover_original=bool(record.get("cover_original", False)),
        cover_audio_original=bool(record.get("cover_audio_original", False)),
        install_on=str(record["install_on"]) if record.get("install_on") in CARDS else None,
        force=bool(record.get("force", False)),
        drop=tuple(int(number) for number in record.get("drop") or ()),
        announce=Announce(
            **{key: value for key, value in (record.get("announce") or {}).items() if key in ANNOUNCE_FIELDS}
        ),
    )


def load(path: Path) -> list[Job]:
    """The jobs a file holds."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise JobError(f"{path.name}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise JobError(f"{path.name} is not a job list: {exc}") from exc
    rows = record.get("jobs") if isinstance(record, dict) else record
    if not isinstance(rows, list) or not rows:
        raise JobError(f"{path.name} holds no jobs")
    return [from_dict(row) for row in rows if isinstance(row, dict)]


def save(jobs: list[Job], path: Path) -> None:
    """The jobs, as a file another machine can open."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"jobs": [job.as_dict() for job in jobs]}, ensure_ascii=False, indent=2)
    path.write_text(f"{text}\n", encoding="utf-8")
