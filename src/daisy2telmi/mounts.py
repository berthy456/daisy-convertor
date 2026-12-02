"""Finding the folder this machine mounted a story-teller's card under.

The machine's own mount table is what holds a card mounted outside the folders a
desktop mounts to: Debian puts a removable disk at `/media/<user>/<label>`, two
deep, where walking one folder down finds only the user's own name.
"""

from __future__ import annotations

import re
import string
import sys
from pathlib import Path

MOUNT_TABLE = Path("/proc/mounts")


def _unescaped(field: str) -> str:
    """The table writes a space in a folder name as `\\040` and a slash as `\\057`."""
    return re.sub(r"\\([0-7]{3})", lambda hit: chr(int(hit.group(1), 8)), field)


def table_roots() -> list[Path]:
    """The folders this machine says a disk is mounted under, as it keeps them itself."""
    try:
        lines = MOUNT_TABLE.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    roots: list[Path] = []
    for line in lines:
        fields = line.split()
        if len(fields) < 3 or not fields[0].startswith("/dev/"):
            continue
        point = _unescaped(fields[1])
        if point == "/":
            continue
        roots.append(Path(point))
    return roots


def mount_roots() -> list[Path]:
    """Every folder a card could be mounted under on this machine."""
    if sys.platform == "win32":
        return [Path(f"{letter}:\\") for letter in string.ascii_uppercase]
    roots = table_roots() if sys.platform.startswith("linux") else []
    parents = [Path("/Volumes")] if sys.platform == "darwin" else [Path("/run/media"), Path("/media"), Path("/mnt")]
    for parent in parents:
        try:
            roots.extend(entry for entry in sorted(parent.iterdir()) if entry.is_dir())
        except OSError:
            continue
    return list(dict.fromkeys(roots))
