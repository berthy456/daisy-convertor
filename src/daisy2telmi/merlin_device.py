"""Installing a converted story on a mounted Merlin card.

The card's root is flat: `playlist.bin` beside `.mp3` and `.jpg` files, no folders.
A story is a record tree inside that one file, so installing one is adding our
records to the card's own and copying our media next to the card's.

Nothing the card already holds is rewritten: its records are kept as they were read,
its `sleep.cfg`, `wifi.cfg` and `default` folder are never touched, and a media file
the card already carries is refused rather than replaced. `playlist.bin` is the one
file replaced, under the `.new`/`.bak` pair the Lunii's `.pi` and the Flam's
`etc/library/list` are replaced under.
"""

from __future__ import annotations

import logging
import os
import shutil
import zipfile
from dataclasses import replace
from pathlib import Path

from . import merlin, mounts
from .merlin import Item, MerlinError
from .mounts import mount_roots

log = logging.getLogger(__name__)

KEEP = ("sleep.cfg", "wifi.cfg", "default")
IGNORED = (merlin.PLAYLIST, merlin.IMPORT_FILE)


class MerlinDeviceError(RuntimeError):
    """The card, or the pack being written to it, is not something this device reads."""


class Device:
    """The card's own menu: the records of its `playlist.bin`, and the root they hang under."""

    def __init__(self, items: list[Item]) -> None:
        self.items = items
        self.root = next(item for item in items if item.kind == merlin.KIND_ROOT)

    @property
    def records(self) -> int:
        return len(self.items)

    def __repr__(self) -> str:
        return f"Device(root {self.root.title!r}, {self.records} record(s))"


def _playlist(root: Path) -> list[Item]:
    """The records of the card's own `playlist.bin`, or `[]` when the file is not there."""
    path = root / merlin.PLAYLIST
    if not path.is_file():
        return []
    return merlin.read_playlist(path)


def _root_of(items: list[Item]) -> Item | None:
    return next((item for item in items if item.kind == merlin.KIND_ROOT), None)


def is_merlin(root: Path) -> bool:
    """A folder is a mounted Merlin when the `playlist.bin` the device reads sits at its root.

    That file is the whole menu: every story on the card is a record of it, so a card
    that has one has a root record in it. A folder the machine will not let this user
    look into is not a card, and says so by refusing rather than by being empty.
    """
    try:
        return _root_of(_playlist(Path(root))) is not None
    except (OSError, MerlinError):
        return False


def find_mounts() -> list[Path]:
    """The cards mounted right now: the mount roots that carry a readable `playlist.bin`."""
    return [root for root in mount_roots() if is_merlin(root)]


def auto_mount() -> list[Path]:
    """Mount a card the machine left unmounted, and return the Merlin cards it found.

    A drive mounted here that turns out not to be a card is put back unmounted:
    the machine asked for it only to read its root.
    """
    found: list[Path] = []
    for device, point in mounts.auto_mount():
        if is_merlin(point):
            found.append(point)
        else:
            mounts.auto_unmount(device)
    return found


def named_mount(raw: str | Path | None) -> Path | None:
    """A folder someone named as the Merlin's, when a readable `playlist.bin` really sits at its root."""
    if not raw:
        return None
    root = Path(raw).expanduser()
    return root if is_merlin(root) else None


def mount_report() -> list[tuple[Path, bool]]:
    """Each folder a disk is mounted under, and whether a Merlin's `playlist.bin` sits at it."""
    return [(root, is_merlin(root)) for root in mount_roots() if root.is_dir()]


def read_card(root: Path) -> Device:
    """The card's own menu, read off its `playlist.bin`."""
    items = _playlist(Path(root))
    if _root_of(items) is None:
        raise MerlinDeviceError(
            f"{root} has no {merlin.PLAYLIST} the device can read at its root: it is not a mounted Merlin"
        )
    return Device(items)


def _same(item: Item) -> tuple:
    return (item.id, item.parent, item.kind, item.name, item.title)


def _already_on_the_card(card: list[Item], ours: list[Item]) -> bool:
    """Whether our playlist was written over this card's own, with `--merlin-merge`.

    A merged file holds every record of the card as it stood, so installing it means
    writing that file, not hanging the card's own stories under it a second time.
    """
    mine = {_same(item) for item in ours}
    return all(_same(item) in mine for item in card)


