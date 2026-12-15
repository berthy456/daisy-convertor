"""Installing a converted story on the Lunii's own card.

The device never opens a `.plain.pk`. A story lives in `.content/<8 hex>`, the folder
named after the last eight characters of its `uuid.bin`, and it shows in the story
menu only when those sixteen uuid bytes are a record of `.pi`.

A `.plain.pk` is the story as it stands before a device cipheres it, so writing one
onto the card is doing that ciphering here: the first 512 bytes of every file are
ciphered with the key every Lunii shares, `ni` and `nm` stay plain, and `bt` — the
file that lets the device read the story at all — is cut from the ciphered `ri` with
the key this device alone has, which the card's own `.md` carries.
"""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from . import mounts, story_names, story_origin, tea
from .mounts import mount_roots

log = logging.getLogger(__name__)

MD_FILE = ".md"
MD_VERSION_OFFSET = 0x00
MD_V1_VERSIONS = range(1, 6)
MD_V1_SIZE = 512
MD_V3_VERSIONS = range(6, 8)
MD_V3_SIZES = (112, 128)
MD_FW_OFFSET = 0x06
MD_SNU_OFFSET = 0x0A
MD_SNU_LEN = 8
MD_VID_OFFSET = 0x12
MD_PID_OFFSET = 0x14
MD_KEY_OFFSET = 0x100
MD_KEY_LEN = 0x100
LUNII_V1 = 1
LUNII_V2 = 2
USB_IDS = {
    (0x0C45, 0x6820): LUNII_V1,
    (0x0C45, 0x6840): LUNII_V1,
    (0x0483, 0xA341): LUNII_V2,
}
GENERIC_KEY = bytes.fromhex("0a7abd91a94054a76c9dd4bbe3c0dce0")
BT_SOURCE = 0x40

CONTENT_DIR = ".content"
INDEX_FILE = ".pi"
HIDDEN_INDEX_FILE = ".pi.hidden"
UUID_BYTES = 16
NAME_LEN = 8
FILE_UUID = "uuid.bin"
BT_FILE = "bt"
MEDIA_DIRS = {"rf/000": ".bmp", "sf/000": ".mp3"}
PLAIN_TABLES = ("li", "ri", "si")
IGNORED = (FILE_UUID, "_metadata.json", "_thumbnail.png", BT_FILE)
REQUIRED = (FILE_UUID, "li.plain", "ni", "ri.plain", "si.plain")


class LuniiDeviceError(RuntimeError):
    """The card, or the pack being written to it, is not something this device reads."""


@dataclass(frozen=True)
class Story:
    """A story on the card: its uuid, the folder it sits in, its size on disk, and the
    name a story list gave its uuid when the card itself had none.

    A Lunii card holds no title. `li` is a list of stage indices, and the words a story
    is named by stay in the app that wrote the card, so the folder is the only name the
    card can give back.
    """

    uuid: str
    folder: str
    bytes: int
    title: str = ""
    origin: str = story_origin.UNKNOWN

    @property
    def name(self) -> str:
        return self.title or self.folder


class Device:
    """What the card says the device is, and the key its stories are ciphered with."""

    def __init__(self, version: int, firmware: str, snu: str, device_key: bytes) -> None:
        self.version = version
        self.firmware = firmware
        self.snu = snu
        self.device_key = device_key

    def __repr__(self) -> str:
        return f"Device(v{self.version}, firmware {self.firmware}, serial {self.snu})"


def _le(raw: bytes, offset: int, size: int) -> int:
    return int.from_bytes(raw[offset : offset + size], "little")


