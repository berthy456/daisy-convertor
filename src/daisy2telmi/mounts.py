"""Finding the folder this machine mounted a story-teller's card under.

The machine's own mount table is what holds a card mounted outside the folders a
desktop mounts to: Debian puts a removable disk at `/media/<user>/<label>`, two
deep, where walking one folder down finds only the user's own name.

A Linux machine that mounts nothing on its own - a bare session, a card plugged
in after the window opened - is asked to mount it through its own `udisksctl`.
Only FAT-family partitions are asked for: they are the ones a card carries, and
a machine's own drives are left as their owner left them.
"""

from __future__ import annotations

import logging
import re
import string
import subprocess
import sys
from pathlib import Path

from .proc import NO_WINDOW, UTF8, system_env

log = logging.getLogger(__name__)

MOUNT_TABLE = Path("/proc/mounts")
LSBLK = "lsblk"
UDISKS = "udisksctl"
# MOUNTPOINT stands last: lsblk leaves it blank for an unmounted partition, and a
# blank in the middle of a line collapses into the spaces around it.
LSBLK_COLUMNS = "NAME,TYPE,RM,FSTYPE,MOUNTPOINT"
CARD_FILESYSTEMS = {"vfat", "fat", "msdos", "exfat"}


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


def _run(*argv: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            list(argv),
            capture_output=True,
            creationflags=NO_WINDOW,
            env=system_env(),
            text=True,
            **UTF8,
        )
    except OSError:
        return None


def unmounted_removables() -> list[str]:
    """The removable FAT partitions this machine has not mounted, as `/dev/` paths."""
    done = _run(LSBLK, "-nro", LSBLK_COLUMNS)
    if done is None or done.returncode:
        return []
    devices: list[str] = []
    for line in done.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) < 4:
            continue
        name, kind, removable, fstype = (field.lower() for field in fields[:4])
        point = fields[4].strip() if len(fields) > 4 else ""
        if kind == "part" and removable == "1" and not point and fstype in CARD_FILESYSTEMS:
            devices.append(f"/dev/{name}")
    return devices


def _mounted_at(stdout: str) -> str | None:
    """The folder `udisksctl mount` answers with: `Mounted /dev/sdb1 at /media/fred/FLAM.`"""
    for line in stdout.splitlines():
        hit = re.match(r"Mounted \S+ at (.+?)\.?$", line.strip())
        if hit:
            return hit.group(1)
    return None


def auto_mount() -> list[tuple[str, Path]]:
    """Mount the removable cards this machine left unmounted: `(device, folder)` for each.

    Only Linux is asked: Windows and macOS mount a plugged-in disk themselves, and a
    machine with no `udisksctl` is left alone rather than guessed at.
    """
    if not sys.platform.startswith("linux"):
        return []
    mounted: list[tuple[str, Path]] = []
    for device in unmounted_removables():
        done = _run(UDISKS, "mount", "-b", device)
        if done is None:
            log.info("no %s on this machine: the card has to be mounted by hand", UDISKS)
            return mounted
        point = _mounted_at(done.stdout) if done.returncode == 0 else None
        if point is None:
            log.info(
                "%s could not be mounted: %s",
                device,
                (done.stderr or done.stdout).strip() or "no answer from the machine",
            )
            continue
        log.info("mounted %s at %s", device, point)
        mounted.append((device, Path(point)))
    return mounted


def auto_unmount(device: str) -> None:
    """Put back a drive `auto_mount` mounted but the card check turned down."""
    _run(UDISKS, "unmount", "-b", device)