def _joined(card: list[Item], ours: list[Item]) -> list[Item]:
    """Our records, renumbered above the card's and hung under the card's own root.

    The card walks a folder by reading `children` records after it, so the root's count
    is the one record of the card's own this changes.
    """
    card_root = _root_of(card)
    ours_root = _root_of(ours)
    added = [item for item in ours if item is not ours_root]
    top = max((item.id for item in card), default=0)
    ids = {item.id: top + 1 + at for at, item in enumerate(added)}
    if ours_root is not None:
        ids[ours_root.id] = card_root.id
    under = sum(1 for item in card if item.parent == card_root.id)
    merged = [replace(item) for item in card]
    joined = 0
    for item in added:
        parent = ids.get(item.parent, card_root.id)
        if parent == card_root.id:
            order = under + joined
            joined += 1
        else:
            order = item.order
        merged.append(replace(item, id=ids[item.id], parent=parent, order=order))
    next(item for item in merged if item.id == card_root.id).children += joined
    return merged


def _media(archive: zipfile.ZipFile) -> list[str]:
    """The card files the pack carries: flat, because a Merlin card has no folders."""
    names: list[str] = []
    for info in archive.infolist():
        if info.is_dir() or info.filename in IGNORED:
            continue
        name = info.filename
        if "/" in name or name in ("", ".", ".."):
            raise MerlinDeviceError(f"{name} is not a file of the card's root: a Merlin card has none")
        if name.lower() in {entry.lower() for entry in KEEP}:
            raise MerlinDeviceError(f"{name} is a file the device made: an install never writes it")
        stem = name.rpartition(".")[0]
        if len(stem) > merlin.MAX_NAME:
            raise MerlinDeviceError(f"the file name {stem!r} is over {merlin.MAX_NAME} characters")
        names.append(name)
    return names


def _write_verified(path: Path, body: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    if path.read_bytes() != body:
        raise MerlinDeviceError(f"{path.name} was not written back as it was written")


def _write_playlist(root: Path, items: list[Item]) -> None:
    """Replace the card's `playlist.bin`, keeping a readable one on the card at every step."""
    root = Path(root)
    path = root / merlin.PLAYLIST
    new = root / f"{merlin.PLAYLIST}.new"
    backup = root / f"{merlin.PLAYLIST}.bak"
    for leftover in (new, backup):
        if leftover.exists():
            raise MerlinDeviceError(
                f"{leftover.name} is left from an interrupted write: remove it first"
            )
    old = path.read_bytes() if path.is_file() else b""
    body = b"".join(merlin.pack(item) for item in items)
    _write_verified(new, body)
    _write_verified(backup, old)
    os.replace(new, path)
    if path.read_bytes() != body:
        shutil.copyfile(backup, path)
        backup.unlink(missing_ok=True)
        raise MerlinDeviceError(
            f"{merlin.PLAYLIST} was not replaced as expected: the card's own menu is back"
        )
    backup.unlink(missing_ok=True)


def install(pack_path: Path, device: Device, root: Path) -> Path:
    """Write `pack_path` onto the Merlin card mounted at `root`.

    The media goes first: every file of the export is named after a uuid the export
    made, so it can only add to the card, never replace what it holds. `playlist.bin`
    is replaced last, and a replace that fails takes the media back off the card.
    """
    pack_path = Path(pack_path)
    root = Path(root)
    if not is_merlin(root):
        raise MerlinDeviceError(
            f"{root} has no {merlin.PLAYLIST} the device can read at its root: it is not a mounted Merlin"
        )
    try:
        archive = zipfile.ZipFile(pack_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise MerlinDeviceError(f"{pack_path.name} cannot be read: {exc}") from exc
    with archive:
        try:
            ours = merlin.records(archive.read(merlin.PLAYLIST), pack_path.name)
        except KeyError as exc:
            raise MerlinDeviceError(f"{merlin.PLAYLIST} is missing from the pack") from exc
        except MerlinError as exc:
            raise MerlinDeviceError(f"{pack_path.name}: {exc}") from exc
        names = _media(archive)
        for name in names:
            if (root / name).exists():
                raise MerlinDeviceError(
                    f"{name} is already on the card: an install never overwrites what it holds"
                )
        needed = sum(info.file_size for info in archive.infolist() if not info.is_dir())
        free = shutil.disk_usage(root).free
        if needed > free:
            raise MerlinDeviceError(f"the pack needs {needed} bytes and the card has {free} free")
        written: list[Path] = []
        try:
            for name in names:
                target = root / name
                target.write_bytes(archive.read(name))
                written.append(target)
            items = ours if _already_on_the_card(device.items, ours) else _joined(device.items, ours)
            _write_playlist(root, items)
        except Exception:
            for target in written:
                target.unlink(missing_ok=True)
            raise
    log.info("installed %s on the card: %d record(s)", pack_path.name, len(items))
    return root / merlin.PLAYLIST