def read_md(path: Path) -> Device:
    """The device the card was written for: its version, its firmware, its serial and its key.

    The key is the 256 bytes the `.md` carries at 0x100, deciphered with the key every
    Lunii shares and reordered the way the firmware reorders it.
    """
    path = Path(path)
    try:
        md = path.read_bytes()
    except OSError as exc:
        raise LuniiDeviceError(f"{path} cannot be read: {exc}") from exc
    version = _le(md, MD_VERSION_OFFSET, 2)
    if version in MD_V3_VERSIONS and len(md) in MD_V3_SIZES:
        raise LuniiDeviceError(
            f"{path} is a v3 Lunii's .md (version {version}): a v3 card cipheres its stories "
            "with AES keys only the key file the Lunii app kept for this device holds"
        )
    if version not in MD_V1_VERSIONS or len(md) != MD_V1_SIZE:
        raise LuniiDeviceError(
            f"{path} is .md version {version} at {len(md)} bytes: not the 512-byte .md "
            "of a v1 or v2 card"
        )
    ids = (_le(md, MD_VID_OFFSET, 2), _le(md, MD_PID_OFFSET, 2))
    if ids not in USB_IDS:
        raise LuniiDeviceError(
            f"{path} names USB {ids[0]:#06x}/{ids[1]:#06x}: not a Lunii this package writes for"
        )
    snu = md[MD_SNU_OFFSET : MD_SNU_OFFSET + MD_SNU_LEN].hex().upper()
    firmware = f"{_le(md, MD_FW_OFFSET, 2)}.{_le(md, MD_FW_OFFSET + 2, 2)}"
    plain = tea.decrypt(md[MD_KEY_OFFSET : MD_KEY_OFFSET + MD_KEY_LEN], GENERIC_KEY)
    return Device(USB_IDS[ids], firmware, snu, plain[8:16] + plain[0:8])


def is_lunii(root: Path) -> bool:
    """A folder is a mounted Lunii when its `.md` sits at its root beside a story list.

    A folder the machine will not let this user look into is not a card, and says so by
    refusing rather than by being empty: the mount table holds `/boot/efi`, readable by
    the machine's owner alone.
    """
    try:
        return (root / MD_FILE).is_file() and ((root / INDEX_FILE).is_file() or (root / CONTENT_DIR).is_dir())
    except OSError:
        return False


def find_mounts() -> list[Path]:
    """The cards mounted right now: the mount roots that carry a `.md` and a story list."""
    return [root for root in mount_roots() if is_lunii(root)]


def auto_mount() -> list[Path]:
    """Mount a card the machine left unmounted, and return the Lunii cards it found.

    A drive mounted here that turns out not to be a card is put back unmounted:
    the machine asked for it only to read its root.
    """
    found: list[Path] = []
    for device, point in mounts.auto_mount():
        if is_lunii(point):
            found.append(point)
        else:
            mounts.auto_unmount(device)
    return found


def named_mount(raw: str | Path | None) -> Path | None:
    """A folder someone named as the Lunii's, when a mounted card really sits there."""
    if not raw:
        return None
    root = Path(raw).expanduser()
    return root if is_lunii(root) else None


def mount_report() -> list[tuple[Path, bool]]:
    """Each folder a disk is mounted under, and whether a Lunii card sits at it."""
    return [(root, is_lunii(root)) for root in mount_roots() if root.is_dir()]


def story_folder(raw: bytes) -> str:
    """`<8 hex>`: the last eight characters of the uuid, as the card names its story folders."""
    if len(raw) != UUID_BYTES:
        raise LuniiDeviceError(f"{FILE_UUID} is {len(raw)} bytes, not {UUID_BYTES}")
    return UUID(bytes=raw).hex[24:].upper()


def card_name(entry: str) -> str:
    """The name the card holds `entry` under.

    A `.plain.pk` carries the card's names before they were ciphered: `li.plain` is
    the card's `li`, and `rf/000/<8 hex>.bmp` is its `rf/000/<8 hex>`. The card's own
    names are lowercase but for the eight characters of a media uuid, which are upper.
    """
    name = entry[: -len(".plain")] if entry.lower().endswith(".plain") else entry
    name = name.replace("\\", "/").lower()
    for suffix in (".mp3", ".bmp"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    folder, _, base = name.rpartition("/")
    if len(base) >= NAME_LEN:
        base = base.upper()
    if len(folder) >= NAME_LEN and "/" not in folder:
        folder = folder.upper()
    return f"{folder}/{base}" if folder else base


def story_key(entry: str, device: Device) -> bytes | None:
    """The key the card holds `entry` ciphered with: none for `ni` and `nm`, the device's own for `bt`."""
    if entry.endswith("ni") or entry.endswith("nm"):
        return None
    if entry.endswith("bt"):
        return device.device_key
    return GENERIC_KEY


def _safe(name: str) -> bool:
    if not name or name.startswith("/") or ":" in name or name.split("/")[0].startswith("."):
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def _plan_all(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    names = [info.filename for info in archive.infolist() if not info.is_dir()]
    for required in REQUIRED:
        if required not in names:
            raise LuniiDeviceError(f"{required} is missing from the pack")
    planned: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    for name in names:
        if name in IGNORED:
            continue
        target = card_name(name)
        if not _safe(target):
            raise LuniiDeviceError(f"entry name refused: {name!r}")
        folded = target.upper()
        if folded in seen:
            raise LuniiDeviceError(f"{name} and {seen[folded]} both land on {target}")
        seen[folded] = name
        planned.append((name, target))
    return planned


def is_pack(path: Path) -> bool:
    """Whether an archive holds the files a story for this device must have.

    The names are what `install` refuses a pack without, so a pack that fails here is
    one the device would refuse too — usually a story written for the other machine.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = {info.filename for info in archive.infolist() if not info.is_dir()}
    except (OSError, zipfile.BadZipFile):
        return False
    return all(name in names for name in REQUIRED)


def install(pack_path: Path, device: Device, root: Path) -> Path:
    """Write `pack_path` onto the Lunii mounted at `root`, ciphered as the device ciphers it.

    The folder is built whole under a `.partiel-` name and moved in at the end, so the
    card never holds half a story. Its uuid then joins `.pi`, without which the story
    stays out of the story menu.
    """
    pack_path = Path(pack_path)
    root = Path(root)
    if not is_lunii(root):
        raise LuniiDeviceError(
            f"{root} has no {MD_FILE} beside a story list: it is not a mounted Lunii"
        )
    try:
        archive = zipfile.ZipFile(pack_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise LuniiDeviceError(f"{pack_path.name} cannot be read: {exc}") from exc
    with archive:
        planned = _plan_all(archive)
        needed = sum(info.file_size for info in archive.infolist() if not info.is_dir())
        free = shutil.disk_usage(root).free
        if needed > free:
            raise LuniiDeviceError(
                f"the pack needs {needed} bytes and the card has {free} free"
            )
        uuid = UUID(bytes=archive.read(FILE_UUID))
        folder = story_folder(uuid.bytes)
        stories = root / CONTENT_DIR
        staging = stories / f".partiel-{folder}-{secrets.token_hex(4)}"
        staging.mkdir(parents=True, exist_ok=True)
        try:
            for name, target in planned:
                data = archive.read(name)
                key = story_key(name, device)
                if key is not None:
                    try:
                        data = tea.cipher_head(data, key)
                    except tea.TeaError as exc:
                        raise LuniiDeviceError(f"{name} cannot be ciphered: {exc}") from exc
                out = staging / target
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                if name == "ri.plain":
                    (staging / "bt").write_bytes(tea.encrypt(data[:BT_SOURCE], device.device_key))
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        final = stories / folder
        if final.is_dir():
            retired = stories / f".remplace-{folder}-{secrets.token_hex(4)}"
            final.rename(retired)
            staging.rename(final)
            shutil.rmtree(retired, ignore_errors=True)
        else:
            staging.rename(final)
    add_story(root, uuid)
    log.info("installed %s in %s", pack_path.name, folder)
    return final


def _story_dir(root: Path, wanted: str) -> Path:
    """The story folder under `.content` named `wanted`, whatever case the card writes it in."""
    stories = Path(root) / CONTENT_DIR
    try:
        entries = list(stories.iterdir())
    except OSError as exc:
        raise LuniiDeviceError(f"{stories} cannot be read: {exc}") from exc
    for entry in entries:
        if entry.is_dir() and entry.name.upper() == wanted.upper():
            return entry
    raise LuniiDeviceError(f"{root} holds no story {wanted} under {CONTENT_DIR}")


def _unplan(name: str) -> tuple[str, bytes | None] | None:
    """The pack entry a file of the story folder came from, and the key it is ciphered with.

    The inverse of `card_name` for the names `install` writes: `li` was `li.plain`,
    `rf/000/<8 hex>` was `rf/000/<8 hex>.bmp`, and `ni` and `nm` stayed plain. `bt` is
    the card's own — cut from the ciphered `ri` with the key this device alone has — so
    it belongs in neither what is written onto the card nor what is read back off it.
    """
    lowered = name.lower()
    if lowered == BT_FILE:
        return None
    if lowered in PLAIN_TABLES:
        return f"{name}.plain", GENERIC_KEY
    if lowered in ("ni", "nm"):
        return lowered, None
    folder, _, base = name.rpartition("/")
    if folder.lower() in MEDIA_DIRS and len(base) == NAME_LEN:
        return f"{folder}/{base}{MEDIA_DIRS[folder.lower()]}", GENERIC_KEY
    return name, GENERIC_KEY


def save_name(story: Story) -> str:
    """The pack name the story is written under when nothing was typed for it.

    A Lunii card holds no title, so this is the name a story list gave the uuid - or the
    folder name, when no list knows it either.
    """
    from .lunii_pk import pack_name

    return pack_name(story.title, UUID(str(story.uuid)))


def backup(root: Path, uuid: UUID | str, dest: Path, name: str = "") -> Path:
    """The story the card lists under `uuid`, written out as a `.plain.pk`.

    Each file is deciphered with the key every Lunii shares, except `ni` and `nm`, which
    the card keeps plain. `bt` is left out: it is cut with this device's own key, so it
    says only that this device may read this story. What is left is the story before any
    device ciphered it, which is what `install` writes onto any other Lunii.

    `name` is the name to save it under, when the caller has one. The name always ends
    the way a published pack does.
    """
    from .lunii_pk import pack_name

    root = Path(root)
    entry = uuid if isinstance(uuid, UUID) else UUID(str(uuid))
    folder = _story_dir(root, story_folder(entry.bytes))
    out = Path(dest)
    file = pack_name(name.strip(), entry)
    out = out if out.suffix.lower() == ".pk" else out / file
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for source in sorted(folder.rglob("*")):
            if not source.is_file():
                continue
            planned = _unplan(source.relative_to(folder).as_posix())
            if planned is None:
                continue
            target, key = planned
            data = source.read_bytes()
            if key is not None:
                try:
                    data = tea.decipher_head(data, key)
                except tea.TeaError as exc:
                    raise LuniiDeviceError(f"{source} cannot be deciphered: {exc}") from exc
            archive.writestr(target, data)
        archive.writestr(FILE_UUID, entry.bytes)
    log.info("backed up the story %s off %s to %s", entry, root, out)
    return out


def stories(root: Path, language: str | None = None) -> list[Story]:
    """Every story the card's own list names: its uuid, its folder, its size on disk.

    A uuid on the list with no folder under `.content` is left out: the menu would show a
    story the card cannot play. The card holds no title for any of them, so each is named
    from the story lists this app fetched, when one has that uuid.

    Every story here uses the layout the Lunii app writes, so the origin is which list
    knows the uuid: the store's own, or the community list's.
    """
    known = story_names.names(language)
    entries: list[Story] = []
    for uuid in read_index(root):
        try:
            folder = _story_dir(root, story_folder(uuid.bytes))
        except LuniiDeviceError:
            continue
        name = str(uuid)
        listed = story_names.source(name)
        origin = story_origin.UNOFFICIAL if listed == "community" else story_origin.LUNII
        entries.append(Story(name, folder.name, _size(folder), known.get(name.lower(), ""), origin))
    return entries


def _size(folder: Path) -> int:
    """Every byte the story folder holds on the card, the card's own files included."""
    total = 0
    for entry in folder.rglob("*"):
        try:
            if entry.is_file():
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def free_space(root: Path) -> int:
    """Bytes the card mounted at `root` still has room for."""
    return shutil.disk_usage(root).free


def _records(path: Path) -> list[UUID]:
    if not path.is_file():
        return []
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise LuniiDeviceError(f"{path.name} cannot be read: {exc}") from exc
    if len(raw) % UUID_BYTES:
        raise LuniiDeviceError(
            f"{path.name} is {len(raw)} bytes: not whole {UUID_BYTES}-byte uuid records"
        )
    return [UUID(bytes=raw[start : start + UUID_BYTES]) for start in range(0, len(raw), UUID_BYTES)]


def read_index(root: Path) -> list[UUID]:
    """The uuids of `.pi`, in order. Hidden stories are the card's own and are left alone."""
    return _records(Path(root) / INDEX_FILE)


def read_hidden(root: Path) -> list[UUID]:
    """The uuids of `.pi.hidden`: the stories the card keeps out of its menu."""
    return _records(Path(root) / HIDDEN_INDEX_FILE)


def _write_verified(path: Path, body: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    if path.read_bytes() != body:
        raise LuniiDeviceError(f"{path.name} was not written back as it was written")


def _write_index(root: Path, entries: list[UUID]) -> bool:
    """Replace `.pi`, keeping a usable story list on the card at every step."""
    root = Path(root)
    list_path = root / INDEX_FILE
    new = root / f"{INDEX_FILE}.new"
    backup = root / f"{INDEX_FILE}.bak"
    for leftover in (new, backup):
        if leftover.exists():
            raise LuniiDeviceError(
                f"{leftover.name} is left from an interrupted write: remove it first"
            )
    old = list_path.read_bytes() if list_path.is_file() else None
    body = b"".join(entry.bytes for entry in entries)
    if old == body:
        return False
    _write_verified(new, body)
    _write_verified(backup, old or b"")
    os.replace(new, list_path)
    if list_path.read_bytes() != body:
        shutil.copyfile(backup, list_path)
        backup.unlink(missing_ok=True)
        raise LuniiDeviceError(f"{INDEX_FILE} was not replaced as expected: the old list is back")
    backup.unlink(missing_ok=True)
    return True


def add_story(root: Path, uuid: UUID) -> bool:
    """Put `uuid` at the end of the story list.

    `True` when the list changed. Without this the story folder sits on the card and
    never shows in the menu.
    """
    entries = read_index(root)
    if uuid in entries:
        return False
    entries.append(uuid)
    return _write_index(root, entries)


def delete(root: Path, uuid: UUID | str) -> None:
    """Take the story `uuid` off the card: its folder under `.content` and its record on `.pi`.

    `.pi` is the menu: a folder removed with its record left on the list leaves the menu
    offering a story the card cannot play. The list is written first, so a folder that will
    not go leaves an unreadable story on the card rather than a broken menu on it.
    `.pi.hidden` is the card's own and is left where it is.
    """
    root = Path(root)
    entry = uuid if isinstance(uuid, UUID) else UUID(str(uuid))
    folder = _story_dir(root, story_folder(entry.bytes))
    _write_index(root, [kept for kept in read_index(root) if kept != entry])
    shutil.rmtree(folder)
    log.info("deleted the story %s off %s", entry, root)
